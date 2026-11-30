from datetime import date

import pytest
from agent_emails.models import EmailStatus
from agent_emails.pipeline.runner import Pipeline
from agent_factures.extraction.models import Direction

from agent_salesforce.config import DATE_DEMO, Config
from agent_salesforce.espace import reinitialiser
from agent_salesforce.sources import lire_clients, lire_factures_emises, preparer_relances, trier_boite

DEPOT = Config.depuis_env().instantane


@pytest.fixture
def espace(tmp_path):
    config = Config(espace=tmp_path / "espace", date=DATE_DEMO, alias_org="test", instantane=DEPOT)
    return reinitialiser(config)


def test_clients_de_la_demo(espace):
    clients = lire_clients(espace)
    assert len(clients) == 10
    assert "Hôtel des Canuts" in [c.name for c in clients]


def test_factures_emises_seulement(espace):
    factures = lire_factures_emises(espace)
    assert factures
    assert all(f.invoice.direction == Direction.ISSUED for f in factures)
    assert any(f.paid_at is not None for f in factures)


def test_relances_sans_cle_api(espace):
    relances, manquants, cout = preparer_relances(espace, DATE_DEMO, None)
    assert any(r.status.value == "a_valider" for r in relances)
    assert any(r.source.value == "secours" for r in relances)
    assert cout == 0
    assert isinstance(manquants, list)


def test_tri_sans_cle_refuse(espace):
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        trier_boite(espace, date(2026, 10, 15), None)


def test_tri_un_email_en_erreur_n_arrete_pas_les_autres(espace, monkeypatch):
    from agent_emails.models import EmailResult
    appels = []

    def faux(self, email, known=None, check_fraud=True):
        appels.append(email.message_id)
        if len(appels) == 1:
            raise RuntimeError("panne simulée")
        return EmailResult(email=email, status=EmailStatus.TO_IGNORE)

    monkeypatch.setattr(Pipeline, "process", faux)
    resultats, cout = trier_boite(espace, date(2026, 10, 15), object())
    assert len(resultats) == len(list(espace.boite.glob("*.eml"))) > 1
    erreurs = [r for r in resultats if r.status == EmailStatus.ERROR]
    assert len(erreurs) == 1 and "panne simulée" in erreurs[0].error
    assert cout == 0


def test_reponses_sans_cle_api(espace):
    from agent_salesforce.sources import lire_reponses
    reponses, cout = lire_reponses(espace, DATE_DEMO, None)
    assert len(reponses) >= 6
    assert cout == 0
