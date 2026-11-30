from agent_relances.models import Client

from agent_salesforce.clients import id_compte, id_contact
from agent_salesforce.correspondance.comptes import fiches_compte
from agent_salesforce.textes import TEXTE_MOYEN


def test_fiches_compte_et_contact():
    c = Client(name="Hôtel des Canuts", email="Compta@hotel-canuts.fr",
               contact="Marie Anne Dupont", notes="Paie à 45 jours")
    compte, contact = fiches_compte(c)
    assert (compte.objet, compte.id_externe) == ("Account", id_compte(c))
    assert compte.champs == {"Name": "Hôtel des Canuts", "Type": "Customer - Direct",
                             "Description": "Paie à 45 jours"}
    assert (contact.objet, contact.id_externe) == ("Contact", id_contact(c))
    assert contact.champs == {"LastName": "Dupont", "FirstName": "Marie Anne",
                              "Email": "compta@hotel-canuts.fr",
                              "Account": {"Id_Agent__c": id_compte(c)}}
    assert all("Id_Agent__c" not in f.champs for f in (compte, contact))


def test_client_sans_email_pas_de_contact():
    fiches = fiches_compte(Client(name="Sans mail"))
    assert [f.objet for f in fiches] == ["Account"]
    assert "Description" not in fiches[0].champs


def test_contact_un_seul_mot_ou_sans_nom():
    un = fiches_compte(Client(name="A", email="a@b.fr", contact="Dupont"))[1]
    assert un.champs["LastName"] == "Dupont" and "FirstName" not in un.champs
    vide = fiches_compte(Client(name="Atelier Z", email="a@b.fr"))[1]
    assert vide.champs["LastName"] == "Atelier Z" and "FirstName" not in vide.champs


def test_notes_coupees():
    c = Client(name="A", notes="x" * 5000)
    assert len(fiches_compte(c)[0].champs["Description"]) == TEXTE_MOYEN


def test_particulier_donne_un_compte():
    c = Client(name="Sophie Leroy", email="Sophie <s@gmail.com>", professional=False)
    compte, contact = fiches_compte(c)
    assert compte.objet == "Account" and contact.champs["Email"] == "s@gmail.com"


def test_adresse_du_contact_limitee_a_80():
    longue = "a" * 90 + "@hotel.fr"
    compte, contact = fiches_compte(Client(name="A", email=longue, contact="Jo"))
    assert "Email" not in contact.champs and contact.champs["LastName"] == "Jo"
