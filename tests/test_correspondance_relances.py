from datetime import date
from decimal import Decimal

from agent_relances.models import (
    DraftSource, OverdueInvoice, ReminderStatus, Stage, Tone,
)
from agent_relances.formatting import euros
from agent_relances.storage.repository import StoredReminder

from agent_salesforce.correspondance.relances import (
    SOURCES, STATUTS, TONS, fiche_fiche_manquante, fiche_relance, fiche_reponse,
)


def facture(n, montant, retard):
    return OverdueInvoice(
        invoice_id=n, number=f"F-{n}", customer="Hôtel des Canuts", amount=Decimal(montant),
        issue_date=date(2026, 8, 1), due_date=date(2026, 9, 1), days_late=retard,
    )


def relance(**kw):
    base = dict(
        id=7, client_key="hotel des canuts", client_name="Hôtel des Canuts", stage=Stage.FIRM,
        tone=Tone.FIRM, profile=None, legal_notice=False, status=ReminderStatus.TO_VALIDATE,
        subject="Relance", body="Bonjour,\nmerci de régler.", original_body="x",
        source=DraftSource.MODEL, first_try_ok=True, problems=["Ton trop sec", "Montant à revoir"],
        cost_usd=0.0, seconds=0.0, prepared_on=date(2026, 10, 15), decided_on=None,
        postponed_until=None, eml_path=None,
        invoices=[facture(1, "1200.50", 44), facture(2, "300", 1)], invoice_stages={},
    )
    return StoredReminder(**(base | kw))


def test_relance_a_valider():
    f = fiche_relance(relance())
    assert (f.objet, f.id_externe) == ("Relance__c", "R-00007")
    c = f.champs
    assert c["Name"] == "R-00007"
    assert c["Compte__r"] == {"Id_Agent__c": "client:hotel des canuts"}
    assert c["Statut__c"] == "À valider"
    assert c["Palier__c"] == "Relance ferme"
    assert c["Ton__c"] == "Ferme" and c["Source__c"] == "Rédigée par Claude, faits vérifiés"
    assert c["Objet__c"] == "Relance" and c["Texte__c"] == "Bonjour,\nmerci de régler."
    assert c["Montant_Total__c"] == 1500.5
    assert c["Date_Preparation__c"] == "2026-10-15"
    assert c["Factures__c"].splitlines() == [
        f"F-1 — {euros(Decimal('1200.50'))} — 44 jours de retard",
        f"F-2 — {euros(Decimal('300'))} — 1 jour de retard",
    ]
    assert "1 200,50 €" in c["Factures__c"]
    assert c["Problemes__c"] == "Ton trop sec\nMontant à revoir"


def test_relance_sans_ton_ni_problemes():
    c = fiche_relance(relance(tone=None, problems=[])).champs
    assert "Ton__c" not in c and "Problemes__c" not in c


def test_tous_les_statuts_ont_un_libelle():
    assert set(STATUTS) == set(ReminderStatus)
    assert STATUTS[ReminderStatus.HUMAN] == "À traiter par un humain"


def test_fiche_manquante():
    f = fiche_fiche_manquante("Hôtel des Canuts")
    assert (f.objet, f.id_externe) == ("Task", "fiche-manquante:hotel des canuts")
    assert f.champs["Subject"] == "Compléter la fiche client : Hôtel des Canuts"
    assert f.champs["WhatId"] == {"objet": "Account", "Id_Agent__c": "client:hotel des canuts"}


def reponse(objet="Re: Relance [Réf. R-00007]", suspect=False):
    return {"id": 3, "subject": objet, "summary": "Paiement annoncé le 20.", "intent": "paiement_annonce",
            "proposed_action": "report", "suspicious": suspect}


def test_reponse_rattachee_a_sa_relance():
    f = fiche_reponse(reponse())
    assert (f.objet, f.id_externe) == ("Task", "reponse:3")
    assert f.champs["WhatId"] == {"objet": "Relance__c", "Id_Agent__c": "R-00007"}
    assert f.champs["Subject"] == "Réponse du client : Re: Relance [Réf. R-00007]"
    assert "Paiement annoncé le 20." in f.champs["Description"]


def test_reponse_suspecte_ou_sans_reference_ignoree():
    assert fiche_reponse(reponse(suspect=True)) is None
    assert fiche_reponse(reponse("Bonjour")) is None
    assert fiche_reponse(reponse("Re: plan [Réf. E-00002]")) is None


def test_reponse_objet_avec_e_decompose():
    objet = "Re: Relance [Réf. R-00007]".replace("é", "é")
    assert fiche_reponse(reponse(objet)).champs["WhatId"]["Id_Agent__c"] == "R-00007"


def test_reponse_reference_validee_echeancier_ignoree():
    assert fiche_reponse(reponse() | {"reminder_ref": "E-00002"}) is None


def test_reponse_reference_validee_sans_reference_dans_l_objet():
    f = fiche_reponse(reponse("Bonjour") | {"reminder_ref": "R-00007"})
    assert f.champs["WhatId"] == {"objet": "Relance__c", "Id_Agent__c": "R-00007"}


def test_reponse_description_limitee_a_32000():
    f = fiche_reponse(reponse() | {"summary": "x" * 40000})
    assert len(f.champs["Description"]) == 32000


def test_texte_de_relance_garde_la_limite_longue():
    assert len(fiche_relance(relance(body="x" * 40000)).champs["Texte__c"]) == 32768


def test_tous_les_tons_et_sources_ont_un_libelle_francais():
    assert set(TONS) == set(Tone) and set(SOURCES) == set(DraftSource)
    assert TONS[Tone.LIGHT] == "Léger" and SOURCES[DraftSource.FALLBACK] == "Modèle de texte de secours"
    # Ton__c : 80 caractères, Source__c : 40.
    assert all(len(v) <= 80 for v in TONS.values()) and all(len(v) <= 40 for v in SOURCES.values())
    for ton in Tone:
        for source in DraftSource:
            c = fiche_relance(relance(tone=ton, source=source)).champs
            assert c["Ton__c"] == TONS[ton] and c["Source__c"] == SOURCES[source]
