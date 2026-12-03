"""Correspondance : une facture émise par agent-factures devient une fiche Facture__c."""

from datetime import date

from agent_factures.extraction.models import Direction
from agent_factures.storage.repository import StoredInvoice
from agent_relances.models import client_key

from agent_salesforce.crm import Fiche
from agent_salesforce.textes import TEXTE_COURT, TEXTE_MOYEN, coupe, propres


def fiche_facture(stockee: StoredInvoice, anomalies: str | None = None,
                  verifiee_le: date | None = None) -> Fiche | None:
    """Fiche d'une facture émise ; None pour une facture reçue ou sans client.

    `anomalies` et `verifiee_le` ne sont envoyés qu'après une vérification demandée depuis Salesforce :
    la synchronisation du matin ne les efface donc jamais.
    """
    facture = stockee.invoice
    client = (facture.customer or "").strip()
    if facture.direction is not Direction.ISSUED or not client:
        return None
    return Fiche("Facture__c", f"facture:{facture.number}", propres({
        "Name": coupe(facture.number, TEXTE_COURT),
        "Compte__r": {"Id_Agent__c": f"client:{client_key(client)}"},
        "Montant_HT__c": float(facture.amount_excl_tax),
        "TVA__c": float(facture.vat_amount),
        "Montant_TTC__c": float(facture.amount_incl_tax),
        "Date_Emission__c": facture.issue_date.isoformat(),
        "Echeance__c": facture.due_date.isoformat() if facture.due_date else None,
        "Payee_Le__c": stockee.paid_at.isoformat() if stockee.paid_at else None,
        "Anomalies__c": coupe(anomalies, TEXTE_MOYEN),
        "Verifiee_Le__c": verifiee_le.isoformat() if verifiee_le else None,
    }))
