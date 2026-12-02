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
