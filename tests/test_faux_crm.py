from agent_salesforce.crm import Fiche
from agent_salesforce.textes import DESCRIPTION_STANDARD, TEXTE_COURT, TEXTE_LONG, TEXTE_MOYEN, coupe
from faux_crm import FauxCrm


def test_coupe_respecte_la_limite():
    assert coupe("a" * 300, 255) == "a" * 254 + "…"
    assert coupe(None, 255) is None and coupe("court", 255) == "court"
    assert (TEXTE_COURT, TEXTE_MOYEN, TEXTE_LONG) == (255, 4000, 32768)
    assert DESCRIPTION_STANDARD == 32000


def test_faux_crm_upsert_sans_doublon():
    crm = FauxCrm()
    fiche = Fiche("Account", "client:a", {"Name": "A"})
    premier = crm.envoyer(fiche)
    second = crm.envoyer(Fiche("Account", "client:a", {"Name": "A2"}))
    assert premier.ok and premier.cree is True
    assert second.ok and second.cree is False
    assert len(crm.fiches) == 1
    assert crm.fiches[("Account", "client:a")]["Name"] == "A2"
    assert crm.appels == 2


def test_faux_crm_refuse_une_reference_absente():
    crm = FauxCrm()
    contact = Fiche("Contact", "contact:x", {"LastName": "X", "Account": {"Id_Agent__c": "client:absent"}})
    resultat = crm.envoyer(contact)
    assert not resultat.ok and "référence introuvable" in resultat.erreur
    assert crm.fiches == {}
    crm.envoyer(Fiche("Account", "client:absent", {"Name": "A"}))
    assert crm.envoyer(contact).ok


def test_faux_crm_valide_compte_r_et_what_id():
    crm = FauxCrm()
    facture = Fiche("Facture__c", "facture:1", {"Compte__r": {"Id_Agent__c": "client:a"}})
    assert not crm.envoyer(facture).ok
    crm.envoyer(Fiche("Account", "client:a", {"Name": "A"}))
    assert crm.envoyer(facture).ok
    tache = Fiche("Task", "t:1", {"WhatId": {"objet": "Relance__c", "Id_Agent__c": "relance:1"}})
    assert "référence introuvable" in crm.envoyer(tache).erreur
    crm.envoyer(Fiche("Relance__c", "relance:1", {"Compte__r": {"Id_Agent__c": "client:a"}}))
    assert crm.envoyer(tache).ok


def test_faux_crm_refuser():
    crm = FauxCrm(refuser={"client:a"})
    resultat = crm.envoyer(Fiche("Account", "client:a", {"Name": "A"}))
    assert not resultat.ok and resultat.erreur
    assert crm.fiches == {}


def test_supprimer_ne_touche_que_les_fiches_du_pont():
    crm = FauxCrm()
    crm.envoyer(Fiche("Account", "client:a", {"Name": "A"}))
    crm.envoyer(Fiche("Account", "client:b", {"Name": "B"}))
    crm.fiches[("Account", "")] = {"Name": "Manuelle"}  # fiche saisie à la main, sans Id_Agent__c
    assert crm.supprimer_fiches_du_pont() == {
        "Task": 0, "Reponse_Client__c": 0, "Relance__c": 0, "Facture__c": 0, "Opportunity": 0,
        "Case": 0, "Lead": 0, "Contact": 0, "Account": 2,
    }
    assert list(crm.fiches) == [("Account", "")]


def test_faux_crm_what_id_vers_un_compte():
    crm = FauxCrm()
    tache = Fiche("Task", "t:2", {"WhatId": {"objet": "Account", "Id_Agent__c": "client:z"}})
    assert "référence introuvable : Account client:z" == crm.envoyer(tache).erreur
    crm.envoyer(Fiche("Account", "client:z", {"Name": "Z"}))
    assert crm.envoyer(tache).ok


def test_faux_crm_fusionne_et_vide():
    crm = FauxCrm()
    crm.envoyer(Fiche("Relance__c", "R-00001", {"Statut__c": "À valider", "Objet__c": "O", "Decision__c": "Approuver"}))
    crm.envoyer(Fiche("Relance__c", "R-00001", {"Statut__c": "Bloquée par le contrôle", "Decision__c": None}))
    champs = crm.fiches[("Relance__c", "R-00001")]
    assert champs == {"Statut__c": "Bloquée par le contrôle", "Objet__c": "O", "Decision__c": None}


def test_faux_crm_relances_du_pont():
    from agent_salesforce.crm import EtatRelance
    crm = FauxCrm()
    crm.envoyer(Fiche("Relance__c", "R-00001", {
        "Statut__c": "Décision enregistrée", "Decision__c": "Reporter", "Report_Jours__c": 3,
    }))
    crm.fiches[("Relance__c", "")] = {"Statut__c": "À valider"}  # saisie à la main : pas du pont
    crm.envoyer(Fiche("Account", "client:a", {"Name": "A"}))
    assert crm.relances_du_pont() == [EtatRelance("R-00001", "Décision enregistrée", "Reporter", 3, None, None, None)]


def test_faux_crm_regles_de_reponse():
    crm = FauxCrm()
    ref = "reponse:<a@x>"
    assert crm.envoyer(Fiche("Reponse_Client__c", ref, {"Statut__c": "Appliquée", "Suspecte__c": False})).ok  # création
    assert crm.envoyer(Fiche("Reponse_Client__c", ref, {"Statut__c": "À décider"})).ok
    refus = crm.envoyer(Fiche("Reponse_Client__c", ref, {"Statut__c": "Appliquée"}))
    assert not refus.ok and "Appliquee_Seulement_Si_Decidee" in refus.erreur
    assert crm.envoyer(Fiche("Reponse_Client__c", ref, {"Statut__c": "Appliquée", "Decision__c": "Confirmer"})).ok
    refus = crm.envoyer(Fiche("Reponse_Client__c", ref, {"Mensualites__c": 6}))
    assert not refus.ok and "Motif_Si_Derogation" in refus.erreur
    assert crm.envoyer(Fiche("Reponse_Client__c", ref, {"Mensualites__c": 6, "Motif_Derogation__c": "Trésorerie"})).ok
    refus = crm.envoyer(Fiche("Reponse_Client__c", ref, {"Suspecte__c": True}))
    assert not refus.ok and "Pas_De_Decision_Si_Suspecte" in refus.erreur
    assert crm.envoyer(Fiche("Reponse_Client__c", ref, {"Suspecte__c": True, "Decision__c": None})).ok


def test_faux_crm_reponses_du_pont():
    from agent_salesforce.crm import EtatReponse
    crm = FauxCrm()
    crm.envoyer(Fiche("Reponse_Client__c", "reponse:<a@x>", {
        "Statut__c": "Décision enregistrée", "Decision__c": "Confirmer", "Mensualites__c": 3,
    }))
    crm.fiches[("Reponse_Client__c", "")] = {"Statut__c": "À décider"}  # saisie à la main : pas du pont
    assert crm.reponses_du_pont() == [EtatReponse("reponse:<a@x>", "Décision enregistrée", "Confirmer", 3, None, None)]
