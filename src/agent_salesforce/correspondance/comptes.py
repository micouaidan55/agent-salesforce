"""Clients des agents vers fiches Account et Contact."""

from agent_relances.models import Client

from agent_salesforce.clients import adresse_propre, id_compte, id_contact
from agent_salesforce.crm import CHAMP_EXTERNE, Fiche
from agent_salesforce.textes import TEXTE_COURT, TEXTE_MOYEN, coupe


def fiches_compte(client: Client) -> list[Fiche]:
    """Un Account, puis un Contact si l'adresse du client est renseignée."""
    champs: dict[str, object] = {"Name": coupe(client.name, TEXTE_COURT), "Type": "Customer - Direct"}
    if client.notes.strip():
        champs["Description"] = coupe(client.notes, TEXTE_MOYEN)
    fiches = [Fiche("Account", id_compte(client), champs)]
    adresse = adresse_propre(client.email)
    if adresse:
        prenom, _, nom = client.contact.strip().rpartition(" ")
        contact: dict[str, object] = {
            "LastName": coupe(nom or client.name, 80),
            "Email": adresse,
            "Account": {CHAMP_EXTERNE: id_compte(client)},
        }
        if prenom.strip():
            contact["FirstName"] = coupe(prenom.strip(), 40)
        fiches.append(Fiche("Contact", id_contact(client), contact))
    return fiches
