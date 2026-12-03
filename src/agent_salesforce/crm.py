"""Client CRM : la fiche, le protocole, et le vrai client Salesforce."""

import json
import subprocess
from dataclasses import dataclass
from typing import Protocol

import requests
from simple_salesforce import Salesforce
from simple_salesforce.exceptions import (
    SalesforceError,
    SalesforceExpiredSession,
    SalesforceResourceNotFound,
)

from agent_salesforce.config import Config, identifiants_salesforce

CHAMP_EXTERNE = "Id_Agent__c"

# Ordre de suppression : les objets qui dépendent des autres d'abord.
ORDRE_SUPPRESSION = (
    "Task", "Reponse_Client__c", "Relance__c", "Facture__c", "Opportunity", "Case", "Lead", "Contact", "Account",
)

# Les règles de doublon standard (Lead, Contact, Account) ne bloquent pas les fiches de démo.
ENTETE_DOUBLONS = {"Sforce-Duplicate-Rule-Header": "allowSave=true"}

COMMANDE_CONNEXION = "sf org login web --alias atelier-lumiere"
EXPIRATION_CLI = f"La session Salesforce a expiré. Reconnectez-vous avec : {COMMANDE_CONNEXION}"
# Sur Render, un jeton neuf est demandé à chaque demande : rien à faire pour l'utilisateur.
EXPIRATION_IDENTIFIANTS = "La session Salesforce a expiré : la prochaine demande se reconnectera."
CONNEXION_REFUSEE = "Connexion à Salesforce refusée : vérifiez SF_CLIENT_ID et SF_CLIENT_SECRET."


class ErreurCrm(Exception):
    """Problème avec le CRM (connexion, session, suppression incomplète), message lisible en français."""


@dataclass(frozen=True)
class Fiche:
    objet: str
    id_externe: str
    champs: dict[str, object]


@dataclass
class ResultatEnvoi:
    id_externe: str
    ok: bool
    cree: bool = False
    erreur: str | None = None


@dataclass(frozen=True)
class EtatRelance:
    """Ce que Salesforce sait d'une relance du pont : la décision de l'humain et son texte."""
    id_externe: str
    statut: str
    decision: str | None
    report_jours: int | None
    raison_annulation: str | None
    objet: str | None
    texte: str | None
    raison_controle: str | None = None


@dataclass(frozen=True)
class EtatReponse:
    """Ce que Salesforce sait d'une réponse de client du pont : le statut et la décision de l'humain."""
    id_externe: str
    statut: str
    decision: str | None
    mensualites: int | None
    motif_derogation: str | None
    raison_controle: str | None


class Crm(Protocol):
    appels: int

    def envoyer(self, fiche: Fiche) -> ResultatEnvoi: ...

    def relances_du_pont(self) -> list[EtatRelance]: ...

    def reponses_du_pont(self) -> list[EtatReponse]: ...

    def supprimer_fiches_du_pont(self) -> dict[str, int]: ...

    def mettre_a_jour(self, objet: str, id_sf: str, champs: dict) -> ResultatEnvoi: ...


def _deja_supprimee(e: SalesforceError) -> bool:
    """Seule erreur de suppression sans gravité : la fiche est déjà partie (en cascade avec son compte)."""
    contenu = str(e.content)
    return isinstance(e, SalesforceResourceNotFound) or "ENTITY_IS_DELETED" in contenu or "NOT_FOUND" in contenu


def _echappe(valeur: str) -> str:
    return valeur.replace("\\", "\\\\").replace("'", "\\'")


class SalesforceCrm:
    def __init__(self, sf: Salesforce, message_expiration: str = EXPIRATION_CLI):
        self.sf = sf
        self.appels = 0
        self.message_expiration = message_expiration

    @classmethod
    def depuis_cli(cls, alias: str) -> "SalesforceCrm":
        """Adresse de l'organisation par `sf org display`, jeton par `sf org auth show-access-token`.

        `sf org display --json` masque le jeton (« REDACTED ») : on ne s'en sert jamais.
        """
        non_connectee = ErreurCrm(
            f"L'organisation « {alias} » n'est pas connectée. Connectez-la avec : {COMMANDE_CONNEXION}"
        )

        def lire(*commande: str) -> dict:
            try:
                sortie = subprocess.run(
                    ["sf", *commande, "--target-org", alias, "--json"],
                    capture_output=True, text=True, check=False,
                )
            except FileNotFoundError:
                raise ErreurCrm(
                    "Salesforce CLI (`sf`) est introuvable. Installez-la, puis connectez "
                    f"l'organisation : {COMMANDE_CONNEXION}"
                ) from None
            try:
                if sortie.returncode != 0:
                    raise ValueError("code de retour non nul")
                return json.loads(sortie.stdout)["result"]
            except (ValueError, KeyError, TypeError):
                raise non_connectee from None

        try:
            url = lire("org", "display")["instanceUrl"]
            jeton = lire("org", "auth", "show-access-token")["accessToken"]
        except (KeyError, TypeError):
            raise non_connectee from None
        if not isinstance(jeton, str) or not jeton or "REDACTED" in jeton:
            raise non_connectee
        try:
            return cls(Salesforce(instance_url=url, session_id=jeton))
        except SalesforceError as e:
            raise ErreurCrm(f"Connexion à Salesforce impossible : {e}") from e

    @classmethod
    def depuis_identifiants(cls, domaine: str, client_id: str, client_secret: str) -> "SalesforceCrm":
        """Flux OAuth « client credentials » d'une application cliente externe (sur Render, sans `sf`).

        Ni la réponse de Salesforce ni les identifiants n'apparaissent jamais dans un message.
        """
        url = f"{domaine.rstrip('/')}/services/oauth2/token"
        try:
            reponse = requests.post(url, data={
                "grant_type": "client_credentials", "client_id": client_id, "client_secret": client_secret,
            }, timeout=30)
        except requests.RequestException as e:
            raise ErreurCrm(f"Salesforce injoignable ({type(e).__name__}) : réessayez dans une minute.") from None
        try:
            corps = reponse.json() if reponse.status_code == 200 else {}
            jeton, instance = corps["access_token"], corps["instance_url"]
        except (ValueError, KeyError, TypeError):
            raise ErreurCrm(CONNEXION_REFUSEE) from None
        if not (isinstance(jeton, str) and jeton and isinstance(instance, str) and instance):
            raise ErreurCrm(CONNEXION_REFUSEE)
        try:
            return cls(Salesforce(instance_url=instance, session_id=jeton), EXPIRATION_IDENTIFIANTS)
        except SalesforceError:
            raise ErreurCrm(CONNEXION_REFUSEE) from None

    # -- requêtes comptées ------------------------------------------------

    def _requete(self, soql: str) -> list[dict]:
        self.appels += 1
        return self.sf.query(soql)["records"]

    def _identifiant(self, objet: str, id_externe: str) -> str | None:
        enregistrements = self._requete(
            f"SELECT Id FROM {objet} WHERE {CHAMP_EXTERNE} = '{_echappe(id_externe)}'"
        )
        return enregistrements[0]["Id"] if enregistrements else None

    # -- envoi ------------------------------------------------------------

    def envoyer(self, fiche: Fiche) -> ResultatEnvoi:
        try:
            if fiche.objet == "Task":
                return self._envoyer_tache(fiche)
            return self._envoyer_upsert(fiche)
        except SalesforceExpiredSession as e:
            raise ErreurCrm(self.message_expiration) from e
        except SalesforceError as e:
            return ResultatEnvoi(fiche.id_externe, ok=False, erreur=str(e))

    def _envoyer_upsert(self, fiche: Fiche) -> ResultatEnvoi:
        # API composite : l'identifiant externe voyage dans le corps, pas dans l'URL, où un
        # « contact:…@hotel-canuts.fr » finissant par « .fr » passerait pour une extension de format.
        self.appels += 1
        corps = {"allOrNone": False, "records": [
            {"attributes": {"type": fiche.objet}, CHAMP_EXTERNE: fiche.id_externe, **fiche.champs},
        ]}
        reponse = self.sf.restful(
            f"composite/sobjects/{fiche.objet}/{CHAMP_EXTERNE}", method="PATCH", json=corps,
            headers=ENTETE_DOUBLONS,
        )
        resultat = (reponse or [{}])[0]
        if not resultat.get("success"):
            erreurs = resultat.get("errors") or [{}]
            message = "; ".join(
                f"{e.get('statusCode', 'ERREUR')} : {e.get('message', 'refusée sans détail')}" for e in erreurs
            )
            return ResultatEnvoi(fiche.id_externe, ok=False, erreur=message)
        return ResultatEnvoi(fiche.id_externe, ok=True, cree=bool(resultat.get("created")))

    def _envoyer_tache(self, fiche: Fiche) -> ResultatEnvoi:
        # Task n'a pas d'identifiant externe : on cherche, puis on crée ou on met à jour.
        champs = dict(fiche.champs)
        cible = champs.get("WhatId")
        if isinstance(cible, dict):
            identifiant = self._identifiant(cible["objet"], cible[CHAMP_EXTERNE])
            if identifiant is None:
                return ResultatEnvoi(
                    fiche.id_externe, ok=False,
                    erreur=f"référence introuvable : {cible['objet']} {cible[CHAMP_EXTERNE]}",
                )
            champs["WhatId"] = identifiant
        existante = self._identifiant("Task", fiche.id_externe)
        self.appels += 1
        if existante is None:
            self.sf.Task.create({**champs, CHAMP_EXTERNE: fiche.id_externe}, headers=ENTETE_DOUBLONS)
            return ResultatEnvoi(fiche.id_externe, ok=True, cree=True)
        self.sf.Task.update(existante, champs, headers=ENTETE_DOUBLONS)
        return ResultatEnvoi(fiche.id_externe, ok=True, cree=False)

    def mettre_a_jour(self, objet: str, id_sf: str, champs: dict) -> ResultatEnvoi:
        """Mise à jour par identifiant Salesforce (une `Demande_Agent__c`, par exemple)."""
        self.appels += 1
        try:
            getattr(self.sf, objet).update(id_sf, champs)
        except SalesforceExpiredSession as e:
            raise ErreurCrm(self.message_expiration) from e
        except SalesforceError as e:
            return ResultatEnvoi(id_sf, ok=False, erreur=str(e))
        return ResultatEnvoi(id_sf, ok=True)

    # -- lecture des décisions --------------------------------------------

    def relances_du_pont(self) -> list[EtatRelance]:
        """Les `Relance__c` du pont (Id_Agent__c renseigné), avec la décision prise dans Salesforce."""
        self.appels += 1
        enregistrements = self.sf.query_all(
            "SELECT Id_Agent__c, Statut__c, Decision__c, Report_Jours__c, Raison_Annulation__c, Objet__c, Texte__c, "
            "Raison_Controle__c "
            "FROM Relance__c WHERE Id_Agent__c != null"
        )["records"]
        return [
            EtatRelance(
                id_externe=e["Id_Agent__c"], statut=e.get("Statut__c") or "", decision=e.get("Decision__c"),
                report_jours=int(e["Report_Jours__c"]) if e.get("Report_Jours__c") is not None else None,
                raison_annulation=e.get("Raison_Annulation__c"), objet=e.get("Objet__c"), texte=e.get("Texte__c"),
                raison_controle=e.get("Raison_Controle__c"),
            )
            for e in enregistrements
        ]

    def reponses_du_pont(self) -> list[EtatReponse]:
        """Les `Reponse_Client__c` du pont (Id_Agent__c renseigné), avec la décision prise dans Salesforce."""
        self.appels += 1
        enregistrements = self.sf.query_all(
            "SELECT Id_Agent__c, Statut__c, Decision__c, Mensualites__c, Motif_Derogation__c, Raison_Controle__c "
            "FROM Reponse_Client__c WHERE Id_Agent__c != null"
        )["records"]
        return [
            EtatReponse(
                id_externe=e["Id_Agent__c"], statut=e.get("Statut__c") or "", decision=e.get("Decision__c"),
                mensualites=int(e["Mensualites__c"]) if e.get("Mensualites__c") is not None else None,
                motif_derogation=e.get("Motif_Derogation__c"), raison_controle=e.get("Raison_Controle__c"),
            )
            for e in enregistrements
        ]

    # -- remise à zéro ----------------------------------------------------

    def supprimer_fiches_du_pont(self) -> dict[str, int]:
        """Nombre de fiches supprimées par objet ; ErreurCrm à la fin si certaines n'ont pas pu l'être."""
        supprimees: dict[str, int] = {}
        echecs: dict[str, int] = {}
        for objet in ORDRE_SUPPRESSION:
            self.appels += 1
            enregistrements = self.sf.query_all(
                f"SELECT Id FROM {objet} WHERE {CHAMP_EXTERNE} != null"
            )["records"]
            nombre = 0
            for enregistrement in enregistrements:
                self.appels += 1
                try:
                    getattr(self.sf, objet).delete(enregistrement["Id"])
                    nombre += 1
                except SalesforceExpiredSession as e:
                    raise ErreurCrm(self.message_expiration) from e
                except SalesforceError as e:
                    if not _deja_supprimee(e):
                        echecs[objet] = echecs.get(objet, 0) + 1
            supprimees[objet] = nombre
        if echecs:
            raise ErreurCrm(
                "Suppression incomplète : "
                + ", ".join(f"{objet} : {n} échec(s)" for objet, n in echecs.items())
                + ". Supprimées : "
                + ", ".join(f"{objet} : {n}" for objet, n in supprimees.items())
                + "."
            )
        return supprimees


def crm_depuis_env(config: Config) -> SalesforceCrm:
    """Sur Render (`SF_CLIENT_ID` défini) : client credentials ; en local : la Salesforce CLI."""
    identifiants = identifiants_salesforce()
    if identifiants is None:
        return SalesforceCrm.depuis_cli(config.alias_org)
    if not identifiants.domaine:
        raise ErreurCrm("SF_DOMAINE manquant : l'adresse de l'organisation (https://….my.salesforce.com).")
    return SalesforceCrm.depuis_identifiants(identifiants.domaine, identifiants.client_id, identifiants.client_secret)
