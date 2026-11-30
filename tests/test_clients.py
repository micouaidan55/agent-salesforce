from agent_relances.models import Client

from agent_salesforce.clients import id_compte, id_contact, trouver_client

CANUTS = Client(name="Hôtel des Canuts", email="compta@hotel-canuts.fr", contact="Marie Dupont")
SOPHIE = Client(name="Sophie Leroy", email="sophie.leroy@gmail.com", professional=False)
CLIENTS = [CANUTS, SOPHIE]


def test_adresse_exacte():
    assert trouver_client("Compta@Hotel-Canuts.fr", CLIENTS) is CANUTS


def test_adresse_avec_nom_et_espaces():
    assert trouver_client("  Marie <compta@hotel-canuts.fr> ", CLIENTS) is CANUTS


def test_meme_domaine():
    assert trouver_client("direction@hotel-canuts.fr", CLIENTS) is CANUTS


def test_sous_domaine_du_client():
    assert trouver_client("x@compta.hotel-canuts.fr", CLIENTS) is CANUTS


def test_domaine_qui_ressemble_ne_suffit_pas():
    assert trouver_client("x@hotel-canuts.fr.evil.com", CLIENTS) is None
    assert trouver_client("x@faux-hotel-canuts.fr", CLIENTS) is None


def test_webmail_jamais_par_domaine():
    assert trouver_client("autre@gmail.com", CLIENTS) is None
    assert trouver_client("sophie.leroy@gmail.com", CLIENTS) is SOPHIE
    assert trouver_client("x@mail.gmail.com", CLIENTS) is None


def test_adresse_vide_ou_mal_formee():
    assert trouver_client("", CLIENTS) is None
    assert trouver_client("pas-une-adresse", CLIENTS) is None
    assert trouver_client("x@", CLIENTS) is None


def test_client_sans_email_ignore():
    assert trouver_client("x@hotel-canuts.fr", [Client(name="Sans mail")]) is None


def test_identifiants():
    assert id_compte(CANUTS) == f"client:{CANUTS.key}"
    assert id_contact(CANUTS) == "contact:compta@hotel-canuts.fr"
    assert id_contact(Client(name="X", email="Compta <A@B.fr> ")) == "contact:a@b.fr"


def test_domaine_le_plus_precis_gagne():
    large = Client(name="Large", email="a@b.fr")
    precis = Client(name="Precis", email="a@a.b.fr")
    for ordre in ([large, precis], [precis, large]):
        assert trouver_client("x@a.b.fr", ordre) is precis
