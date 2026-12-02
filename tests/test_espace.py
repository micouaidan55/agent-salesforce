import pytest

from agent_salesforce.config import DATE_DEMO, Config
from agent_salesforce.espace import MARQUEUR, PRET, EspaceRefuse, assurer, reinitialiser


@pytest.fixture
def config(tmp_path):
    inst = tmp_path / "instantane"
    (inst / "boite").mkdir(parents=True)
    (inst / "boite" / "a.eml").write_text("Subject: a\n")
    (inst / "factures.db").write_bytes(b"f")
    (inst / "relances.db").write_bytes(b"r")
    return Config(espace=tmp_path / "espace", date=DATE_DEMO, alias_org="test", instantane=inst)


def test_reinitialiser_recopie_l_instantane(config):
    c = reinitialiser(config)
    assert (c.boite / "a.eml").read_text() == "Subject: a\n"
    assert c.base_factures.read_bytes() == b"f"
    assert c.base_relances.read_bytes() == b"r"
    assert c.pieces_jointes.is_dir()
    assert c.boite_envoi.is_dir()
    assert (config.espace / MARQUEUR).exists()
    assert (config.espace / PRET).exists()


def test_reinitialiser_efface_les_modifications(config):
    c = reinitialiser(config)
    (c.boite / "intrus.eml").write_text("x")
    c = reinitialiser(config)
    assert not (c.boite / "intrus.eml").exists()


def test_refuse_d_effacer_un_dossier_etranger(config):
    config.espace.mkdir()
    precieux = config.espace / "precieux.txt"
    precieux.write_text("à garder")
    with pytest.raises(EspaceRefuse):
        reinitialiser(config)
    assert precieux.read_text() == "à garder"


def test_assurer_ne_refait_pas_un_espace_pret(config):
    c = reinitialiser(config)
    (c.boite / "reste.eml").write_text("x")
    assurer(config)
    assert (c.boite / "reste.eml").exists()
