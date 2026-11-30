"""Vérifie les métadonnées Salesforce (format source) écrites à la main."""
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

NS = {"m": "http://soap.sforce.com/2006/04/metadata"}
OBJETS = Path(__file__).resolve().parent.parent / "force-app/main/default/objects"

AVEC_ID_AGENT = ["Account", "Contact", "Case", "Lead", "Opportunity", "Facture__c", "Relance__c"]

# (objet, champ, type attendu)
CHAMPS = [
    ("Case", "Categorie_Agent__c", "Picklist"),
    ("Case", "Brouillon_Reponse__c", "LongTextArea"),
    ("Case", "A_Verifier__c", "Checkbox"),
    ("Lead", "Brouillon_Reponse__c", "LongTextArea"),
    ("Opportunity", "Brouillon_Reponse__c", "LongTextArea"),
    ("Facture__c", "Compte__c", "MasterDetail"),
    ("Facture__c", "Montant_HT__c", "Currency"),
    ("Facture__c", "TVA__c", "Currency"),
    ("Facture__c", "Montant_TTC__c", "Currency"),
    ("Facture__c", "Date_Emission__c", "Date"),
    ("Facture__c", "Echeance__c", "Date"),
    ("Facture__c", "Payee_Le__c", "Date"),
    ("Facture__c", "Statut_Paiement__c", "Text"),
    ("Relance__c", "Compte__c", "Lookup"),
    ("Relance__c", "Statut__c", "Picklist"),
    ("Relance__c", "Palier__c", "Text"),
    ("Relance__c", "Ton__c", "Text"),
    ("Relance__c", "Objet__c", "Text"),
    ("Relance__c", "Texte__c", "LongTextArea"),
    ("Relance__c", "Montant_Total__c", "Currency"),
    ("Relance__c", "Factures__c", "LongTextArea"),
    ("Relance__c", "Problemes__c", "LongTextArea"),
    ("Relance__c", "Source__c", "Text"),
]

STATUTS = [
    "À valider", "Validée", "Reportée", "Annulée",
    "À traiter par un humain", "Bloquée par le contrôle",
]


def champ(objet, nom):
    chemin = OBJETS / objet / "fields" / f"{nom}.field-meta.xml"
    assert chemin.exists(), f"champ absent : {chemin}"
    return ET.parse(chemin).getroot()


def valeur(racine, balise):
    el = racine.find(f"m:{balise}", NS)
    return None if el is None else el.text


@pytest.mark.parametrize("objet", AVEC_ID_AGENT)
def test_id_agent_externe_et_unique(objet):
    racine = champ(objet, "Id_Agent__c")
    assert valeur(racine, "type") == "Text"
    assert valeur(racine, "length") == "120"
    assert valeur(racine, "externalId") == "true"
    assert valeur(racine, "unique") == "true"
    assert valeur(racine, "label") == "Identifiant de l'agent"


def test_id_agent_sur_les_taches_sans_external_id():
    racine = champ("Activity", "Id_Agent__c")
    assert valeur(racine, "type") == "Text"
    assert valeur(racine, "length") == "120"
    assert valeur(racine, "externalId") in (None, "false")
    assert valeur(racine, "unique") in (None, "false")


@pytest.mark.parametrize("objet,nom,type_attendu", CHAMPS)
def test_champ_existe_avec_le_bon_type(objet, nom, type_attendu):
    assert valeur(champ(objet, nom), "type") == type_attendu


def test_montants_en_devise_16_2():
    for objet, nom in [("Facture__c", "Montant_HT__c"), ("Facture__c", "TVA__c"),
                       ("Facture__c", "Montant_TTC__c"), ("Relance__c", "Montant_Total__c")]:
        racine = champ(objet, nom)
        assert valeur(racine, "precision") == "16"
        assert valeur(racine, "scale") == "2"


def test_statuts_de_relance_dans_l_ordre():
    racine = champ("Relance__c", "Statut__c")
    valeurs = [v.text for v in racine.findall(".//m:value/m:fullName", NS)]
    assert valeurs == STATUTS


def test_categories_de_cas():
    racine = champ("Case", "Categorie_Agent__c")
    valeurs = [v.text for v in racine.findall(".//m:value/m:fullName", NS)]
    assert valeurs == ["Réclamation", "Rendez-vous", "Information", "Demande de devis"]


def test_formule_statut_paiement():
    formule = valeur(champ("Facture__c", "Statut_Paiement__c"), "formula")
    for morceau in ("Payee_Le__c", "TODAY()", "Payée", "En retard", "À payer"):
        assert morceau in formule


def test_objets_sur_mesure():
    for objet in ("Facture__c", "Relance__c"):
        racine = ET.parse(OBJETS / objet / f"{objet}.object-meta.xml").getroot()
        assert valeur(racine, "deploymentStatus") == "Deployed"
    relance = ET.parse(OBJETS / "Relance__c/Relance__c.object-meta.xml").getroot()
    assert valeur(relance, "enableActivities") == "true"


def test_projet_sfdx():
    import json
    racine = OBJETS.parents[3]
    projet = json.loads((racine / "sfdx-project.json").read_text())
    assert projet["packageDirectories"] == [{"path": "force-app", "default": True}]
    assert projet["sourceApiVersion"]


def test_facture_re_parentable():
    # Un upsert renvoie toujours Compte__c : sans re-parentage, Salesforce refuse le 2e passage.
    assert valeur(champ("Facture__c", "Compte__c"), "reparentableMasterDetail") == "true"
