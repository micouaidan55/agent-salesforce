"""Correspondance : chaque email trié par agent-emails devient la bonne fiche Salesforce."""

import hashlib
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from agent_emails.models import Category, Email, EmailResult, EmailStatus, Urgency
from agent_emails.pipeline.runner import RELANCE_NOTE
from agent_relances.models import Client

from agent_salesforce.clients import (
    WEBMAILS, adresse_propre, id_compte, id_contact, trouver_client,
)
from agent_salesforce.crm import Fiche
from agent_salesforce.textes import (
    DESCRIPTION_STANDARD, NOM_OU_ADRESSE, TEXTE_COURT, TEXTE_LONG, adresse_bornee, coupe, propres,
)

LIMITE_ID = 120
FUSEAU_PAR_DEFAUT = ZoneInfo("Europe/Paris")  # un email sans fuseau est lu comme heure de Paris
PRIORITES = {Urgency.HIGH: "High", Urgency.NORMAL: "Medium", Urgency.LOW: "Low"}
LIBELLES = {
    Category.COMPLAINT: "Réclamation",
    Category.APPOINTMENT: "Rendez-vous",
    Category.INFORMATION: "Information",
}
# Un email suspect n'ouvre jamais de piste commerciale : la demande de devis devient un Case à vérifier.
LIBELLES_SUSPECT = LIBELLES | {Category.QUOTE: "Demande de devis"}


def _date_reception(recu: datetime) -> str:
    """ISO 8601 avec décalage : Salesforce n'a pas à deviner le fuseau d'une date naïve."""
    return (recu if recu.tzinfo else recu.replace(tzinfo=FUSEAU_PAR_DEFAUT)).isoformat()


def id_email(email: Email, suffixe: str = "") -> str:
    """Identifiant externe (120 caractères au plus, suffixe compris), stable et unique."""
    identifiant = f"email:{email.message_id.strip().strip('<>').strip()}"
    if len(identifiant) + len(suffixe) <= LIMITE_ID:
        return identifiant + suffixe
    empreinte = hashlib.sha256(email.message_id.encode()).hexdigest()[:12]
    place = LIMITE_ID - len(suffixe) - len(empreinte)
    return identifiant[:place] + empreinte + suffixe


def _references(client: Client | None, adresse: str) -> dict:
    if client is None:
        return {}
    refs = {"Account": {"Id_Agent__c": id_compte(client)}}
    if adresse and adresse_propre(client.email) == adresse:
        refs["Contact"] = {"Id_Agent__c": id_contact(client)}
    return refs


def _tache_fraude(resultat: EmailResult, aujourd_hui: date) -> Fiche:
    raison = resultat.triage.fraud_reason if resultat.triage else ""
    lignes = [raison] if raison else []
    lignes += [f"- {s.message}" for s in resultat.fraud_signals]
    return Fiche("Task", id_email(resultat.email, ":fraude"), propres({
        "Subject": coupe(f"Email bloqué : {resultat.email.subject}", TEXTE_COURT),
        "Description": coupe("\n".join(lignes), DESCRIPTION_STANDARD),
        "Status": "Not Started",
        "Priority": "High",
        "ActivityDate": aujourd_hui.isoformat(),
    }))


def _extraction_texte(extraction: dict | None) -> str:
    extraction = extraction or {}
    etiquettes = (
        ("product_or_service", "Produit ou service"), ("quantity", "Quantité"),
        ("desired_date", "Date souhaitée"), ("budget", "Budget"),
    )
    return "\n".join(f"{nom} : {extraction[cle]}" for cle, nom in etiquettes if extraction.get(cle))


def _contact_extrait(extraction: dict | None) -> dict:
    contact = (extraction or {}).get("contact")
    return contact if isinstance(contact, dict) else {}


def fiches_email(resultat: EmailResult, clients: list[Client], aujourd_hui: date) -> list[Fiche]:
    """Fiches Salesforce d'un email trié ; liste vide = rien dans Salesforce."""
    if resultat.status == EmailStatus.FRAUD:
        return [_tache_fraude(resultat, aujourd_hui)]
    if resultat.status in (EmailStatus.ERROR, EmailStatus.IGNORED, EmailStatus.TO_IGNORE):
        return []
    if resultat.note == RELANCE_NOTE or resultat.triage is None:
        return []

    email, triage = resultat.email, resultat.triage
    adresse = adresse_propre(email.sender_address)
    client = trouver_client(email.sender_address, clients)
    suspect = resultat.status == EmailStatus.SUSPECT
    brouillon = None if suspect else coupe(resultat.draft, TEXTE_LONG)
    identifiant = id_email(email)

    libelles = LIBELLES_SUSPECT if suspect else LIBELLES
    if triage.category in libelles:
        description = coupe(f"{triage.summary}\n\n{email.body}", DESCRIPTION_STANDARD)
        champs = {
            "Subject": coupe(email.subject, TEXTE_COURT),
            "Description": description,
            "Origin": "Email",
            "Priority": PRIORITES[triage.urgency],
            "SuppliedEmail": adresse_bornee(adresse),
            "SuppliedName": coupe(email.sender_name, NOM_OU_ADRESSE),
            "Categorie_Agent__c": libelles[triage.category],
            "Brouillon_Reponse__c": brouillon,
            "A_Verifier__c": resultat.status in (EmailStatus.SUSPECT, EmailStatus.TO_CHECK),
            "Date_Reception__c": _date_reception(email.received_at),
            **_references(client, adresse),
        }
        return [Fiche("Case", identifiant, propres(champs) | {"A_Verifier__c": champs["A_Verifier__c"]})]

    if triage.category == Category.QUOTE:
        description = coupe("\n".join(p for p in (triage.summary, _extraction_texte(resultat.extraction)) if p), DESCRIPTION_STANDARD)
        if client is not None:
            champs = {
                "Name": coupe(f"Devis – {triage.summary}", 120),
                "StageName": "Qualification",
                "CloseDate": (aujourd_hui + timedelta(days=30)).isoformat(),
                "Description": description,
                "Brouillon_Reponse__c": brouillon,
                "Date_Reception__c": _date_reception(email.received_at),
                "Account": {"Id_Agent__c": id_compte(client)},
            }
            return [Fiche("Opportunity", identifiant, propres(champs))]
        contact = _contact_extrait(resultat.extraction)
        local, _, domaine = adresse.partition("@")
        nom = contact.get("name") or email.sender_name.strip() or local or "Inconnu"
        entreprise = contact.get("company") or (
            "Particulier" if domaine in WEBMAILS else domaine
        ) or "Inconnue"
        champs = {
            "LastName": coupe(nom, 80),
            "Company": coupe(entreprise, TEXTE_COURT),
            "Email": adresse_bornee(adresse),
            "LeadSource": "Email",
            "Description": description,
            "Brouillon_Reponse__c": brouillon,
        }
        return [Fiche("Lead", identifiant, propres(champs))]

    return []
