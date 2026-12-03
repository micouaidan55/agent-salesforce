"""Synchronisation de la matinée : lecture des agents, fiches dans l'ordre sûr, envoi, rapport."""

import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from agent_emails.models import EmailResult
from agent_factures.storage.repository import StoredInvoice
from agent_relances.models import Client, ReminderStatus, client_key
from agent_relances.storage.repository import StoredReminder

from agent_salesforce import sources
from agent_salesforce.config import Config
from agent_salesforce.correspondance.comptes import fiches_compte
from agent_salesforce.correspondance.emails import fiches_email
from agent_salesforce.correspondance.factures import fiche_facture
from agent_salesforce.correspondance.relances import (
    A_DECIDER, fiche_fiche_manquante, fiche_reponse, fiche_relance,
)
from agent_salesforce.crm import Crm, EtatRelance, EtatReponse, Fiche
from agent_salesforce.decisions import (
    ResultatDecision, appliquer, decisions_a_appliquer, decisions_a_reappliquer, fiches_de_retour,
)
from agent_salesforce.decisions_reponses import (
    ResultatReponse, appliquer_reponses, decisions_reponses_a_appliquer, decisions_reponses_a_reappliquer,
    fiches_de_retour_reponses,
)
from agent_salesforce.espace import PRET, EspaceRefuse, chemins as chemins_de, reinitialiser
from agent_salesforce.textes import TEXTE_COURT, coupe


@dataclass
class Rapport:
    crees: Counter[str] = field(default_factory=Counter)
    mis_a_jour: Counter[str] = field(default_factory=Counter)
    erreurs: list[tuple[str, str]] = field(default_factory=list)
    appels: int = 0
    secondes: float = 0.0
    cout_usd: float = 0.0
    decisions_reappliquees: int = 0
    reponses_reappliquees: int = 0
    avertissements: list[str] = field(default_factory=list)

    def texte(self) -> str:
        lignes = []
        for objet in sorted(set(self.crees) | set(self.mis_a_jour)):
            lignes.append(f"{objet} : {self.crees[objet]} créée(s), {self.mis_a_jour[objet]} mise(s) à jour")
        if self.decisions_reappliquees:
            lignes.append(f"Décisions réappliquées : {self.decisions_reappliquees}")
        if self.reponses_reappliquees:
            lignes.append(f"Réponses réappliquées : {self.reponses_reappliquees}")
        lignes.extend(f"Avertissement : {a}" for a in self.avertissements)
        lignes.append(f"Appels Salesforce : {self.appels}")
        lignes.append(f"Durée : {self.secondes:.1f} s")
        lignes.append(f"Coût des agents : {self.cout_usd:.3f} $")
        if self.erreurs:
            lignes.append("Erreurs :")
            lignes.extend(f"{id_externe} : {message}" for id_externe, message in self.erreurs)
        else:
            lignes.append("Aucune erreur.")
        return "\n".join(lignes)


@dataclass
class Matinee:
    clients: list[Client]
    factures: list[StoredInvoice]
    emails: list[EmailResult]
    relances: list[StoredReminder]
    fiches_manquantes: list[str]
    reponses: list[dict]
    cout_usd: float = 0.0
    connues: frozenset[str] = frozenset()  # Relance__c déjà dans Salesforce : l'humain en possède le texte
    reponses_connues: frozenset[str] = frozenset()  # Reponse_Client__c déjà dans Salesforce : l'humain en possède le statut


def _compte_minimal(cle: str, nom: str) -> Fiche:
    return Fiche("Account", f"client:{cle}",
                 {"Name": coupe(nom.strip(), TEXTE_COURT), "Type": "Customer - Direct"})


def _fiche_relance_respectueuse(relance: StoredReminder, connues: frozenset[str]) -> Fiche:
    """Une relance déjà dans Salesforce n'y reçoit plus jamais son texte ; encore « à valider », ni statut ni raison."""
    fiche = fiche_relance(relance)
    if fiche.id_externe not in connues:
        return fiche
    retires = {"Objet__c", "Texte__c"}
    if relance.status == ReminderStatus.TO_VALIDATE:
        retires |= {"Statut__c", "Raison_Controle__c"}
    return Fiche(fiche.objet, fiche.id_externe, {k: v for k, v in fiche.champs.items() if k not in retires})


def _fiche_reponse_respectueuse(reponse: dict, connues: frozenset[str]) -> Fiche | None:
    """Une réponse déjà dans Salesforce, encore « à traiter » pour l'agent : ni statut ni raison, l'humain les possède."""
    fiche = fiche_reponse(reponse)
    if fiche is None or fiche.id_externe not in connues:
        return fiche
    if fiche.champs.get("Statut__c") != A_DECIDER:
        return fiche
    retires = {"Statut__c", "Raison_Controle__c"}
    return Fiche(fiche.objet, fiche.id_externe, {k: v for k, v in fiche.champs.items() if k not in retires})


def _fusionner(fiches: list[Fiche], retours: list[Fiche]) -> list[Fiche]:
    """Une seule fiche par relance ou réponse : le retour d'une décision l'emporte sur la fiche de la matinée."""
    par_cle = {(f.objet, f.id_externe): f for f in retours}
    fusion = [Fiche(f.objet, f.id_externe, {**f.champs, **par_cle.pop((f.objet, f.id_externe)).champs})
              if (f.objet, f.id_externe) in par_cle else f for f in fiches]
    return [*fusion, *par_cle.values()]


def fiches_de_la_matinee(m: Matinee, aujourd_hui: date) -> list[Fiche]:
    """Fiches dans l'ordre où elles se référencent ; un doublon (même objet et identifiant) n'est gardé qu'une fois."""
    factures = [f for f in (fiche_facture(s) for s in m.factures) if f is not None]
    connus = {c.key for c in m.clients}
    inconnus: dict[str, str] = {}
    for s in m.factures:
        nom = (s.invoice.customer or "").strip()
        if nom and client_key(nom) not in connus:
            inconnus.setdefault(client_key(nom), nom)
    for r in m.relances:
        if r.client_key not in connus:
            inconnus.setdefault(r.client_key, r.client_name)
    for nom in m.fiches_manquantes:
        if nom.strip() and client_key(nom) not in connus:
            inconnus.setdefault(client_key(nom), nom)

    fiches: list[Fiche] = []
    for client in m.clients:
        fiches.extend(fiches_compte(client))
    fiches.extend(_compte_minimal(cle, nom) for cle, nom in inconnus.items())
    fiches.extend(factures)
    fiches.extend(_fiche_relance_respectueuse(r, m.connues) for r in m.relances)
    fiches.extend(fiche_fiche_manquante(nom) for nom in m.fiches_manquantes)
    for resultat in m.emails:
        fiches.extend(fiches_email(resultat, m.clients, aujourd_hui))
    fiches.extend(f for f in (_fiche_reponse_respectueuse(r, m.reponses_connues) for r in m.reponses) if f is not None)

    vues: set[tuple[str, str]] = set()
    uniques = []
    for fiche in fiches:
        cle = (fiche.objet, fiche.id_externe)
        if cle not in vues:
            vues.add(cle)
            uniques.append(fiche)
    return uniques


def envoyer(fiches: list[Fiche], crm: Crm) -> Rapport:
    """Envoie chaque fiche ; un refus est noté et l'envoi continue (une session expirée, ErreurCrm, remonte)."""
    rapport = Rapport()
    for fiche in fiches:
        resultat = crm.envoyer(fiche)
        if not resultat.ok:
            rapport.erreurs.append((resultat.id_externe, resultat.erreur or "erreur inconnue"))
        elif resultat.cree:
            rapport.crees[fiche.objet] += 1
        else:
            rapport.mis_a_jour[fiche.objet] += 1
    return rapport


@dataclass
class RapportDecisions:
    resultats: list[ResultatDecision] = field(default_factory=list)
    avertissements: list[str] = field(default_factory=list)
    erreurs: list[tuple[str, str]] = field(default_factory=list)
    appels: int = 0
    reponses: list[ResultatReponse] = field(default_factory=list)

    def texte(self) -> str:
        if not self.resultats and not self.reponses and not self.avertissements and not self.erreurs:
            return f"Aucune décision à appliquer.\nAppels Salesforce : {self.appels}"
        lignes = []
        for r in self.resultats:
            if r.eml:
                detail = f"email prêt (non envoyé) : {r.eml}"
            elif r.report_jours is not None:
                detail = f"reportée de {r.report_jours} jour(s)"
            else:
                detail = r.raison or ""
            lignes.append(f"{r.reference} : {r.statut}" + (f" — {detail}" if detail else ""))
        for r in self.reponses:
            lignes.append(f"{r.reference} : {r.statut}" + (f" — {r.raison}" if r.raison else ""))
        lignes.extend(f"Avertissement : {a}" for a in self.avertissements)
        lignes.append(f"Appels Salesforce : {self.appels}")
        if self.erreurs:
            lignes.append("Erreurs :")
            lignes.extend(f"{id_externe} : {message}" for id_externe, message in self.erreurs)
        else:
            lignes.append("Aucune erreur.")
        return "\n".join(lignes)


def appliquer_decisions(config: Config, crm: Crm, api=None) -> RapportDecisions:
    """Applique les décisions « enregistrées » dans l'espace tel qu'il est (aucune remise à zéro).

    Relances puis réponses des clients ; `api` sert seulement à rédiger le brouillon d'un échéancier confirmé
    (sans clé, le modèle de secours).
    """
    if not (config.espace / PRET).exists():
        raise EspaceRefuse("Lancez d'abord synchroniser.")
    chemins = chemins_de(config)
    decisions = decisions_a_appliquer(crm.relances_du_pont())
    resultats, avertissements = appliquer(decisions, chemins, config.date)
    decisions_reponses = decisions_reponses_a_appliquer(crm.reponses_du_pont())
    reponses, avertissements_reponses = appliquer_reponses(decisions_reponses, chemins, config.date, api)
    envoi = envoyer([*fiches_de_retour(resultats), *fiches_de_retour_reponses(reponses)], crm)
    return RapportDecisions(resultats, [*avertissements, *avertissements_reponses], envoi.erreurs, crm.appels,
                            reponses)


def _retours_a_envoyer(resultats: list[ResultatDecision], etats: dict[str, EtatRelance],
                       enregistrees: set[str]) -> list[Fiche]:
    """Une décision rejouée n'est renvoyée que si son statut diffère de celui de Salesforce, qui est déjà juste sinon."""
    utiles = [r for r in resultats if r.reference in enregistrees or r.statut != etats[r.reference].statut]
    return fiches_de_retour(utiles)


def _retours_reponses_a_envoyer(resultats: list[ResultatReponse], etats: dict[str, EtatReponse],
                                enregistrees: set[str]) -> list[Fiche]:
    """Même règle que les relances : une réponse rejouée n'est renvoyée que si son statut a changé."""
    utiles = [r for r in resultats if r.reference in enregistrees or r.statut != etats[r.reference].statut]
    return fiches_de_retour_reponses(utiles)


def synchroniser(config: Config, crm: Crm, api) -> Rapport:
    """Rejoue la matinée : l'espace de démo est toujours remis à zéro avant de lire les agents.

    Sans cette remise à zéro, agent-relances recréerait ses relances en attente sous de
    nouveaux numéros R-, donc de nouvelles Relance__c à chaque passage. Les décisions déjà
    prises dans Salesforce sont ensuite rejouées dans l'espace, et ce que l'humain possède
    (texte, statut, raison du contrôle) n'est jamais réécrit par le pont.
    """
    debut = time.perf_counter()
    chemins = reinitialiser(config)
    aujourd_hui = config.date
    clients = sources.lire_clients(chemins)
    factures = sources.lire_factures_emises(chemins)
    emails, cout_tri = sources.trier_boite(chemins, aujourd_hui, api)
    relances, manquants, cout_relances = sources.preparer_relances(chemins, aujourd_hui, api)
    reponses, cout_reponses = sources.lire_reponses(chemins, aujourd_hui, api)
    cout = cout_tri + cout_relances + cout_reponses
    etats = crm.relances_du_pont()
    par_reference = {e.id_externe: e for e in etats}
    decisions = decisions_a_reappliquer(etats)
    retours: list[Fiche] = []
    resultats: list[ResultatDecision] = []
    avertissements: list[str] = []
    if decisions:
        resultats, avertissements = appliquer(decisions, chemins, aujourd_hui)
        retours = _retours_a_envoyer(
            resultats, par_reference, {d.reference for d in decisions_a_appliquer(etats)})
        relances = sources.lire_relances(chemins)
    etats_reponses = crm.reponses_du_pont()
    par_reponse = {e.id_externe: e for e in etats_reponses}
    decisions_reponses = decisions_reponses_a_reappliquer(etats_reponses)
    resultats_reponses: list[ResultatReponse] = []
    if decisions_reponses:
        # api=None : le brouillon d'échéancier rejoué est le modèle de secours (0 $), jamais visible dans Salesforce.
        resultats_reponses, avertissements_reponses = appliquer_reponses(decisions_reponses, chemins, aujourd_hui, None)
        avertissements = [*avertissements, *avertissements_reponses]
        retours += _retours_reponses_a_envoyer(
            resultats_reponses, par_reponse, {d.reference for d in decisions_reponses_a_appliquer(etats_reponses)})
    matinee = Matinee(clients, factures, emails, relances, manquants, reponses, cout, frozenset(par_reference),
                      frozenset(par_reponse))
    rapport = envoyer(_fusionner(fiches_de_la_matinee(matinee, aujourd_hui), retours), crm)
    rapport.decisions_reappliquees = sum(1 for r in resultats if not r.rattrape)
    rapport.reponses_reappliquees = len({r.reference for r in resultats_reponses if not r.rattrape})
    rapport.avertissements = avertissements
    rapport.appels = crm.appels
    rapport.secondes = time.perf_counter() - debut
    rapport.cout_usd = cout
    return rapport
