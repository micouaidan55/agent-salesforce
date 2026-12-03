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
    ("Relance__c", "Decision__c", "Picklist"),
    ("Relance__c", "Report_Jours__c", "Number"),
    ("Relance__c", "Raison_Annulation__c", "Text"),
    ("Relance__c", "Raison_Controle__c", "LongTextArea"),
    ("Relance__c", "Date_Preparation__c", "Date"),
    ("Case", "Date_Reception__c", "DateTime"),
    ("Opportunity", "Date_Reception__c", "DateTime"),
    ("Facture__c", "Anomalies__c", "LongTextArea"),
    ("Facture__c", "Verifiee_Le__c", "Date"),
]

NOUVEAUX_CHAMPS = [
    ("Relance__c", "Decision__c"), ("Relance__c", "Report_Jours__c"),
    ("Relance__c", "Raison_Annulation__c"), ("Relance__c", "Raison_Controle__c"),
    ("Relance__c", "Date_Preparation__c"),
    ("Case", "Date_Reception__c"), ("Opportunity", "Date_Reception__c"),
    ("Facture__c", "Anomalies__c"), ("Facture__c", "Verifiee_Le__c"),
]
RACINE = OBJETS.parents[3]
DEFAUT = RACINE / "force-app/main/default"

STATUTS = [
    "À valider", "Décision enregistrée", "Validée", "Reportée", "Annulée",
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


def test_decisions_de_relance():
    racine = champ("Relance__c", "Decision__c")
    valeurs = [v.text for v in racine.findall(".//m:value/m:fullName", NS)]
    assert valeurs == ["Approuver", "Reporter", "Annuler"]
    # Le vide veut dire « pas de décision » : la liste n'est pas restreinte.
    assert valeur(racine.find("m:valueSet", NS), "restricted") in (None, "false")


def test_report_par_defaut_7_jours():
    racine = champ("Relance__c", "Report_Jours__c")
    assert valeur(racine, "precision") == "2"
    assert valeur(racine, "scale") == "0"
    assert valeur(racine, "defaultValue") == "7"


def regle(nom):
    chemin = OBJETS / "Relance__c/validationRules" / f"{nom}.validationRule-meta.xml"
    assert chemin.exists(), f"règle absente : {chemin}"
    return ET.parse(chemin).getroot()


def test_regles_de_validation():
    validee = regle("Validee_Seulement_Si_Approuvee")
    assert valeur(validee, "active") == "true"
    formule = valeur(validee, "errorConditionFormula")
    assert "Validée" in formule and "Approuver" in formule
    assert "ISCHANGED" in formule and "ISNEW" in formule
    annulation = regle("Raison_Si_Annulation")
    assert valeur(annulation, "active") == "true"
    formule = valeur(annulation, "errorConditionFormula")
    assert "Annuler" in formule and "ISBLANK" in formule


def test_listes():
    facture = DEFAUT / "objects/Facture__c/listViews/Impayees.listView-meta.xml"
    relance = DEFAUT / "objects/Relance__c/listViews/En_Attente_De_Decision.listView-meta.xml"
    for chemin in (facture, relance):
        assert chemin.exists(), f"liste absente : {chemin}"
        assert ET.parse(chemin).getroot().tag.endswith("ListView")
    f = ET.parse(facture).getroot().find("m:filters", NS)
    assert valeur(f, "field") == "Statut_Paiement__c"
    assert valeur(f, "operation") == "notEqual" and valeur(f, "value") == "Payée"
    r = ET.parse(relance).getroot().find("m:filters", NS)
    assert valeur(r, "field") == "Statut__c"
    assert "À valider" in valeur(r, "value") and "Bloquée par le contrôle" in valeur(r, "value")


def test_permset_couvre_les_champs_de_decision():
    racine = ET.parse(DEFAUT / "permissionsets/Pont_Agents.permissionset-meta.xml").getroot()
    droits = {valeur(f, "field"): valeur(f, "editable")
              for f in racine.findall("m:fieldPermissions", NS)}
    for objet, nom in NOUVEAUX_CHAMPS:
        assert droits.get(f"{objet}.{nom}") == "true", f"{objet}.{nom}"


def test_rapport_des_impayes():
    dossier = DEFAUT / "reports/Atelier_Lumiere"
    assert (DEFAUT / "reports/Atelier_Lumiere.reportFolder-meta.xml").exists()
    rapport = ET.parse(dossier / "Impayes_Par_Client.report-meta.xml").getroot()
    assert valeur(rapport, "format") == "Summary"
    assert "Montant_TTC__c" in ET.tostring(rapport, encoding="unicode")


def flux(nom):
    chemin = DEFAUT / "flows" / f"{nom}.flow-meta.xml"
    assert chemin.exists(), f"flow absent : {chemin}"
    return ET.parse(chemin).getroot()


def textes(racine):
    return [e.text for e in racine.iter() if e.text and e.text.strip()]


TEXTE_FINAL = "<p>Décision enregistrée : l'agent l'applique, le statut change d'ici une à deux minutes.</p>"
TEXTE_FINAL_SOUPLE = ("<p>Décision enregistrée, mais l'appel à l'agent a échoué : "
                      "utilisez « Appliquer les décisions » plus tard.</p>")


def verifie_appel_pont(racine, compte):
    appel = trouve(racine, "actionCalls", "Appliquer_les_decisions")
    assert valeur(appel, "actionName") == "AgentPont"
    assert valeur(appel, "actionType") == "apex"
    entrees = {valeur(i, "name"): i.find("m:value", NS) for i in appel.findall("m:inputParameters", NS)}
    assert entrees["action"].findtext("m:stringValue", namespaces=NS) == "appliquer_decisions"
    assert entrees["compteId"].findtext("m:elementReference", namespaces=NS) == compte
    sorties = {valeur(o, "name"): valeur(o, "assignToReference") for o in appel.findall("m:outputParameters", NS)}
    assert sorties == {"demandeId": "varDemandeAgent", "message": "varMessageAgent"}
    assert appel.findtext("m:connector/m:targetReference", namespaces=NS) == "Demande_prise"
    prise = trouve(racine, "decisions", "Demande_prise")
    assert prise.findtext("m:rules/m:connector/m:targetReference", namespaces=NS) == "Ecran_final"
    assert conditions(prise.find("m:rules", NS))[0][:2] == ("varDemandeAgent", "IsNull")
    refus = trouve(racine, "screens", prise.findtext("m:defaultConnector/m:targetReference", namespaces=NS))
    assert "{!varMessageAgent}" in " ".join(textes(refus))
    souple = trouve(racine, "screens", appel.findtext("m:faultConnector/m:targetReference", namespaces=NS))
    assert [valeur(c, "fieldText") for c in souple.findall("m:fields", NS)] == [TEXTE_FINAL_SOUPLE]
    assert compte.split(".")[1] in [q.text for q in racine.iter("{%s}queriedFields" % NS["m"])]


def trouve(racine, balise, nom):
    for e in racine.findall(f"m:{balise}", NS):
        if valeur(e, "name") == nom:
            return e
    raise AssertionError(f"{balise} {nom} absent")


def champ_ecran(ecran, nom):
    for c in ecran.findall("m:fields", NS):
        if valeur(c, "name") == nom:
            return c
    raise AssertionError(f"champ {nom} absent")


def conditions(element):
    return [(valeur(c, "leftValueReference"), valeur(c, "operator"),
             c.findtext("m:rightValue/m:stringValue", namespaces=NS))
            for c in element.iter("{%s}conditions" % NS["m"])]


def test_flow_decider():
    racine = flux("Decider_Relance")
    assert valeur(racine, "processType") == "Flow"
    assert valeur(racine, "status") == "Active"
    assert valeur(racine, "apiVersion") == "62.0"
    entree = trouve(racine, "variables", "recordId")
    assert valeur(entree, "isInput") == "true"

    # la décision d'entrée
    entree_dec = trouve(racine, "decisions", "Statut_ouvert")
    regle = entree_dec.find("m:rules", NS)
    assert valeur(regle, "conditionLogic") == "(1 OR 2) AND 3"
    conds = conditions(regle)
    assert [c[2] for c in conds[:2]] == ["À valider", "Bloquée par le contrôle"]
    assert all(c[0] == "Relance.Statut__c" and c[1] == "EqualTo" for c in conds[:2])
    assert conds[2][:2] == ("Relance.Id_Agent__c", "IsNull")  # fiche inconnue du pont : « déjà traitée »
    assert regle.findall("m:conditions", NS)[2].findtext("m:rightValue/m:booleanValue", namespaces=NS) == "false"
    assert regle.findtext("m:connector/m:targetReference", namespaces=NS) == "Ecran_relire"
    defaut = entree_dec.findtext("m:defaultConnector/m:targetReference", namespaces=NS)
    ecran_deja = trouve(racine, "screens", defaut)
    assert [valeur(c, "fieldText") for c in ecran_deja.findall("m:fields", NS)] == [
        "<p>Cette relance a déjà été traitée.</p>"]
    assert ecran_deja.find("m:connector", NS) is None

    # écran 2 : choix, jours, raison
    decision = trouve(racine, "screens", "Ecran_decision")
    radio = champ_ecran(decision, "Decision_choisie")
    assert valeur(radio, "fieldType") == "RadioButtons"
    refs = [r.text for r in radio.findall("m:choiceReferences", NS)]
    valeurs = [trouve(racine, "choices", r).findtext("m:value/m:stringValue", namespaces=NS)
               for r in refs]
    assert valeurs == ["Approuver", "Reporter", "Annuler"]
    jours = champ_ecran(decision, "Jours")
    assert jours.findtext("m:defaultValue/m:numberValue", namespaces=NS) == "7.0"
    formule = jours.findtext("m:validationRule/m:formulaExpression", namespaces=NS)
    assert ">= 1" in formule and "<= 90" in formule
    assert [c[1:] for c in conditions(jours.find("m:visibilityRule", NS))] == [("EqualTo", "Reporter")]
    raison = champ_ecran(decision, "Raison")
    assert valeur(raison, "isRequired") == "true"
    assert [c for c in conditions(raison.find("m:visibilityRule", NS))] == [
        ("Decision_choisie", "EqualTo", "Annuler")]
    assert "TRIM" in raison.findtext("m:validationRule/m:formulaExpression", namespaces=NS)

    # la mise à jour
    maj = trouve(racine, "recordUpdates", "Enregistrer_la_decision")
    ecrits = {valeur(i, "field"): i.find("m:value", NS) for i in maj.findall("m:inputAssignments", NS)}
    assert ecrits["Statut__c"].findtext("m:stringValue", namespaces=NS) == "Décision enregistrée"
    assert ecrits["Decision__c"].findtext("m:elementReference", namespaces=NS) == "Decision_choisie"
    assert ecrits["Report_Jours__c"].findtext("m:elementReference", namespaces=NS) == "varJours"
    assert ecrits["Raison_Annulation__c"].findtext("m:elementReference", namespaces=NS) == "varRaison"
    assert ecrits["Objet__c"].findtext("m:elementReference", namespaces=NS) == "Objet"
    assert ecrits["Texte__c"].findtext("m:elementReference", namespaces=NS) == "Texte"
    # Raison_Controle__c est vidé : variable jamais affectée
    vide = ecrits["Raison_Controle__c"].findtext("m:elementReference", namespaces=NS)
    assert vide == "varVide"
    assert not [a for a in racine.iter("{%s}assignToReference" % NS["m"]) if a.text == vide]
    assert maj.findtext("m:connector/m:targetReference", namespaces=NS) == "Appliquer_les_decisions"
    echec = trouve(racine, "screens", maj.findtext("m:faultConnector/m:targetReference", namespaces=NS))
    assert [valeur(c, "fieldText") for c in echec.findall("m:fields", NS)] == [
        "<p>L'enregistrement a échoué : {!$Flow.FaultMessage}</p>"]

    # l'action Apex part après la mise à jour ; écran final
    verifie_appel_pont(racine, "Relance.Compte__c")
    final = trouve(racine, "screens", "Ecran_final")
    assert [valeur(c, "fieldText") for c in final.findall("m:fields", NS)] == [TEXTE_FINAL]


def test_flow_bloquee():
    racine = flux("Relance_Bloquee_Tache")
    assert valeur(racine, "processType") == "AutoLaunchedFlow"
    assert valeur(racine, "status") == "Active"
    debut = racine.find("m:start", NS)
    assert valeur(debut, "object") == "Relance__c"
    assert valeur(debut, "recordTriggerType") == "Update"
    assert "Bloquée par le contrôle" in textes(debut)
    creations = racine.findall("m:recordCreates", NS)
    assert [valeur(c, "object") for c in creations] == ["Task"]
    assert "Not Started" in textes(creations[0])


def test_action_decider():
    chemin = DEFAUT / "quickActions/Relance__c.Decider.quickAction-meta.xml"
    assert chemin.exists()
    racine = ET.parse(chemin).getroot()
    assert valeur(racine, "type") == "Flow"
    assert valeur(racine, "flowDefinition") == "Decider_Relance"
    mise_en_page = ET.parse(DEFAUT / "layouts/Relance__c-Presentation Relance.layout-meta.xml").getroot()
    listes = mise_en_page.findall("m:platformActionList/m:platformActionListItems", NS)
    assert [(valeur(i, "actionName"), valeur(i, "actionType")) for i in listes] == [
        ("Relance__c.Decider", "QuickAction")]
    # la fiche est en lecture seule : toute décision passe par le Flow
    champs = {valeur(i, "field"): valeur(i, "behavior") for i in mise_en_page.iter("{%s}layoutItems" % NS["m"])}
    for nom in ("Statut__c", "Decision__c", "Report_Jours__c", "Raison_Annulation__c", "Raison_Controle__c",
                "Objet__c", "Texte__c", "Montant_Total__c", "Factures__c", "Problemes__c", "Palier__c",
                "Ton__c", "Source__c", "Date_Preparation__c"):
        assert champs[nom] == "Readonly", nom


def test_flowtest_bloquee():
    chemin = DEFAUT / "flowtests/Relance_Bloquee_Tache_Test.flowtest-meta.xml"
    assert valeur(ET.parse(chemin).getroot(), "flowApiName") == "Relance_Bloquee_Tache"


def test_chronologie_client():
    classes = DEFAUT / "classes"
    for nom in ("ChronologieClient", "ChronologieClient_Test", "RelanceBloqueeTache_Test"):
        assert (classes / f"{nom}.cls").exists()
        assert (classes / f"{nom}.cls-meta.xml").exists()
    source = (classes / "ChronologieClient.cls").read_text(encoding="utf-8")
    assert "public with sharing class ChronologieClient" in source
    assert "@AuraEnabled(cacheable=true)" in source
    lwc = DEFAUT / "lwc/chronologieClient"
    html = (lwc / "chronologieClient.html").read_text(encoding="utf-8")
    assert "Chronologie du client" in html and "Aucun événement" in html
    assert "ChronologieClient.pour" in (lwc / "chronologieClient.js").read_text(encoding="utf-8")
    meta = ET.parse(lwc / "chronologieClient.js-meta.xml").getroot()
    assert valeur(meta, "isExposed") == "true"
    assert "lightning__RecordPage" in textes(meta)
    assert "Account" in textes(meta)


def test_page_lightning_du_compte():
    racine = ET.parse(DEFAUT / "flexipages/Fiche_Client_Atelier.flexipage-meta.xml").getroot()
    assert valeur(racine, "sobjectType") == "Account"
    assert valeur(racine, "type") == "RecordPage"
    assert "c:chronologieClient" in textes(racine)
    assert "Standard.Tab.relatedLists" in textes(racine)
    assert "Standard.Tab.detail" in textes(racine)


def test_permset_donne_acces_a_la_chronologie():
    racine = ET.parse(DEFAUT / "permissionsets/Pont_Agents.permissionset-meta.xml").getroot()
    classes = [valeur(c, "apexClass") for c in racine.findall("m:classAccesses", NS)]
    assert "ChronologieClient" in classes


def test_page_du_compte_activee_par_defaut():
    racine = ET.parse(OBJETS / "Account/Account.object-meta.xml").getroot()
    actions = racine.findall("m:actionOverrides", NS)
    assert [(valeur(a, "actionName"), valeur(a, "type"), valeur(a, "content")) for a in actions] == [
        ("View", "Flexipage", "Fiche_Client_Atelier")]


REPONSE_CHAMPS = [
    ("Id_Agent__c", "Text"), ("Compte__c", "Lookup"), ("Relance__c", "Lookup"), ("Expediteur__c", "Email"),
    ("Date_Reception__c", "DateTime"), ("Resume__c", "LongTextArea"), ("Intention__c", "Picklist"),
    ("Action_Proposee__c", "Picklist"), ("Jusqu_Au__c", "Date"), ("Mensualites_Demandees__c", "Number"),
    ("Suspecte__c", "Checkbox"), ("Statut__c", "Picklist"), ("Decision__c", "Picklist"),
    ("Mensualites__c", "Number"), ("Motif_Derogation__c", "Text"), ("Raison_Controle__c", "LongTextArea"),
]
REPONSE_LISTES = {
    "Intention__c": ["Paiement annoncé", "Date de paiement promise", "Demande d'échéancier",
                     "Accord sur l'échéancier", "Contestation", "Autre"],
    "Action_Proposee__c": ["Report", "Suspension", "Proposer un échéancier", "Activer l'échéancier",
                           "À traiter par un humain", "Sans objet"],
    "Statut__c": ["À décider", "Décision enregistrée", "Appliquée", "Écartée", "Bloquée par le contrôle",
                  "Suspecte : non proposée", "Non rattachée"],
    "Decision__c": ["Confirmer", "Écarter", "Accord par téléphone"],
}


def test_reponse_client_metadonnees():
    for nom, type_attendu in REPONSE_CHAMPS:
        assert valeur(champ("Reponse_Client__c", nom), "type") == type_attendu, nom
    for nom, attendues in REPONSE_LISTES.items():
        racine = champ("Reponse_Client__c", nom)
        assert [v.text for v in racine.findall(".//m:value/m:fullName", NS)] == attendues, nom
    ident = champ("Reponse_Client__c", "Id_Agent__c")
    assert valeur(ident, "externalId") == "true" and valeur(ident, "unique") == "true"
    assert valeur(ident, "length") == "255"
    assert valeur(champ("Reponse_Client__c", "Compte__c"), "referenceTo") == "Account"
    assert valeur(champ("Reponse_Client__c", "Relance__c"), "referenceTo") == "Relance__c"
    assert valeur(champ("Reponse_Client__c", "Resume__c"), "length") == "4000"
    for nom in ("Mensualites_Demandees__c", "Mensualites__c"):
        racine = champ("Reponse_Client__c", nom)
        assert (valeur(racine, "precision"), valeur(racine, "scale")) == ("2", "0")
    objet = ET.parse(OBJETS / "Reponse_Client__c/Reponse_Client__c.object-meta.xml").getroot()
    assert valeur(objet, "deploymentStatus") == "Deployed"
    assert (OBJETS / "Reponse_Client__c/listViews/A_Decider.listView-meta.xml").exists()
    assert (DEFAUT / "tabs/Reponse_Client__c.tab-meta.xml").exists()
    assert (DEFAUT / "layouts/Reponse_Client__c-Presentation Reponse.layout-meta.xml").exists()


def test_reponse_client_permset_lecture_et_modification():
    racine = ET.parse(DEFAUT / "permissionsets/Pont_Agents.permissionset-meta.xml").getroot()
    droits = {f.find("m:field", NS).text: (f.find("m:readable", NS).text, f.find("m:editable", NS).text)
              for f in racine.findall("m:fieldPermissions", NS)}
    for nom, _ in REPONSE_CHAMPS:
        chemin = OBJETS / "Reponse_Client__c/fields" / f"{nom}.field-meta.xml"
        if valeur(ET.parse(chemin).getroot(), "required") == "true":
            continue
        assert droits.get(f"Reponse_Client__c.{nom}") == ("true", "true"), nom
    objets = {o.find("m:object", NS).text for o in racine.findall("m:objectPermissions", NS)}
    assert "Reponse_Client__c" in objets
    assert "Reponse_Client__c" in {t.find("m:tab", NS).text for t in racine.findall("m:tabSettings", NS)}


def regle_reponse(nom):
    chemin = OBJETS / "Reponse_Client__c/validationRules" / f"{nom}.validationRule-meta.xml"
    assert chemin.exists(), f"règle absente : {chemin}"
    return ET.parse(chemin).getroot()


def test_decision_de_reponse_restreinte():
    assert valeur(champ("Reponse_Client__c", "Decision__c").find(".//m:valueSet", NS), "restricted") == "true"


def test_regles_de_validation_des_reponses():
    attendues = {
        "Pas_De_Decision_Si_Suspecte": (
            'Suspecte__c && NOT(ISBLANK(TEXT(Decision__c)))',
            "Une réponse suspecte n'est jamais confirmée : traitez-la à la main."),
        "Appliquee_Seulement_Si_Decidee": (
            'AND(NOT(ISNEW()), ISCHANGED(Statut__c), ISPICKVAL(Statut__c, "Appliquée"), ISBLANK(TEXT(Decision__c)))',
            "Une réponse ne passe à Appliquée qu'après une décision."),
        "Motif_Si_Derogation": (
            'Mensualites__c > 4 && ISBLANK(Motif_Derogation__c)',
            "Au-delà de 4 mensualités, écrivez le motif de la dérogation."),
    }
    for nom, (formule, message) in attendues.items():
        racine = regle_reponse(nom)
        assert valeur(racine, "active") == "true", nom
        assert valeur(racine, "errorConditionFormula") == formule, nom
        assert valeur(racine, "errorMessage") == message, nom


def test_flow_decider_reponse():
    racine = flux("Decider_Reponse")
    assert valeur(racine, "processType") == "Flow"
    assert valeur(racine, "status") == "Active"
    assert valeur(racine, "apiVersion") == "62.0"
    assert valeur(trouve(racine, "variables", "recordId"), "isInput") == "true"
    assert valeur(trouve(racine, "variables", "Reponse"), "objectType") == "Reponse_Client__c"
    assert valeur(trouve(racine, "recordLookups", "Lire_la_reponse"), "object") == "Reponse_Client__c"

    # garde d'entrée : deux cas, sinon écran « ne se décide pas ici »
    garde = trouve(racine, "decisions", "Peut_se_decider")
    regles = {valeur(r, "name"): r for r in garde.findall("m:rules", NS)}
    normal = regles["A_decider"]
    assert valeur(normal, "conditionLogic") == "(1 OR 2) AND 3 AND 4"
    assert [c[2] for c in conditions(normal)[:2]] == ["À décider", "Bloquée par le contrôle"]
    assert [c[:2] for c in conditions(normal)] == [
        ("Reponse.Statut__c", "EqualTo"), ("Reponse.Statut__c", "EqualTo"),
        ("Reponse.Suspecte__c", "EqualTo"), ("Reponse.Id_Agent__c", "IsNull")]
    assert normal.findall("m:conditions", NS)[2].findtext("m:rightValue/m:booleanValue", namespaces=NS) == "false"
    assert normal.findall("m:conditions", NS)[3].findtext("m:rightValue/m:booleanValue", namespaces=NS) == "false"
    assert normal.findtext("m:connector/m:targetReference", namespaces=NS) == "Ecran_lire"
    tel = regles["Accord_telephone"]
    assert valeur(tel, "conditionLogic") == "1 AND 2 AND 3"
    assert conditions(tel) == [
        ("Reponse.Statut__c", "EqualTo", "Appliquée"),
        ("Reponse.Action_Proposee__c", "EqualTo", "Proposer un échéancier"),
        ("Reponse.Id_Agent__c", "IsNull", None)]
    assert tel.findtext("m:connector/m:targetReference", namespaces=NS) == "Ecran_accord"
    refus = trouve(racine, "screens", garde.findtext("m:defaultConnector/m:targetReference", namespaces=NS))
    texte = " ".join(textes(refus))
    assert "Cette réponse ne se décide pas ici" in texte
    assert "{!Reponse.Statut__c}" in texte

    # écran 1 : Confirmer / Écarter, mensualités 2 à 12, motif au-delà de 4
    lire = trouve(racine, "screens", "Ecran_lire")
    radio = champ_ecran(lire, "Decision_choisie")
    refs = [r.text for r in radio.findall("m:choiceReferences", NS)]
    assert [trouve(racine, "choices", r).findtext("m:value/m:stringValue", namespaces=NS)
            for r in refs] == ["Confirmer", "Écarter"]
    mens = champ_ecran(lire, "Mensualites")
    assert valeur(mens, "isRequired") in (None, "false")  # vide = « le code choisit »
    assert mens.find("m:defaultValue", NS) is None
    formule = mens.findtext("m:validationRule/m:formulaExpression", namespaces=NS)
    assert ">= 2" in formule and "<= 12" in formule and "ISBLANK" in formule
    assert conditions(mens.find("m:visibilityRule", NS))[0] == ("Decision_choisie", "EqualTo", "Confirmer")
    assert ("Reponse.Action_Proposee__c", "EqualTo", "Proposer un échéancier") in conditions(
        mens.find("m:visibilityRule", NS))
    motif = champ_ecran(lire, "Motif")
    assert conditions(motif.find("m:visibilityRule", NS))[1][:2] == ("Mensualites", "GreaterThan")
    assert "TRIM" in motif.findtext("m:validationRule/m:formulaExpression", namespaces=NS)

    # écran accord par téléphone : un seul choix
    accord = champ_ecran(trouve(racine, "screens", "Ecran_accord"), "Decision_accord")
    refs = [r.text for r in accord.findall("m:choiceReferences", NS)]
    assert [trouve(racine, "choices", r).findtext("m:value/m:stringValue", namespaces=NS)
            for r in refs] == ["Accord par téléphone"]

    # mise à jour
    maj = trouve(racine, "recordUpdates", "Enregistrer_la_decision")
    assert valeur(maj, "object") == "Reponse_Client__c"
    ecrits = {valeur(i, "field"): i.find("m:value", NS) for i in maj.findall("m:inputAssignments", NS)}
    assert ecrits["Statut__c"].findtext("m:stringValue", namespaces=NS) == "Décision enregistrée"
    assert ecrits["Decision__c"].findtext("m:elementReference", namespaces=NS) == "varDecision"
    assert ecrits["Mensualites__c"].findtext("m:elementReference", namespaces=NS) == "varMensualites"
    assert ecrits["Motif_Derogation__c"].findtext("m:elementReference", namespaces=NS) == "varMotif"
    vide = ecrits["Raison_Controle__c"].findtext("m:elementReference", namespaces=NS)
    assert vide == "varVide"
    assert not [a for a in racine.iter("{%s}assignToReference" % NS["m"]) if a.text == vide]
    decisions_posees = [a.findtext("m:value/m:stringValue", namespaces=NS)
                        for a in racine.iter("{%s}assignmentItems" % NS["m"])
                        if valeur(a, "assignToReference") == "varDecision"]
    assert "Accord par téléphone" in decisions_posees and "Écarter" in decisions_posees
    echec = trouve(racine, "screens", maj.findtext("m:faultConnector/m:targetReference", namespaces=NS))
    assert "{!$Flow.FaultMessage}" in " ".join(textes(echec))
    assert maj.findtext("m:connector/m:targetReference", namespaces=NS) == "Appliquer_les_decisions"
    verifie_appel_pont(racine, "Reponse.Compte__c")
    final = trouve(racine, "screens", "Ecran_final")
    assert [valeur(c, "fieldText") for c in final.findall("m:fields", NS)] == [TEXTE_FINAL]


def test_action_decider_reponse():
    chemin = DEFAUT / "quickActions/Reponse_Client__c.Decider.quickAction-meta.xml"
    assert chemin.exists()
    racine = ET.parse(chemin).getroot()
    assert valeur(racine, "type") == "Flow"
    assert valeur(racine, "flowDefinition") == "Decider_Reponse"
    mise_en_page = ET.parse(DEFAUT / "layouts/Reponse_Client__c-Presentation Reponse.layout-meta.xml").getroot()
    listes = mise_en_page.findall("m:platformActionList/m:platformActionListItems", NS)
    assert [(valeur(i, "actionName"), valeur(i, "actionType")) for i in listes] == [
        ("Reponse_Client__c.Decider", "QuickAction")]
    champs = {valeur(i, "field"): valeur(i, "behavior") for i in mise_en_page.iter("{%s}layoutItems" % NS["m"])}
    for nom, _ in REPONSE_CHAMPS:
        assert champs[nom] == "Readonly", nom


def test_accord_telephone_conserve_mensualites_et_motif():
    racine = flux("Decider_Reponse")
    champs = {c.text for c in racine.find("m:recordLookups", NS).findall("m:queriedFields", NS)}
    assert {"Mensualites__c", "Motif_Derogation__c"} <= champs
    accord = trouve(racine, "assignments", "Retenir_l_accord")
    posees = {valeur(a, "assignToReference"): a.findtext("m:value/m:elementReference", namespaces=NS)
              for a in accord.findall("m:assignmentItems", NS)}
    assert posees["varMensualites"] == "Reponse.Mensualites__c"
    assert posees["varMotif"] == "Reponse.Motif_Derogation__c"


def test_verification_des_factures():
    anomalies = champ("Facture__c", "Anomalies__c")
    assert valeur(anomalies, "length") == "4000"
    mise_en_page = ET.parse(DEFAUT / "layouts/Facture__c-Presentation Facture.layout-meta.xml").getroot()
    champs = [i.findtext("m:field", namespaces=NS) for i in mise_en_page.iter("{%s}layoutItems" % NS["m"])]
    assert "Anomalies__c" in champs and "Verifiee_Le__c" in champs


# --- Étape C, tâche 5 : Salesforce demande un travail au pont -------------------------------

DEMANDE_CHAMPS = [
    ("Compte__c", "Lookup"), ("Action__c", "Picklist"), ("Statut__c", "Picklist"),
    ("Message__c", "LongTextArea"), ("Cout_USD__c", "Number"), ("Duree_S__c", "Number"),
]
DEMANDE_ACTIONS = [
    ("verifier_factures", "Vérifier les factures"),
    ("preparer_relance", "Préparer la relance"),
    ("lire_reponses", "Lire les réponses"),
    ("appliquer_decisions", "Appliquer les décisions"),
    ("synchroniser", "Rejouer la matinée"),
]


def test_demande_agent_metadonnees():
    objet = ET.parse(OBJETS / "Demande_Agent__c/Demande_Agent__c.object-meta.xml").getroot()
    assert valeur(objet, "deploymentStatus") == "Deployed"
    nom = objet.find("m:nameField", NS)
    assert valeur(nom, "type") == "AutoNumber"
    assert valeur(nom, "displayFormat") == "D-{00000}"
    for nom_champ, type_attendu in DEMANDE_CHAMPS:
        assert valeur(champ("Demande_Agent__c", nom_champ), "type") == type_attendu, nom_champ
    assert valeur(champ("Demande_Agent__c", "Compte__c"), "referenceTo") == "Account"
    action = champ("Demande_Agent__c", "Action__c")
    assert [(v.findtext("m:fullName", namespaces=NS), v.findtext("m:label", namespaces=NS))
            for v in action.findall(".//m:value", NS)] == DEMANDE_ACTIONS
    assert valeur(action.find("m:valueSet", NS), "restricted") == "true"
    statut = champ("Demande_Agent__c", "Statut__c")
    assert [v.text for v in statut.findall(".//m:value/m:fullName", NS)] == [
        "En attente", "En cours", "Terminée", "Erreur"]
    assert valeur(champ("Demande_Agent__c", "Message__c"), "length") == "32000"
    for nom_champ, precision, echelle in [("Cout_USD__c", "6", "4"), ("Duree_S__c", "6", "1")]:
        racine = champ("Demande_Agent__c", nom_champ)
        assert (valeur(racine, "precision"), valeur(racine, "scale")) == (precision, echelle), nom_champ
    assert (DEFAUT / "tabs/Demande_Agent__c.tab-meta.xml").exists()
    assert (DEFAUT / "layouts/Demande_Agent__c-Presentation Demande.layout-meta.xml").exists()
    compte = ET.parse(DEFAUT / "layouts/Account-Account Layout.layout-meta.xml").getroot()
    listes = [valeur(r, "relatedList") for r in compte.findall("m:relatedLists", NS)]
    assert "Demande_Agent__c.Compte__c" in listes


def test_identifiants_nommes_sans_secret():
    externe = ET.parse(DEFAUT / "externalCredentials/Pont_Agents.externalCredential-meta.xml").getroot()
    assert valeur(externe, "authenticationProtocol") == "Custom"
    parametres = [(valeur(p, "parameterName"), valeur(p, "parameterType"), valeur(p, "parameterValue"))
                  for p in externe.findall("m:externalCredentialParameters", NS)]
    assert ("Pont", "NamedPrincipal", None) in parametres
    # Aucune valeur de paramètre n'est écrite : la clé est saisie dans Setup.
    assert all(v is None for _, _, v in parametres)

    nomme = ET.parse(DEFAUT / "namedCredentials/Pont_Agents.namedCredential-meta.xml").getroot()
    assert valeur(nomme, "allowMergeFieldsInHeader") == "true"
    assert valeur(nomme, "generateAuthorizationHeader") == "false"
    parametres = {valeur(p, "parameterName"): p for p in nomme.findall("m:namedCredentialParameters", NS)}
    assert valeur(parametres["Url"], "parameterValue") == "https://agent-salesforce.onrender.com"
    assert valeur(parametres["ExternalCredential"], "externalCredential") == "Pont_Agents"
    entete = parametres["X-Cle-Pont"]
    assert valeur(entete, "parameterType") == "HttpHeader"
    assert valeur(entete, "parameterValue") == "{!$Credential.Pont_Agents.Cle}"

    # Nulle part dans force-app la clé n'a de valeur : le paramètre « Cle » n'est jamais décrit
    # (Michael le crée dans Setup), et le seul renvoi à la clé est la fusion $Credential.
    for chemin in (RACINE / "force-app").rglob("*.xml"):
        racine_xml = ET.parse(chemin).getroot()
        for p in racine_xml.iter():
            if p.tag.endswith("Parameters") and valeur(p, "parameterName") == "Cle":
                raise AssertionError(f"paramètre Cle décrit dans {chemin}")
        texte = chemin.read_text(encoding="utf-8")
        assert texte.count("Pont_Agents.Cle") == texte.count("{!$Credential.Pont_Agents.Cle}"), chemin


def test_permset_donne_acces_aux_demandes():
    racine = ET.parse(DEFAUT / "permissionsets/Pont_Agents.permissionset-meta.xml").getroot()
    classes = {valeur(c, "apexClass") for c in racine.findall("m:classAccesses", NS)}
    assert {"AgentPont", "AgentPontAppel"} <= classes
    objets = {valeur(o, "object"): o for o in racine.findall("m:objectPermissions", NS)}
    assert valeur(objets["Demande_Agent__c"], "allowCreate") == "true"
    assert valeur(objets["Demande_Agent__c"], "allowRead") == "true"
    assert valeur(objets["Demande_Agent__c"], "allowEdit") == "true"
    droits = {valeur(f, "field"): (valeur(f, "readable"), valeur(f, "editable"))
              for f in racine.findall("m:fieldPermissions", NS)}
    for nom_champ, _ in DEMANDE_CHAMPS:
        assert droits.get(f"Demande_Agent__c.{nom_champ}") == ("true", "true"), nom_champ
    principaux = [(valeur(p, "externalCredentialPrincipal"), valeur(p, "enabled"))
                  for p in racine.findall("m:externalCredentialPrincipalAccesses", NS)]
    assert principaux == [("Pont_Agents-Pont", "true")]
    assert "Demande_Agent__c" in {valeur(t, "tab") for t in racine.findall("m:tabSettings", NS)}


def test_classes_agent_pont():
    classes = DEFAUT / "classes"
    for nom in ("AgentPont", "AgentPontAppel", "AgentPont_Test"):
        assert (classes / f"{nom}.cls").exists(), nom
        assert valeur(ET.parse(classes / f"{nom}.cls-meta.xml").getroot(), "apiVersion") == "62.0"
    pont = (classes / "AgentPont.cls").read_text(encoding="utf-8")
    assert "public with sharing class AgentPont" in pont
    assert "@InvocableMethod(label='Demander à l\\'agent'" in pont
    assert "L'agent se réveille (jusqu'à une minute), puis travaille." in pont.replace("\\'", "'")
    assert "WITH USER_MODE" in pont
    appel = (classes / "AgentPontAppel.cls").read_text(encoding="utf-8")
    assert "implements Queueable, Database.AllowsCallouts" in appel
    assert "callout:Pont_Agents/taches" in appel
    assert "120000" in appel
    assert "Statut__c = 'En attente' FOR UPDATE" in appel.split("private void clore(")[1]
    assert ("L'agent n'a pas répondu (le service se réveille peut-être) : réessayez dans une minute."
            in appel.replace("\\'", "'"))
    tests = (classes / "AgentPont_Test.cls").read_text(encoding="utf-8")
    for nom in ("demander_cree_une_demande_en_attente", "appel_202_laisse_la_demande_au_pont",
                "appel_500_passe_en_erreur", "exception_passe_en_erreur",
                "compte_sans_id_agent_erreur_sans_appel", "action_inconnue_refusee",
                "dernieres_rend_cinq_au_plus", "delai_depasse_n_ecrase_pas_une_demande_terminee"):
        assert f"static void {nom}(" in tests, nom


def test_composant_agents_atelier():
    lwc = DEFAUT / "lwc/agentsAtelier"
    js = (lwc / "agentsAtelier.js").read_text(encoding="utf-8")
    html = (lwc / "agentsAtelier.html").read_text(encoding="utf-8")
    assert "@salesforce/apex/AgentPont.lancer" in js
    assert "@salesforce/apex/AgentPont.dernieres" in js
    assert "refreshApex" in js and "setInterval" in js
    assert "disconnectedCallback" in js and "clearInterval" in js.split("disconnectedCallback")[1]
    assert "ShowToastEvent" in js
    assert "this.deconnecte = true" in js and "this.deconnecte = false" in js
    assert "if (this.deconnecte)" in js.split("ajusterMinuteur() {")[1]
    assert 'aria-live="polite"' in html
    # « se réveille » seulement tant qu'une demande est « En attente » ; « En cours » : l'agent travaille
    assert "<template if:true={seReveille}>\n                    <p class=\"slds-text-color_weak\">L'agent se réveille" in html
    assert "<template if:true={travaille}>\n                    <p class=\"slds-text-color_weak\">L'agent travaille…</p>" in html
    assert "d.Statut__c === 'En attente'" in js.split("get seReveille()")[1].split("}")[0]
    assert "!this.seReveille" in js.split("get travaille()")[1].split("}")[0]
    for libelle in ("Vérifier les factures", "Préparer la relance", "Lire les réponses",
                    "L'agent se réveille (jusqu'à une minute), puis travaille."):
        assert libelle.replace("'", "&#39;") in html + js or libelle in html + js, libelle
    meta = ET.parse(lwc / "agentsAtelier.js-meta.xml").getroot()
    assert valeur(meta, "isExposed") == "true"
    assert valeur(meta, "apiVersion") == "62.0"
    assert "lightning__RecordPage" in textes(meta)
    assert [o.text for o in meta.iter("{%s}object" % NS["m"])] == ["Account"]


def test_page_du_compte_contient_agents_au_dessus_de_la_chronologie():
    racine = ET.parse(DEFAUT / "flexipages/Fiche_Client_Atelier.flexipage-meta.xml").getroot()
    composants = [c.text for c in racine.iter("{%s}componentName" % NS["m"])]
    assert "c:agentsAtelier" in composants
    assert composants.index("c:agentsAtelier") < composants.index("c:chronologieClient")


def test_durcissement_agent_pont():
    classes = DEFAUT / "classes"
    appel = (classes / "AgentPontAppel.cls").read_text(encoding="utf-8")
    assert "catch (Exception" in appel
    assert "System.attachFinalizer" in appel
    assert "Finalizer" in appel
    pont = (classes / "AgentPont.cls").read_text(encoding="utf-8")
    assert "Account.SObjectType" in pont
    assert "Ce client est introuvable." in pont
    tests = (classes / "AgentPont_Test.cls").read_text(encoding="utf-8")
    for nom in ("exception_inattendue_passe_en_erreur", "finalizer_clot_la_demande_restee_en_attente",
                "compte_qui_nest_pas_un_compte_refuse"):
        assert f"static void {nom}(" in tests, nom


ACTIONS_PONT = ["verifier_factures", "preparer_relance", "lire_reponses",
                "appliquer_decisions", "synchroniser"]


def test_agentforce_fonction_et_sujet():
    import json
    dossier = DEFAUT / "genAiFunctions/Demander_Agent"
    fonction = ET.parse(dossier / "Demander_Agent.genAiFunction-meta.xml").getroot()
    assert valeur(fonction, "invocationTarget") == "AgentPont"
    assert valeur(fonction, "invocationTargetType") == "apex"
    assert valeur(fonction, "masterLabel") == "Demander à l'agent"
    entree = json.loads((dossier / "input/schema.json").read_text(encoding="utf-8"))
    assert set(entree["properties"]) == {"compteId", "action"}
    assert entree["required"] == ["action"]
    for action in ACTIONS_PONT:
        assert action in entree["properties"]["action"]["description"], action
    sortie = json.loads((dossier / "output/schema.json").read_text(encoding="utf-8"))
    assert set(sortie["properties"]) == {"demandeId", "message"}

    sujet = ET.parse(DEFAUT / "genAiPlugins/Atelier_Lumiere_Agents.genAiPlugin-meta.xml").getroot()
    assert valeur(sujet, "masterLabel") == "Agents d'Atelier Lumière"
    assert valeur(sujet, "pluginType") == "Topic"
    assert [f.text for f in sujet.iter("{%s}functionName" % NS["m"])] == ["Demander_Agent"]
    consignes = [valeur(i, "description") for i in sujet.findall("m:genAiPluginInstructions", NS)]
    assert consignes == [
        "Pour un client nommé, retrouve son compte, puis demande le travail avec l'action Demander à l'agent.",
        "N'applique jamais une décision toi-même : dis à l'utilisateur d'utiliser le bouton Décider.",
        "Le résultat arrive sur la fiche du client dans une à deux minutes.",
    ]
    assert any("jamais une décision" in c for c in consignes)
