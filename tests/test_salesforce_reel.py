"""Test d'intégration sur la vraie organisation de démo (alias atelier-lumiere).

Lancé seulement avec `uv run pytest -m salesforce`. Il nettoie l'organisation au début et à la fin.
"""

import pytest
from agent_emails.models import Category, EmailStatus
from fabriques import email_trie
from test_synchro import AUJOURDHUI, CLIENT, facture, matinee, relance, reponse

from agent_salesforce.crm import SalesforceCrm
from agent_salesforce.synchro import envoyer, fiches_de_la_matinee

pytestmark = pytest.mark.salesforce

OBJETS = ("Account", "Contact", "Case", "Lead", "Opportunity", "Facture__c", "Relance__c", "Task")


@pytest.fixture
def crm():
    crm = SalesforceCrm.depuis_cli("atelier-lumiere")
    crm.supprimer_fiches_du_pont()
    yield crm
    crm.supprimer_fiches_du_pont()


def compter(crm) -> dict[str, int]:
    return {o: crm.sf.query(f"SELECT COUNT() FROM {o} WHERE Id_Agent__c != null")["totalSize"] for o in OBJETS}


def test_matinee_minimale_de_bout_en_bout(crm):
    m = matinee(
        emails=[
            email_trie(Category.COMPLAINT, de="compta@hotel-canuts.fr", message_id="<rec@x>", objet="Colis abîmé"),
            email_trie(Category.COMPLAINT, EmailStatus.FRAUD, de="pirate@inconnu.fr", message_id="<fr@x>",
                       objet="Urgent virement"),
        ],
        fiches_manquantes=[], reponses=[reponse()],
    )
    fiches = fiches_de_la_matinee(m, AUJOURDHUI)
    rapport = envoyer(fiches, crm)
    assert rapport.erreurs == []
    premier = compter(crm)
    assert premier["Account"] == 1 and premier["Contact"] == 1 and premier["Case"] == 1
    assert premier["Facture__c"] == 1 and premier["Relance__c"] == 1
    assert premier["Task"] == 2  # l'alerte de fraude et la réponse du client
    assert premier["Lead"] == 0 and premier["Opportunity"] == 0
    bloquees = crm.sf.query("SELECT Subject FROM Task WHERE Id_Agent__c != null AND Subject LIKE 'Email bloqué%'")
    assert bloquees["totalSize"] == 1
    # la fraude ne crée ni demande ni prospect : la seule Case est la réclamation
    sujets = [c["Subject"] for c in crm.sf.query("SELECT Subject FROM Case WHERE Id_Agent__c != null")["records"]]
    assert sujets == ["Colis abîmé"]

    compte = crm.sf.query("SELECT Id FROM Account WHERE Id_Agent__c = 'client:hotel des canuts'")["records"]
    assert len(compte) == 1
    cases = crm.sf.query("SELECT AccountId FROM Case WHERE Id_Agent__c != null")["records"]
    assert cases[0]["AccountId"] == compte[0]["Id"]
    facture_sf = crm.sf.query("SELECT Compte__c, Statut_Paiement__c FROM Facture__c WHERE Id_Agent__c != null")["records"][0]
    assert facture_sf["Compte__c"] == compte[0]["Id"]

    rapport2 = envoyer(fiches, crm)
    assert rapport2.erreurs == []
    assert sum(rapport2.crees.values()) == 0
    assert compter(crm) == premier


# -- étape B : décisions prises dans Salesforce, en vrai ---------------------------------------

@pytest.fixture
def demo_reelle(tmp_path, monkeypatch, crm):
    """Espace de démo temporaire (textes de secours, sans Claude) synchronisé vers la vraie organisation."""
    import agent_salesforce.synchro as synchro
    from agent_salesforce.config import DATE_DEMO, Config

    config = Config(espace=tmp_path / "espace", date=DATE_DEMO, alias_org="atelier-lumiere",
                    instantane=Config.depuis_env().instantane)
    monkeypatch.setattr(synchro.sources, "trier_boite", lambda c, d, api: ([], 0.0))
    rapport = synchro.synchroniser(config, crm, None)
    assert rapport.erreurs == []
    return config, crm


def relance_reelle(crm, ref):
    return crm.sf.query(
        "SELECT Id, Statut__c, Decision__c, Raison_Controle__c, Raison_Annulation__c, Objet__c, Texte__c "
        f"FROM Relance__c WHERE Id_Agent__c = '{ref}'")["records"][0]


def decider(crm, ref, choix, **champs):
    crm.sf.Relance__c.update(relance_reelle(crm, ref)["Id"],
                             {"Decision__c": choix, "Statut__c": "Décision enregistrée", **champs})


def test_decision_approuver_en_vrai(demo_reelle):
    import agent_salesforce.synchro as synchro

    config, crm = demo_reelle
    assert relance_reelle(crm, "R-00013")["Statut__c"] == "À valider"
    decider(crm, "R-00013", "Approuver")
    rapport = synchro.appliquer_decisions(config, crm)
    assert rapport.erreurs == []
    r = relance_reelle(crm, "R-00013")
    assert r["Statut__c"] == "Validée" and r["Decision__c"] == "Approuver"
    assert len(list((config.espace / "boite_envoi").glob("*.eml"))) == 1
    avant = {x["Id_Agent__c"]: x["Statut__c"] for x in crm.sf.query(
        "SELECT Id_Agent__c, Statut__c FROM Relance__c WHERE Id_Agent__c != null")["records"]}
    rapport2 = synchro.appliquer_decisions(config, crm)
    assert rapport2.erreurs == [] and rapport2.resultats == []
    apres = {x["Id_Agent__c"]: x["Statut__c"] for x in crm.sf.query(
        "SELECT Id_Agent__c, Statut__c FROM Relance__c WHERE Id_Agent__c != null")["records"]}
    assert apres == avant
    assert len(list((config.espace / "boite_envoi").glob("*.eml"))) == 1


def test_decision_annuler_et_bloquee_en_vrai(demo_reelle):
    import agent_salesforce.synchro as synchro

    config, crm = demo_reelle
    decider(crm, "R-00014", "Annuler", Raison_Annulation__c="Client en litige, on arrête")
    faux = relance_reelle(crm, "R-00013")["Texte__c"].replace("2 450,00", "1 000,00").replace("2450,00", "1000,00")
    assert "1 000,00" in faux or "1000,00" in faux
    decider(crm, "R-00013", "Approuver", Texte__c=faux)
    rapport = synchro.appliquer_decisions(config, crm)
    assert rapport.erreurs == []
    annulee = relance_reelle(crm, "R-00014")
    assert annulee["Statut__c"] == "Annulée" and annulee["Raison_Annulation__c"] == "Client en litige, on arrête"
    bloquee = relance_reelle(crm, "R-00013")
    assert bloquee["Statut__c"] == "Bloquée par le contrôle"
    assert bloquee["Decision__c"] is None and bloquee["Raison_Controle__c"]
    assert not list((config.espace / "boite_envoi").glob("*.eml"))
    taches = crm.sf.query("SELECT Subject FROM Task WHERE Subject LIKE 'Relance bloquée par le contrôle : R-%'")
    assert [t["Subject"] for t in taches["records"]] == ["Relance bloquée par le contrôle : R-00013"]
