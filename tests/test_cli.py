import pytest

import agent_salesforce.cli as cli
from agent_salesforce.crm import ErreurCrm
from agent_salesforce.espace import EspaceRefuse
from agent_salesforce.synchro import Rapport


class CrmEspion:
    def __init__(self):
        self.supprime = False

    def supprimer_fiches_du_pont(self):
        self.supprime = True
        return {"Task": 3, "Account": 2}


@pytest.fixture(autouse=True)
def env_propre(monkeypatch):
    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


def interdire_crm(monkeypatch):
    def _non(alias):
        raise AssertionError("Salesforce ne doit pas être contacté")
    monkeypatch.setattr(cli.SalesforceCrm, "depuis_cli", _non)


def test_nettoyer_sans_oui_ne_supprime_rien(capsys, monkeypatch):
    interdire_crm(monkeypatch)
    assert cli.main(["nettoyer-salesforce"]) == 0
    sortie = capsys.readouterr().out
    assert "--oui" in sortie and "Id_Agent__c" in sortie and "Account" in sortie
    assert "cascade" in sortie and "même créés à la main" in sortie
    assert "décisions prises dans Salesforce" in sortie and "ne seront pas rejouées" in sortie


def test_nettoyer_echecs_donnent_2(capsys, monkeypatch):
    class CrmEnEchec:
        def supprimer_fiches_du_pont(self):
            raise ErreurCrm("Suppression incomplète : Account : 1 échec(s).")
    monkeypatch.setattr(cli.SalesforceCrm, "depuis_cli", lambda alias: CrmEnEchec())
    assert cli.main(["nettoyer-salesforce", "--oui"]) == 2
    assert "Account : 1 échec" in capsys.readouterr().err


def test_nettoyer_avec_oui_affiche_les_comptes(capsys, monkeypatch):
    crm = CrmEspion()
    monkeypatch.setattr(cli.SalesforceCrm, "depuis_cli", lambda alias: crm)
    assert cli.main(["nettoyer-salesforce", "--oui"]) == 0
    assert crm.supprime
    sortie = capsys.readouterr().out
    assert "Task : 3" in sortie and "Account : 2" in sortie


def test_erreur_crm_message_clair(capsys, monkeypatch):
    def _echec(alias):
        raise ErreurCrm("Non connectée. Connectez-la avec : sf org login web --alias x")
    monkeypatch.setattr(cli.SalesforceCrm, "depuis_cli", _echec)
    assert cli.main(["synchroniser"]) == 2
    err = capsys.readouterr().err
    assert "sf org login web" in err and "Traceback" not in err


def test_espace_refuse_et_valeur_invalide_donnent_2(capsys, monkeypatch):
    def _refus(config):
        raise EspaceRefuse("pas un espace de démo")
    monkeypatch.setattr(cli.espace, "reinitialiser", _refus)
    assert cli.main(["reinitialiser"]) == 2
    assert "pas un espace de démo" in capsys.readouterr().err
    monkeypatch.setenv("SF_DATE", "pas-une-date")
    assert cli.main(["reinitialiser"]) == 2
    err = capsys.readouterr().err
    assert "Erreur" in err and "Traceback" not in err


def test_synchroniser_code_1_si_erreurs(capsys, monkeypatch):
    monkeypatch.setattr(cli.SalesforceCrm, "depuis_cli", lambda alias: CrmEspion())
    monkeypatch.setattr(cli, "synchroniser", lambda config, crm, api: Rapport(erreurs=[("X-1", "refusée")]))
    assert cli.main(["synchroniser"]) == 1
    assert "X-1 : refusée" in capsys.readouterr().out


def test_synchroniser_ok_api_absente(monkeypatch):
    appels = []
    monkeypatch.setattr(cli.SalesforceCrm, "depuis_cli", lambda alias: CrmEspion())
    monkeypatch.setattr(cli, "synchroniser", lambda config, crm, api: appels.append(api) or Rapport())
    assert cli.main(["synchroniser"]) == 0
    assert appels == [None]


def test_synchroniser_n_a_plus_d_option_reinitialiser():
    # La remise à zéro est implicite : synchroniser rejoue toujours la matinée depuis l'instantané.
    with pytest.raises(SystemExit):
        cli.main(["synchroniser", "--reinitialiser"])


def test_anthropic_est_une_dependance_declaree():
    # cli.py importe anthropic directement : il ne doit pas venir seulement des agents.
    import tomllib
    from pathlib import Path
    projet = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())
    assert any(d.split(">")[0].split("=")[0].strip() == "anthropic" for d in projet["project"]["dependencies"])


def test_cli_appliquer_decisions_sans_espace(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("SF_ESPACE", str(tmp_path / "vide"))
    monkeypatch.setattr(cli.SalesforceCrm, "depuis_cli", lambda alias: CrmEspion())
    assert cli.main(["appliquer-decisions"]) == 2
    assert "Lancez d'abord synchroniser." in capsys.readouterr().err


def test_cli_appliquer_decisions_code_1_si_erreurs(capsys, monkeypatch):
    from agent_salesforce.synchro import RapportDecisions
    monkeypatch.setattr(cli.SalesforceCrm, "depuis_cli", lambda alias: CrmEspion())
    monkeypatch.setattr(cli, "appliquer_decisions",
                        lambda config, crm, api: RapportDecisions(erreurs=[("R-00013", "refusée")]))
    assert cli.main(["appliquer-decisions"]) == 1
    assert "R-00013 : refusée" in capsys.readouterr().out
