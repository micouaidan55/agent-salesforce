"""Identifiants des clients et rattachement d'un expéditeur à un client."""

from email.utils import parseaddr

from agent_relances.models import Client

WEBMAILS = {
    "gmail.com", "yahoo.fr", "yahoo.com", "hotmail.fr", "hotmail.com", "outlook.fr",
    "outlook.com", "live.fr", "orange.fr", "free.fr", "wanadoo.fr", "laposte.net",
    "icloud.com", "sfr.fr",
}


def adresse_propre(texte: str) -> str:
    """Adresse seule, en minuscules, ou chaîne vide si elle est vide ou mal formée."""
    adresse = parseaddr(texte or "")[1].strip().lower()
    local, arobase, domaine = adresse.partition("@")
    if not (local and arobase and "." in domaine) or domaine.startswith(".") or domaine.endswith("."):
        return ""
    return adresse


def id_compte(client: Client) -> str:
    return f"client:{client.key}"


def id_contact(client: Client) -> str:
    return f"contact:{adresse_propre(client.email)}"


def trouver_client(adresse: str, clients: list[Client]) -> Client | None:
    """Client dont l'adresse est identique, sinon dont le domaine (ou un sous-domaine) correspond.

    Jamais de rattachement par le domaine pour un webmail public.
    """
    propre = adresse_propre(adresse)
    if not propre:
        return None
    domaine = propre.partition("@")[2]
    for client in clients:
        if adresse_propre(client.email) == propre:
            return client
    if domaine in WEBMAILS or any(domaine.endswith("." + w) for w in WEBMAILS):
        return None
    meilleur, longueur = None, 0
    for client in clients:
        domaine_client = adresse_propre(client.email).partition("@")[2]
        if not domaine_client or domaine_client in WEBMAILS:
            continue
        if domaine == domaine_client or domaine.endswith("." + domaine_client):
            if len(domaine_client) > longueur:
                meilleur, longueur = client, len(domaine_client)
    return meilleur
