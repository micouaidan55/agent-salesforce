"""Correspondance : relances, fiches clients manquantes et réponses de clients deviennent des fiches."""

import re
import unicodedata

from agent_relances.formatting import euros
from agent_relances.models import STAGE_LABELS, DraftSource, ReminderStatus, Tone, client_key
from agent_relances.outbox import reference
from agent_relances.storage.repository import StoredReminder

from agent_salesforce.crm import Fiche
from agent_salesforce.textes import DESCRIPTION_STANDARD, TEXTE_COURT, TEXTE_LONG, TEXTE_MOYEN, coupe, propres

# Libellés posés par le Flow « Décider » et par le pont (décisions) ; ils ne sont pas dans STATUTS.
DECISION_ENREGISTREE = "Décision enregistrée"
BLOQUEE = "Bloquée par le contrôle"

STATUTS = {
    ReminderStatus.TO_VALIDATE: "À valider",
    ReminderStatus.VALIDATED: "Validée",
    ReminderStatus.POSTPONED: "Reportée",
    ReminderStatus.CANCELLED: "Annulée",
    ReminderStatus.HUMAN: "À traiter par un humain",
}

# Mêmes libellés que l'interface d'agent-relances (agent_relances.web, module Streamlit qu'on n'importe pas).
TONS = {Tone.LIGHT: "Léger", Tone.NEUTRAL: "Neutre", Tone.FIRM: "Ferme"}
SOURCES = {
    DraftSource.MODEL: "Rédigée par Claude, faits vérifiés",
    DraftSource.FALLBACK: "Modèle de texte de secours",
}

# Même motif qu'agent-emails ; les références E- (échéanciers) ne sont pas des Relance__c.
REFERENCE_RELANCE = re.compile(r"\[Réf\. R-(\d{5})\]")
REFERENCE_VALIDEE = re.compile(r"R-\d{5}")


def _reference_relance(reponse: dict) -> str | None:
    """Référence validée par agent-relances (`reminder_ref`) ; à défaut, celle de l'objet (NFC)."""
    validee = (reponse.get("reminder_ref") or "").strip()
    if validee:
        return validee if REFERENCE_VALIDEE.fullmatch(validee) else None
    trouve = REFERENCE_RELANCE.search(unicodedata.normalize("NFC", reponse.get("subject") or ""))
    return f"R-{trouve.group(1)}" if trouve else None


def fiche_relance(relance: StoredReminder) -> Fiche:
    """La référence R-xxxxx est celle de agent-relances : le numéro de la relance, sur 5 chiffres."""
    ref = reference("R", relance.id)
    lignes = [
        f"{f.number} — {euros(f.amount)} — {f.days_late} jour{'s' if f.days_late > 1 else ''} de retard"
        for f in relance.invoices
    ]
    return Fiche("Relance__c", ref, propres({
        "Name": ref,
        "Compte__r": {"Id_Agent__c": f"client:{relance.client_key}"},
        "Statut__c": STATUTS[relance.status],
        "Palier__c": STAGE_LABELS[relance.stage],
        "Ton__c": TONS[relance.tone] if relance.tone else None,
        "Objet__c": coupe(relance.subject, TEXTE_COURT),
        "Texte__c": coupe(relance.body, TEXTE_LONG),
        "Montant_Total__c": float(relance.total),
        "Factures__c": coupe("\n".join(lignes), TEXTE_MOYEN),
        "Problemes__c": coupe("\n".join(relance.problems), TEXTE_MOYEN),
        "Source__c": SOURCES[relance.source],
        "Date_Preparation__c": relance.prepared_on.isoformat(),
    }))


def fiche_fiche_manquante(nom_client: str) -> Fiche:
    """Tâche sur le compte du client : son adresse email manque, aucune relance n'est possible."""
    cle = client_key(nom_client)
    return Fiche("Task", f"fiche-manquante:{cle}", {
        "Subject": coupe(f"Compléter la fiche client : {nom_client}", TEXTE_COURT),
        "Description": "Adresse email manquante : aucune relance n'est possible tant que la fiche n'est pas complétée.",
        "Status": "Not Started",
        "WhatId": {"objet": "Account", "Id_Agent__c": f"client:{cle}"},
    })


def fiche_reponse(reponse: dict) -> Fiche | None:
    """Tâche rattachée à la relance citée dans l'objet ; None sans référence R- ou si la réponse est suspecte."""
    ref = _reference_relance(reponse)
    if reponse.get("suspicious") or not ref:
        return None
    description = "\n".join([
        reponse.get("summary") or "",
        f"Intention : {getattr(reponse['intent'], 'value', reponse['intent'])}",
        f"Action proposée : {getattr(reponse['proposed_action'], 'value', reponse['proposed_action'])}",
    ])
    return Fiche("Task", f"reponse:{reponse['id']}", {
        "Subject": coupe(f"Réponse du client : {reponse['subject']}", TEXTE_COURT),
        "Description": coupe(description, DESCRIPTION_STANDARD),
        "Status": "Not Started",
        "WhatId": {"objet": "Relance__c", "Id_Agent__c": ref},
    })
