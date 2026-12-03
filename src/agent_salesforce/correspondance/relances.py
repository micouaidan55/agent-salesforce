"""Correspondance : relances, fiches clients manquantes et réponses de clients deviennent des fiches."""

import re
import unicodedata

from agent_relances.formatting import euros
from agent_relances.models import (
    STAGE_LABELS, ActionKind, DraftSource, ReminderStatus, ReplyIntent, ReplyStatus, Tone, client_key,
)
from agent_relances.outbox import reference
from agent_relances.storage.repository import StoredReminder

from agent_salesforce.clients import adresse_propre
from agent_salesforce.crm import Fiche
from agent_salesforce.textes import TEXTE_COURT, TEXTE_LONG, TEXTE_MOYEN, coupe, propres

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

# Libellés de Reponse_Client__c (Statut__c, Intention__c, Action_Proposee__c).
A_DECIDER = "À décider"
SUSPECTE = "Suspecte : non proposée"
NOM_REPONSE = 80
RESUME_REPONSE = 4000

STATUTS_REPONSE = {
    ReplyStatus.TO_REVIEW: A_DECIDER,
    ReplyStatus.APPLIED: "Appliquée",
    ReplyStatus.DISMISSED: "Écartée",
    ReplyStatus.UNMATCHED: "Non rattachée",
}
INTENTIONS = {
    ReplyIntent.PAYMENT_ANNOUNCED: "Paiement annoncé",
    ReplyIntent.PROMISED_DATE: "Date de paiement promise",
    ReplyIntent.PLAN_REQUEST: "Demande d'échéancier",
    ReplyIntent.PLAN_AGREEMENT: "Accord sur l'échéancier",
    ReplyIntent.DISPUTE: "Contestation",
    ReplyIntent.OTHER: "Autre",
}
ACTIONS = {
    ActionKind.POSTPONE: "Report",
    ActionKind.SUSPEND: "Suspension",
    ActionKind.PROPOSE_PLAN: "Proposer un échéancier",
    ActionKind.ACTIVATE_PLAN: "Activer l'échéancier",
    ActionKind.HUMAN: "À traiter par un humain",
    ActionKind.NONE: "Sans objet",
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


def _libelle(table: dict, enum, valeur) -> str | None:
    """Libellé d'une valeur d'agent-relances (énumération ou chaîne brute du magasin) ; None si inconnue."""
    try:
        return table[enum(valeur)]
    except ValueError:
        return None


def _iso(valeur) -> str | None:
    if valeur in (None, ""):
        return None
    return valeur if isinstance(valeur, str) else valeur.isoformat()


def fiche_reponse(reponse: dict) -> Fiche | None:
    """Fiche Reponse_Client__c ; None seulement sans client ni référence R-. Une réponse suspecte donne une fiche."""
    ref = _reference_relance(reponse)
    cle_client = (reponse.get("client_key") or "").strip()
    if not ref and not cle_client:
        return None
    suspecte = bool(reponse.get("suspicious"))
    statut = SUSPECTE if suspecte else _libelle(STATUTS_REPONSE, ReplyStatus, reponse.get("status"))
    mensualites = reponse.get("requested_installments")
    return Fiche("Reponse_Client__c", f"reponse:{reponse['message_id']}", propres({
        "Name": coupe(reponse.get("subject") or "(sans objet)", NOM_REPONSE),
        "Compte__r": {"Id_Agent__c": f"client:{cle_client}"} if cle_client else None,
        "Relance__r": {"Id_Agent__c": ref} if ref else None,
        "Expediteur__c": adresse_propre(reponse.get("sender") or "") or None,
        "Date_Reception__c": _iso(reponse.get("received_at")),
        "Resume__c": coupe(reponse.get("summary"), RESUME_REPONSE),
        "Intention__c": _libelle(INTENTIONS, ReplyIntent, reponse.get("intent")),
        "Action_Proposee__c": _libelle(ACTIONS, ActionKind, reponse.get("proposed_action")),
        "Jusqu_Au__c": _iso(reponse.get("action_until")),
        "Mensualites_Demandees__c": int(mensualites) if mensualites else None,
        "Suspecte__c": suspecte,
        "Statut__c": statut,
    }))
