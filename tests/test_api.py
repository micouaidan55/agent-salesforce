"""L'API HTTP du pont : contrôles dans l'ordre, réponse 202 immédiate, travail fait par le fil."""

import inspect

import pytest
from fastapi.testclient import TestClient
from faux_crm import FauxCrm

from agent_salesforce import api as module_api
from agent_salesforce.api import creer_app
from agent_salesforce.config import DATE_DEMO, Config
from agent_salesforce.taches import RapportTache

CLE = "cle-de-test"
DEMANDE = "a0B5g00000AbCdE"


@pytest.fixture
def faux():
    return FauxCrm()


@pytest.fixture
def config(tmp_path):
    return Config(espace=tmp_path / "espace", date=DATE_DEMO, alias_org="test",
                  instantane=Config.depuis_env().instantane)


@pytest.fixture
def app(config, faux, monkeypatch):
    for nom in ("SF_DOMAINE", "SF_CLIENT_ID", "SF_CLIENT_SECRET", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(nom, raising=False)
    monkeypatch.setenv("PONT_CLE", CLE)
    return creer_app(config, fabrique_crm=lambda c: faux, fabrique_api=lambda: None, demarrer_fil=False)


@pytest.fixture
def client(app):
    return TestClient(app)


def poster(client, corps, cle=CLE):
    entetes = {"X-Cle-Pont": cle} if cle is not None else {}
    return client.post("/taches", json=corps, headers=entetes)


def corps(**kw):
    return {"demande_id": DEMANDE, "action": "synchroniser", "compte": None} | kw


def test_sante_sans_cle(client, monkeypatch):
    monkeypatch.delenv("PONT_CLE")
    reponse = client.get("/sante")
    assert reponse.status_code == 200
    assert reponse.json() == {"ok": True, "variables": {
        "PONT_CLE": False, "SF_DOMAINE": False, "SF_CLIENT_ID": False, "SF_CLIENT_SECRET": False,
        "ANTHROPIC_API_KEY": False}}


def test_sante_dit_present_sans_jamais_donner_la_valeur(client, monkeypatch):
    valeurs = {"SF_DOMAINE": "https://domaine-secret.my.salesforce.com", "SF_CLIENT_ID": "id-client-secret",
               "SF_CLIENT_SECRET": "secret-client-secret", "ANTHROPIC_API_KEY": "sk-ant-secret"}
    for nom, valeur in valeurs.items():
        monkeypatch.setenv(nom, valeur)
    monkeypatch.setenv("SF_DOMAINE", "   ")  # vide une fois nettoyée : absente
    reponse = client.get("/sante")
    assert reponse.json() == {"ok": True, "variables": {
        "PONT_CLE": True, "SF_DOMAINE": False, "SF_CLIENT_ID": True, "SF_CLIENT_SECRET": True,
        "ANTHROPIC_API_KEY": True}}
    for valeur in (CLE, *valeurs.values()):
        assert valeur not in reponse.text


@pytest.mark.parametrize("manque", ["SF_DOMAINE", "SF_CLIENT_SECRET"])
def test_pont_mal_configure_503(client, app, monkeypatch, manque):
    monkeypatch.setenv("SF_DOMAINE", "https://x.my.salesforce.com")
    monkeypatch.setenv("SF_CLIENT_ID", "id-client")
    monkeypatch.setenv("SF_CLIENT_SECRET", "secret")
    assert poster(client, corps()).status_code == 202
    monkeypatch.setenv(manque, " ")
    reponse = poster(client, corps(demande_id="a0B5g00000AbCdF"))
    assert reponse.status_code == 503 and reponse.json() == {"detail": "Pont mal configuré."}
    # la clé reste vérifiée d'abord : sans elle, rien n'est dit de la configuration
    assert poster(client, corps(), cle="mauvaise").status_code == 401
    assert app.state.fil.file.qsize() == 1


def test_mode_cli_sans_sf_client_id_accepte(client, monkeypatch):
    # En local, sans SF_CLIENT_ID, c'est la Salesforce CLI qui sert : SF_DOMAINE n'est pas exigé.
    assert poster(client, corps()).status_code == 202


def test_cle_recue_avec_espaces_acceptee(client):
    assert poster(client, corps(), cle=f"  {CLE} ").status_code == 202
    # le serveur HTTP retire souvent déjà ces espaces : la fonction les retire de toute façon
    assert module_api._cle_correcte(f" {CLE}\t ", CLE)
    assert not module_api._cle_correcte(f"{CLE}x", CLE) and not module_api._cle_correcte(None, CLE)


def test_sans_pont_cle_503(client, app, monkeypatch):
    monkeypatch.delenv("PONT_CLE")
    reponse = poster(client, corps())
    assert reponse.status_code == 503 and reponse.json() == {"detail": "Pont non configuré."}
    monkeypatch.setenv("PONT_CLE", "   ")
    assert poster(client, corps(), cle="   ").status_code == 503
    assert app.state.fil.file.qsize() == 0


def test_mauvaise_cle_401(client, app):
    for cle in (None, "mauvaise", "", "clé-accentuée".encode("utf-8")):
        reponse = poster(client, corps(), cle=cle)
        assert reponse.status_code == 401, cle
        assert reponse.json() == {"detail": "Clé absente ou invalide."}
    # la clé est vérifiée avant le corps : un corps invalide sans clé donne 401, pas 422
    assert poster(client, {"n'importe": "quoi"}, cle=None).status_code == 401
    assert app.state.fil.file.qsize() == 0
    assert "hmac.compare_digest" in inspect.getsource(module_api)


@pytest.mark.parametrize("ident", ["", "abc", "a0B5g00000AbCd", "a0B5g00000AbCdE1", "a0B5g00000AbC'E",
                                   "a0B5g00000AbCdE12'", None, 12])
def test_demande_id_invalide_422(client, app, ident):
    assert poster(client, corps(demande_id=ident)).status_code == 422
    assert app.state.fil.file.qsize() == 0


def test_demande_id_18_caracteres_accepte(client):
    assert poster(client, corps(demande_id="a0B5g00000AbCdEAAA")).status_code == 202


def test_action_inconnue_422(client, app):
    assert poster(client, corps(action="supprimer_tout")).status_code == 422
    assert poster(client, corps(action=None)).status_code == 422
    assert app.state.fil.file.qsize() == 0


@pytest.mark.parametrize("action", ["verifier_factures", "preparer_relance", "lire_reponses"])
def test_compte_exige_422(client, app, action):
    assert poster(client, corps(action=action)).status_code == 422
    for mauvais in ("hotel des canuts", "client:", "client:Hôtel", "client:x'; DROP", "client:a  b",
                    "client: a", "client:a ", "client:a\tb", "client:a\nb", "client:" + "a" * 81, 42):
        assert poster(client, corps(action=action, compte=mauvais)).status_code == 422, mauvais
    assert app.state.fil.file.qsize() == 0
    assert poster(client, corps(action=action, compte="client:hotel des canuts")).status_code == 202
    # tout ce que client_key d'agent-relances peut produire est accepté
    for i, bon in enumerate(("client:l'atelier", "client:imprimerie dupont & fils", "client:bureau+ sarl",
                             "client:s.a.r.l. x", "client:œuvre", "client:" + "a" * 80)):
        assert poster(client, corps(demande_id=f"a0B5g00000Ab{i:03d}", action=action, compte=bon)).status_code == 202, bon


def test_corps_qui_n_est_pas_du_json_422(client):
    reponse = client.post("/taches", content=b"pas du json", headers={"X-Cle-Pont": CLE})
    assert reponse.status_code == 422


def test_acceptee_202_et_mise_en_file(client, app):
    reponse = poster(client, corps(action="appliquer_decisions", compte="client:galerie nova"))
    assert reponse.status_code == 202 and reponse.json() == {"acceptee": True}
    demande = app.state.fil.file.get_nowait()
    assert (demande.demande_id, demande.action, demande.compte) == (
        DEMANDE, "appliquer_decisions", "client:galerie nova")


def test_demande_en_double_non_refaite(client, app):
    assert poster(client, corps()).json() == {"acceptee": True}
    reponse = poster(client, corps())
    assert reponse.status_code == 202
    assert reponse.json() == {"acceptee": False, "detail": "Demande déjà reçue."}
    assert app.state.fil.file.qsize() == 1


def test_le_fil_traite_une_demande(client, app, faux, monkeypatch):
    vues = []

    def executer(action, compte, config, crm, api):
        vues.append((action, compte, crm))
        return RapportTache("Terminée", "Fini.", 0.01, 2.0)

    monkeypatch.setattr(module_api.taches, "executer", executer)
    poster(client, corps(action="lire_reponses", compte="client:hotel des canuts"))
    app.state.fil.traiter_suivante()
    assert vues == [("lire_reponses", "client:hotel des canuts", faux)]
    assert faux.mises_a_jour == [
        ("Demande_Agent__c", DEMANDE, {"Statut__c": "En cours", "Message__c": "L'agent travaille…"}),
        ("Demande_Agent__c", DEMANDE, {"Statut__c": "Terminée", "Message__c": "Fini.", "Cout_USD__c": 0.01,
                                       "Duree_S__c": 2.0}),
    ]


def test_app_importable_sans_variables():
    assert module_api.app is not None
