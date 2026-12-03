from pathlib import Path

import yaml

RACINE = Path(__file__).resolve().parent.parent
SECRETS = {"ANTHROPIC_API_KEY", "PONT_CLE", "SF_DOMAINE", "SF_CLIENT_ID", "SF_CLIENT_SECRET"}


def _service():
    return yaml.safe_load((RACINE / "render.yaml").read_text())["services"][0]


def test_demarrage_un_seul_processus():
    s = _service()
    assert "uvicorn agent_salesforce.api:app" in s["startCommand"]
    assert "--workers" not in s["startCommand"]
    assert s["healthCheckPath"] == "/sante"


def test_secrets_non_synchronises():
    env = {e["key"]: e for e in _service()["envVars"]}
    for cle in SECRETS:
        assert env[cle].get("sync") is False
        assert "value" not in env[cle]


def test_env_example_sans_valeur_secrete():
    lignes = (RACINE / ".env.example").read_text().splitlines()
    valeurs = dict(l.split("=", 1) for l in lignes if "=" in l and not l.startswith("#"))
    for cle in SECRETS - {"ANTHROPIC_API_KEY"}:
        assert valeurs[cle] == ""
