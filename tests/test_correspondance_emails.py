from datetime import date

from agent_emails.models import (
    Category, EmailResult, EmailStatus, FraudSeverity, FraudSignal, Urgency,
)
from agent_emails.pipeline.runner import RELANCE_NOTE
from agent_relances.models import Client

from agent_salesforce.correspondance.emails import fiches_email, id_email
from fabriques import email_trie

AUJOURDHUI = date(2026, 10, 15)
CANUTS = Client(name="Hôtel des Canuts", email="compta@hotel-canuts.fr", contact="Marie Dupont")
CLIENTS = [CANUTS]


def une(resultat, clients=CLIENTS):
    fiches = fiches_email(resultat, clients, AUJOURDHUI)
    assert len(fiches) == 1
    return fiches[0]


def test_fraude_ne_cree_qu_une_tache():
    r = email_trie(Category.COMPLAINT, EmailStatus.FRAUD, objet="Urgent virement")
    r.triage.fraud_reason = "IBAN modifié"
    r.fraud_signals = [FraudSignal(code="iban", severity=FraudSeverity.STRONG, message="IBAN différent")]
    f = une(r)
    assert f.objet == "Task"
    assert f.champs["Subject"] == "Email bloqué : Urgent virement"
    assert "IBAN modifié" in f.champs["Description"] and "IBAN différent" in f.champs["Description"]
    assert f.champs["Status"] == "Not Started" and f.champs["Priority"] == "High"
    assert f.champs["ActivityDate"] == "2026-10-15"
    assert "WhatId" not in f.champs


def test_fraude_sans_triage():
    r = email_trie(Category.COMPLAINT, EmailStatus.FRAUD)
    r.triage = None
    assert une(r).objet == "Task"


def test_erreur_et_ignore_ne_donnent_rien():
    for statut in (EmailStatus.ERROR, EmailStatus.IGNORED, EmailStatus.TO_IGNORE):
        assert fiches_email(email_trie(Category.COMPLAINT, statut), CLIENTS, AUJOURDHUI) == []


def test_sans_triage_rien():
    r = email_trie(Category.COMPLAINT)
    r.triage = None
    assert fiches_email(r, CLIENTS, AUJOURDHUI) == []


def test_reponse_a_une_relance_ignoree():
    r = email_trie(Category.INFORMATION, EmailStatus.TO_IGNORE, note=RELANCE_NOTE)
    assert fiches_email(r, CLIENTS, AUJOURDHUI) == []
    r = email_trie(Category.COMPLAINT, note=RELANCE_NOTE)
    assert fiches_email(r, CLIENTS, AUJOURDHUI) == []


def test_prospection_et_facture_rien():
    for cat in (Category.PROSPECTING, Category.INVOICE):
        assert fiches_email(email_trie(cat), CLIENTS, AUJOURDHUI) == []


def test_prospection_imitant_un_client_ne_cree_rien():
    r = email_trie(Category.PROSPECTING, de="compta@hotel-canuts.fr")
    assert fiches_email(r, CLIENTS, AUJOURDHUI) == []


def test_reclamation_client_connu_rattachee():
    r = email_trie(Category.COMPLAINT, de="Marie <compta@hotel-canuts.fr>", nom="Marie",
                   urgence=Urgency.HIGH, objet="Lampe cassée", resume="Lampe arrivée cassée",
                   corps="Bonjour, la lampe est cassée.")
    f = une(r)
    assert f.objet == "Case" and f.id_externe == id_email(r.email)
    c = f.champs
    assert c["Account"] == {"Id_Agent__c": "client:" + CANUTS.key}
    assert c["Contact"] == {"Id_Agent__c": "contact:compta@hotel-canuts.fr"}
    assert c["Subject"] == "Lampe cassée" and c["Origin"] == "Email" and c["Priority"] == "High"
    assert c["Description"] == "Lampe arrivée cassée\n\nBonjour, la lampe est cassée."
    assert c["Date_Reception__c"] == "2026-10-15T09:00:00+02:00"
    assert c["Categorie_Agent__c"] == "Réclamation"
    assert c["Brouillon_Reponse__c"] == r.draft
    assert c["A_Verifier__c"] is False
    assert c["SuppliedEmail"] == "compta@hotel-canuts.fr" and c["SuppliedName"] == "Marie"
    assert "Id_Agent__c" not in c


def test_meme_domaine_compte_sans_contact():
    f = une(email_trie(Category.INFORMATION, de="direction@hotel-canuts.fr"))
    assert "Account" in f.champs and "Contact" not in f.champs
    assert f.champs["Categorie_Agent__c"] == "Information"


def test_reclamation_inconnu_sans_compte():
    f = une(email_trie(Category.COMPLAINT))
    assert "Account" not in f.champs and "Contact" not in f.champs
    assert f.champs["Priority"] == "Medium"


def test_libelles_et_priorites():
    assert une(email_trie(Category.APPOINTMENT, urgence=Urgency.LOW)).champs["Priority"] == "Low"
    assert une(email_trie(Category.APPOINTMENT)).champs["Categorie_Agent__c"] == "Rendez-vous"


def test_suspect_a_verifier_sans_brouillon():
    f = une(email_trie(Category.COMPLAINT, EmailStatus.SUSPECT))
    assert f.champs["A_Verifier__c"] is True and "Brouillon_Reponse__c" not in f.champs
    f = une(email_trie(Category.COMPLAINT, EmailStatus.TO_CHECK))
    assert f.champs["A_Verifier__c"] is True and "Brouillon_Reponse__c" in f.champs


def test_devis_inconnu_sans_nom_ni_entreprise():
    r = email_trie(Category.QUOTE, de="contact@studio-lumen.fr", nom="",
                   extraction={"contact": {"name": None, "company": None}})
    f = une(r)
    assert f.objet == "Lead"
    assert f.champs["LastName"] == "contact" and f.champs["Company"] == "studio-lumen.fr"
    assert f.champs["Email"] == "contact@studio-lumen.fr" and f.champs["LeadSource"] == "Email"
    assert f.champs["Brouillon_Reponse__c"] == r.draft


def test_devis_sans_extraction():
    f = une(email_trie(Category.QUOTE, de="contact@studio-lumen.fr"))
    assert f.champs["LastName"] == "contact"


def test_devis_extraction_prioritaire():
    f = une(email_trie(Category.QUOTE, de="x@studio-lumen.fr", nom="Jo",
                       extraction={"contact": {"name": "Jeanne Roux", "company": "Studio Lumen"}}))
    assert f.champs["LastName"] == "Jeanne Roux" and f.champs["Company"] == "Studio Lumen"


def test_devis_particulier_webmail():
    f = une(email_trie(Category.QUOTE, de="paul@gmail.com", nom="Paul Martin"))
    assert f.champs["LastName"] == "Paul Martin" and f.champs["Company"] == "Particulier"


def test_devis_client_connu_opportunite():
    r = email_trie(Category.QUOTE, de="compta@hotel-canuts.fr", resume="Dix suspensions",
                   extraction={"contact": {"name": None, "company": None}, "product_or_service": "suspensions",
                               "quantity": "10", "desired_date": "décembre", "budget": "2000 €"})
    f = une(r)
    assert f.objet == "Opportunity"
    c = f.champs
    assert c["Name"] == "Devis – Dix suspensions" and c["StageName"] == "Qualification"
    assert c["CloseDate"] == "2026-11-14"
    assert c["Date_Reception__c"] == "2026-10-15T09:00:00+02:00"
    assert c["Account"] == {"Id_Agent__c": "client:" + CANUTS.key}
    for mot in ("suspensions", "10", "décembre", "2000 €"):
        assert mot in c["Description"]
    assert c["Brouillon_Reponse__c"] == r.draft


def test_textes_longs_coupes():
    r = email_trie(Category.COMPLAINT, objet="o" * 400, brouillon="b" * 40000, corps="c" * 40000)
    c = une(r).champs
    assert len(c["Subject"]) == 255 and len(c["Description"]) == 32000
    assert len(c["Brouillon_Reponse__c"]) == 32768
    r = email_trie(Category.QUOTE, de="compta@hotel-canuts.fr", resume="r" * 400)
    assert len(une(r).champs["Name"]) == 120


def test_descriptions_standard_limitees_a_32000():
    long = "x" * 40000
    devis = email_trie(Category.QUOTE, de="compta@hotel-canuts.fr", resume=long)
    assert len(une(devis).champs["Description"]) == 32000
    lead = email_trie(Category.QUOTE, de="x@studio-lumen.fr", resume=long)
    assert len(une(lead).champs["Description"]) == 32000
    fraude = email_trie(Category.COMPLAINT, EmailStatus.FRAUD)
    fraude.triage.fraud_reason = long
    assert len(une(fraude).champs["Description"]) == 32000


def test_id_email_stable_et_unique():
    a = email_trie(Category.INFORMATION, message_id="<abc@x.fr>").email
    assert id_email(a) == "email:abc@x.fr" == id_email(a)
    long1 = email_trie(Category.INFORMATION, message_id="<" + "a" * 200 + "1@x.fr>").email
    long2 = email_trie(Category.INFORMATION, message_id="<" + "a" * 200 + "2@x.fr>").email
    assert len(id_email(long1)) <= 120 and id_email(long1) != id_email(long2)
    assert id_email(long1) == id_email(long1)


def test_id_tache_fraude_borne_stable_et_distinct():
    r = email_trie(Category.COMPLAINT, EmailStatus.FRAUD, message_id="<" + "a" * 200 + "1@x.fr>")
    f = une(r)
    assert len(f.id_externe) <= 120
    assert f.id_externe == une(r).id_externe
    assert f.id_externe != id_email(r.email)
    court = email_trie(Category.COMPLAINT, EmailStatus.FRAUD, message_id="<c@x.fr>")
    assert une(court).id_externe == "email:c@x.fr:fraude"


def test_devis_suspect_devient_un_cas_a_verifier():
    for de, compte in (("compta@hotel-canuts.fr", True), ("x@studio-lumen.fr", False)):
        f = une(email_trie(Category.QUOTE, EmailStatus.SUSPECT, de=de))
        assert f.objet == "Case"
        c = f.champs
        assert c["A_Verifier__c"] is True and "Brouillon_Reponse__c" not in c
        assert c["Categorie_Agent__c"] == "Demande de devis"
        assert ("Account" in c) is compte


def test_suspect_de_toute_categorie_donne_un_cas_sans_brouillon():
    for cat in (Category.COMPLAINT, Category.APPOINTMENT, Category.INFORMATION, Category.QUOTE):
        f = une(email_trie(cat, EmailStatus.SUSPECT))
        assert f.objet == "Case" and f.champs["A_Verifier__c"] is True
        assert "Brouillon_Reponse__c" not in f.champs


def test_prospection_et_facture_suspectes_rien():
    for cat in (Category.PROSPECTING, Category.INVOICE):
        assert fiches_email(email_trie(cat, EmailStatus.SUSPECT), CLIENTS, AUJOURDHUI) == []


def test_nom_et_adresse_du_cas_limites_a_80():
    longue = "a" * 90 + "@studio-lumen.fr"
    c = une(email_trie(Category.COMPLAINT, de=longue, nom="N" * 100)).champs
    assert len(c["SuppliedName"]) == 80
    assert "SuppliedEmail" not in c  # une adresse coupée serait invalide : on ne l'envoie pas
    assert une(email_trie(Category.COMPLAINT, de="x@studio-lumen.fr")).champs["SuppliedEmail"] == "x@studio-lumen.fr"


def test_adresse_du_prospect_limitee_a_80():
    longue = "a" * 90 + "@studio-lumen.fr"
    c = une(email_trie(Category.QUOTE, de=longue, nom="Jo")).champs
    assert c["LastName"] == "Jo" and "Email" not in c
