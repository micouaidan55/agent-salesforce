import pytest

from agent_salesforce import lecture


class FauxSf:
    def __init__(self, reponses=None):
        self.requetes = []
        self.reponses = reponses or []

    def query_all(self, soql):
        self.requetes.append(soql)
        return {"records": self.reponses.pop(0) if self.reponses else []}


def test_chercher_echappe_l_apostrophe():
    sf = FauxSf()
    lecture.chercher_comptes(sf, "L'Hôtel 100%_x")
    assert "Name LIKE '%L\\'Hôtel 100\\%\\_x%'" in sf.requetes[0]
    assert "Id_Agent__c != null" in sf.requetes[0]


@pytest.mark.parametrize("texte", ["a", " ", "x" * 81])
def test_chercher_texte_trop_court(texte):
    with pytest.raises(ValueError):
        lecture.chercher_comptes(FauxSf(), texte)


def test_chercher_compte_le_nombre_d_impayes():
    sf = FauxSf([[{"Name": "Hôtel des Canuts", "Id_Agent__c": "C1"}], [{"Compte__r": {"Id_Agent__c": "C1"}}] * 2])
    assert lecture.chercher_comptes(sf, "Canuts") == [{"Name": "Hôtel des Canuts", "Id_Agent__c": "C1", "impayes": 2}]


def test_impayes_exclut_payees():
    sf = FauxSf()
    lecture.impayes(sf, "C1")
    assert "Statut_Paiement__c != 'Payée'" in sf.requetes[0]


def test_identifiant_invalide_refuse():
    with pytest.raises(ValueError):
        lecture.impayes(FauxSf(), "C1\n")
    with pytest.raises(ValueError):
        lecture.impayes(FauxSf(), "")


def test_identifiant_reel_et_injection_echappee():
    sf = FauxSf()
    lecture.impayes(sf, "client:hotel des canuts")
    assert "= 'client:hotel des canuts'" in sf.requetes[0]
    lecture.impayes(sf, "C1' OR Name != '")
    assert "= 'C1\\' OR Name != \\''" in sf.requetes[1]


def test_requetes_en_user_mode():
    sf = FauxSf([[{"Name": "A", "Id_Agent__c": "C1"}], []])
    lecture.chercher_comptes(sf, "Ca")
    lecture.impayes(sf, "C1")
    r = lecture.demandes(sf, "C1")
    assert set(r) == {"cases", "relances", "reponses"}
    assert len(sf.requetes) == 6
    for q in sf.requetes:
        assert "WITH USER_MODE" in q
        assert q.index("WITH USER_MODE") < (q.index("ORDER BY") if "ORDER BY" in q else len(q))
        assert q.index("WITH USER_MODE") > q.index("WHERE")
