"""Le travail d'une demande venue de Salesforce (sans HTTP) et le fil unique qui les exécute l'une après l'autre."""

import logging
import queue
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from agent_factures.tools.checks import check_amounts, check_due_date
from agent_relances.models import client_key

from agent_salesforce import sources
from agent_salesforce.config import Config
from agent_salesforce.correspondance.comptes import fiches_compte
from agent_salesforce.correspondance.factures import fiche_facture
from agent_salesforce.correspondance.relances import A_DECIDER, fiche_relance, fiche_reponse
from agent_salesforce.crm import Crm, ErreurCrm, Fiche
from agent_salesforce.espace import PRET, chemins as chemins_de
from agent_salesforce.synchro import (
    _compte_minimal, _fiche_relance_respectueuse, _fiche_reponse_respectueuse, appliquer_decisions, envoyer,
    synchroniser,
)
from agent_salesforce.textes import DESCRIPTION_STANDARD, coupe

journal = logging.getLogger("agent_salesforce.taches")

ACTIONS = ("verifier_factures", "preparer_relance", "lire_reponses", "appliquer_decisions", "synchroniser")
AVEC_COMPTE = ("verifier_factures", "preparer_relance", "lire_reponses")

# Identifiant Salesforce d'une Demande_Agent__c : 15 ou 18 caractères alphanumériques.
MOTIF_DEMANDE = re.compile(r"^[a-zA-Z0-9]{15}([a-zA-Z0-9]{3})?$")
# Compte du pont : « client:<clé> », où la clé est exactement ce que produit `client_key` d'agent-relances
# (minuscules, sans accents, espaces simples ; apostrophe, &, +, point… gardés). Jamais interpolée dans une requête.
PREFIXE_COMPTE = "client:"
LONGUEUR_CLE_MAX = 80

TERMINEE = "Terminée"
ERREUR = "Erreur"
ESPACE_RECONSTRUIT = "Espace reconstruit (matinée rejouée, décisions réappliquées)."
EN_COURS = {"Statut__c": "En cours", "Message__c": "L'agent travaille…"}
MESSAGE_MAX = DESCRIPTION_STANDARD  # Demande_Agent__c.Message__c : 32 000 caractères


@dataclass(frozen=True)
class RapportTache:
    statut: str
    message: str
    cout_usd: float
    secondes: float


@dataclass(frozen=True)
class Demande:
    demande_id: str
    action: str
    compte: str | None


def compte_valide(compte: object) -> bool:
    if not isinstance(compte, str) or not compte.startswith(PREFIXE_COMPTE):
        return False
    cle = compte.removeprefix(PREFIXE_COMPTE)
    return 1 <= len(cle) <= LONGUEUR_CLE_MAX and cle.isprintable() and client_key(cle) == cle


# -- les actions -----------------------------------------------------------------------------


def _erreurs(lignes: list[str], erreurs: list[tuple[str, str]]) -> str:
    if erreurs:
        lignes = [*lignes, "Erreurs :", *(f"{ident} : {message}" for ident, message in erreurs)]
    return "\n".join(lignes)


def _verifier_factures(cle: str, config: Config, crm: Crm, api) -> tuple[str, float, bool]:
    """Contrôles déterministes d'agent-factures (0 $) ; l'échéance d'une facture payée n'est pas une anomalie."""
    factures = [s for s in sources.lire_factures_emises(chemins_de(config))
                if client_key(s.invoice.customer or "") == cle]
    if not factures:
        return "Aucune facture émise pour ce client.", 0.0, True
    fiches: list[Fiche] = []
    lignes: list[str] = []
    for stockee in factures:
        anomalies = [i.message for i in check_amounts(stockee.invoice)]
        if stockee.paid_at is None:
            retard = check_due_date(stockee.invoice, config.date)
            if retard is not None:
                anomalies.append(retard.message)
        texte = "\n".join(anomalies) or "Aucune anomalie."
        fiche = fiche_facture(stockee, anomalies=texte, verifiee_le=config.date)
        if fiche is not None:
            fiches.append(fiche)
        lignes.append(f"{stockee.invoice.number} : {' ; '.join(anomalies) or 'Aucune anomalie.'}")
    rapport = envoyer(fiches, crm)
    return _erreurs(lignes, rapport.erreurs), 0.0, not rapport.erreurs


def _preparer_relance(cle: str, config: Config, crm: Crm, api) -> tuple[str, float, bool]:
    """Seules les fiches de ce client partent dans Salesforce.

    `prepare_today` prépare pour tous les clients et commence par supprimer toutes les relances « à valider »
    de l'espace pour les recréer sous de nouveaux numéros : rejoué, il laisserait dans Salesforce des relances
    orphelines et ferait ignorer les décisions déjà prises sur les autres clients. Il n'est donc appelé que si
    rien n'a encore été préparé ce jour-là ; sinon, les relances sont relues telles quelles (0 $).
    """
    chemins = chemins_de(config)
    relances = sources.lire_relances(chemins)
    cout = 0.0
    if not any(r.prepared_on == config.date for r in relances):
        relances, _, cout = sources.preparer_relances(chemins, config.date, api)
    du_client = [r for r in relances if r.client_key == cle]
    client = next((c for c in sources.lire_clients(chemins) if c.key == cle), None)
    fiches: list[Fiche] = []
    if client is not None:
        fiches.extend(fiches_compte(client))
    elif du_client:
        fiches.append(_compte_minimal(cle, du_client[0].client_name))
    if du_client:
        connues = frozenset(e.id_externe for e in crm.relances_du_pont())
        fiches.extend(_fiche_relance_respectueuse(r, connues) for r in du_client)
    rapport = envoyer(fiches, crm)
    du_jour = [fiche_relance(r) for r in du_client if r.prepared_on == config.date]
    lignes = [f"{f.id_externe} : {f.champs['Statut__c']}" for f in du_jour] or ["Aucune relance due pour ce client."]
    return _erreurs(lignes, rapport.erreurs), cout, not rapport.erreurs


def _lire_reponses(cle: str, config: Config, crm: Crm, api) -> tuple[str, float, bool]:
    reponses, cout = sources.lire_reponses(chemins_de(config), config.date, api)
    du_client = [r for r in reponses if r.get("client_key") == cle]
    connues = frozenset(e.id_externe for e in crm.reponses_du_pont())
    fiches = [f for f in (_fiche_reponse_respectueuse(r, connues) for r in du_client) if f is not None]
    rapport = envoyer(fiches, crm)
    a_decider = sum(1 for r in du_client if (f := fiche_reponse(r)) and f.champs.get("Statut__c") == A_DECIDER)
    message = f"{len(du_client)} réponse(s) pour ce client, dont {a_decider} à décider."
    return _erreurs([message], rapport.erreurs), cout, not rapport.erreurs


def _executer(action: str, compte: str | None, config: Config, crm: Crm, api) -> tuple[str, float, bool]:
    if action == "synchroniser":
        rapport = synchroniser(config, crm, api)
        return rapport.texte(), rapport.cout_usd, not rapport.erreurs
    prefixe: list[str] = []
    cout = 0.0
    if not (config.espace / PRET).exists():
        # Disque de Render perdu au réveil : la matinée est rejouée et les décisions de Salesforce réappliquées.
        rejeu = synchroniser(config, crm, api)
        prefixe = [ESPACE_RECONSTRUIT]
        if rejeu.erreurs:
            prefixe.append(_erreurs([], rejeu.erreurs))
        cout = rejeu.cout_usd
    if action == "appliquer_decisions":
        rapport = appliquer_decisions(config, crm, api)
        message, ok = rapport.texte(), not rapport.erreurs
    else:
        travail = {"verifier_factures": _verifier_factures, "preparer_relance": _preparer_relance,
                   "lire_reponses": _lire_reponses}[action]
        message, cout_action, ok = travail(compte.removeprefix("client:"), config, crm, api)
        cout += cout_action
    return "\n".join([*prefixe, message]), cout, ok


def executer(action: str, compte: str | None, config: Config, crm: Crm, api) -> RapportTache:
    """Fait le travail demandé ; ne lève jamais : toute exception devient un rapport « Erreur »."""
    debut = time.perf_counter()

    def rapport(statut: str, message: str, cout: float = 0.0) -> RapportTache:
        return RapportTache(statut, message, cout, time.perf_counter() - debut)

    if action not in ACTIONS:
        return rapport(ERREUR, f"Action inconnue : {action}.")
    if action in AVEC_COMPTE and not compte_valide(compte):
        return rapport(ERREUR, "Cette action demande un compte de la forme client:<clé>.")
    try:
        message, cout, ok = _executer(action, compte, config, crm, api)
    except ErreurCrm as e:
        return rapport(ERREUR, str(e))
    except Exception as e:  # noqa: BLE001 — la demande doit toujours finir avec un statut
        return rapport(ERREUR, f"{type(e).__name__}: {e}")
    return rapport(TERMINEE if ok else ERREUR, message, cout)


# -- le fil de travail -----------------------------------------------------------------------


class FilDeTravail:
    """Une seule file et un seul fil : jamais deux travaux sur l'espace de démo à la fois.

    Le CRM et le client Anthropic sont créés à chaque demande : un jeton expiré ne bloque jamais la suivante.
    Les identifiants déjà reçus sont gardés en mémoire jusqu'au redémarrage.
    """

    NOM = "fil-de-travail-du-pont"

    def __init__(self, config: Config, fabrique_crm: Callable[[Config], Crm], fabrique_api: Callable[[], object],
                 executer: Callable[..., RapportTache] | None = None):
        self.config = config
        self.fabrique_crm = fabrique_crm
        self.fabrique_api = fabrique_api
        self._executer = executer
        self.file: queue.Queue[Demande] = queue.Queue()
        self._vues: set[str] = set()
        self._verrou = threading.Lock()
        self._fil: threading.Thread | None = None
        self.traitees = 0

    def soumettre(self, demande: Demande) -> bool:
        """Met la demande en file ; False si son identifiant a déjà été reçu (rien n'est refait)."""
        with self._verrou:
            if demande.demande_id in self._vues:
                return False
            self._vues.add(demande.demande_id)
        self.file.put(demande)
        return True

    def demarrer(self) -> None:
        with self._verrou:
            if self._fil is not None and self._fil.is_alive():
                return
            self._fil = threading.Thread(target=self._boucle, name=self.NOM, daemon=True)
            self._fil.start()

    def _boucle(self) -> None:
        while True:
            self.traiter_suivante()

    def traiter_suivante(self) -> None:
        demande = self.file.get()
        try:
            self._traiter(demande)
        except Exception as e:  # noqa: BLE001 — le fil ne meurt jamais
            journal.warning("Demande %s : échec inattendu (%s).", demande.demande_id, type(e).__name__)
        finally:
            self.traitees += 1
            self.file.task_done()

    def _mettre_a_jour(self, crm: Crm, demande: Demande, champs: dict) -> bool:
        try:
            resultat = crm.mettre_a_jour("Demande_Agent__c", demande.demande_id, champs)
        except ErreurCrm as e:
            journal.warning("Demande %s : mise à jour impossible (%s).", demande.demande_id, e)
            return False
        except Exception as e:  # noqa: BLE001 — réseau coupé, etc. : seul le type est journalisé
            journal.warning("Demande %s : mise à jour impossible (%s).", demande.demande_id, type(e).__name__)
            return False
        if not resultat.ok:
            journal.warning("Demande %s : mise à jour refusée (%s).", demande.demande_id, resultat.erreur)
        return resultat.ok

    def _traiter(self, demande: Demande) -> None:
        try:
            crm = self.fabrique_crm(self.config)
        except ErreurCrm as e:
            journal.warning("Demande %s : %s", demande.demande_id, e)
            return
        except Exception as e:  # noqa: BLE001 — seul le type : le message pourrait porter un secret
            journal.warning("Demande %s : connexion à Salesforce impossible (%s).", demande.demande_id,
                            type(e).__name__)
            return
        self._mettre_a_jour(crm, demande, EN_COURS)
        try:
            api = self.fabrique_api()
        except Exception as e:  # noqa: BLE001
            rapport = RapportTache(ERREUR, f"Client Anthropic indisponible ({type(e).__name__}).", 0.0, 0.0)
        else:
            # `executer` est relu dans le module à chaque demande (les tests peuvent le remplacer).
            rapport = (self._executer or executer)(demande.action, demande.compte, self.config, crm, api)
        self._mettre_a_jour(crm, demande, {
            "Statut__c": rapport.statut,
            "Message__c": coupe(rapport.message, MESSAGE_MAX),
            "Cout_USD__c": round(rapport.cout_usd, 4),
            "Duree_S__c": round(rapport.secondes, 1),
        })
