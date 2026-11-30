from datetime import date
from decimal import Decimal

from agent_factures.extraction.models import DocumentType, Direction, Invoice
from agent_factures.storage.repository import StoredInvoice

from agent_salesforce.correspondance.factures import fiche_facture


def stockee(direction=Direction.ISSUED, client="Hôtel des Canuts", paye=None):
    return StoredInvoice(
        id=1, source_file="f.pdf", paid_at=paye,
        invoice=Invoice(
            doc_type=DocumentType.INVOICE, direction=direction, supplier="Atelier Lumière SAS",
            customer=client, number="F-2026-031", issue_date=date(2026, 9, 1),
            due_date=date(2026, 10, 1), amount_excl_tax=Decimal("1000.00"),
            vat_amount=Decimal("200.00"), amount_incl_tax=Decimal("1200.00"),
        ),
    )


def test_facture_recue_ignoree():
    assert fiche_facture(stockee(Direction.RECEIVED)) is None


def test_facture_sans_client_ignoree():
    assert fiche_facture(stockee(client=None)) is None
    assert fiche_facture(stockee(client="  ")) is None


def test_facture_emise():
    f = fiche_facture(stockee())
    assert (f.objet, f.id_externe) == ("Facture__c", "facture:F-2026-031")
    assert f.champs == {
        "Name": "F-2026-031",
        "Compte__r": {"Id_Agent__c": "client:hotel des canuts"},
        "Montant_HT__c": 1000.0, "TVA__c": 200.0, "Montant_TTC__c": 1200.0,
        "Date_Emission__c": "2026-09-01", "Echeance__c": "2026-10-01",
    }
    assert isinstance(f.champs["Montant_TTC__c"], float)


def test_facture_payee_porte_la_date():
    f = fiche_facture(stockee(paye=date(2026, 10, 9)))
    assert f.champs["Payee_Le__c"] == "2026-10-09"
