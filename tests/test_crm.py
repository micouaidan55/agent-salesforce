import json
import subprocess
from unittest.mock import MagicMock

import pytest
from simple_salesforce.exceptions import (
    SalesforceExpiredSession,
    SalesforceMalformedRequest,
    SalesforceRefusedRequest,
    SalesforceResourceNotFound,
)

from agent_salesforce import crm as module_crm
from agent_salesforce.crm import ErreurCrm, Fiche, SalesforceCrm


def un_crm():
    sf = MagicMock()
    return SalesforceCrm(sf), sf


def reponse_composite(**kw):
    return [{"id": "500x", "success": True, "created": True, "errors": []} | kw]


def test_upsert_par_identifiant_externe_via_l_api_composite():
    # L'identifiant voyage dans le corps, jamais dans l'URL (« .fr » y passerait pour une extension).
    crm, sf = un_crm()
    sf.restful.return_value = reponse_composite()
    resultat = crm.envoyer(Fiche("Contact", "contact:compta@hotel-canuts.fr", {"LastName": "D"}))
    appel = sf.restful.call_args
    assert appel.args == ("composite/sobjects/Contact/Id_Agent__c",)
    assert appel.kwargs["method"] == "PATCH"
    assert appel.kwargs["json"] == {"allOrNone": False, "records": [{
        "attributes": {"type": "Contact"}, "Id_Agent__c": "contact:compta@hotel-canuts.fr", "LastName": "D",
    }]}
    assert resultat.ok and resultat.cree is True and resultat.id_externe == "contact:compta@hotel-canuts.fr"
    sf.restful.return_value = reponse_composite(created=False)
    assert crm.envoyer(Fiche("Contact", "contact:compta@hotel-canuts.fr", {"LastName": "D"})).cree is False
    assert crm.appels == 2
    sf.Contact.upsert.assert_not_called()


def test_upsert_refuse_par_salesforce():
    crm, sf = un_crm()
    sf.restful.return_value = reponse_composite(success=False, created=False, id=None, errors=[
        {"statusCode": "REQUIRED_FIELD_MISSING", "message": "Champs requis manquants : [LastName]", "fields": ["LastName"]},
    ])
    resultat = crm.envoyer(Fiche("Contact", "contact:x@y.fr", {}))
    assert not resultat.ok and not resultat.cree
    assert resultat.erreur == "REQUIRED_FIELD_MISSING : Champs requis manquants : [LastName]"


def test_tache_cree_si_absente_et_resout_what_id():
    crm, sf = un_crm()
    sf.query.side_effect = [
        {"records": [{"Id": "a01"}]},  # WhatId
        {"records": []},  # Task absente
    ]
    sf.Task.create.return_value = {"id": "00T1", "success": True}
    fiche = Fiche("Task", "tache:1", {"Subject": "Relancer", "WhatId": {"objet": "Relance__c", "Id_Agent__c": "relance:1"}})
    resultat = crm.envoyer(fiche)
    assert "FROM Relance__c WHERE Id_Agent__c = 'relance:1'" in sf.query.call_args_list[0].args[0]
    assert "FROM Task WHERE Id_Agent__c = 'tache:1'" in sf.query.call_args_list[1].args[0]
    sf.Task.create.assert_called_once_with({"Subject": "Relancer", "WhatId": "a01", "Id_Agent__c": "tache:1"},
                                           headers=module_crm.ENTETE_DOUBLONS)
    assert resultat.ok and resultat.cree is True
    assert crm.appels == 3


def test_tache_mise_a_jour_si_presente_et_echappement():
    crm, sf = un_crm()
    sf.query.return_value = {"records": [{"Id": "00T9"}]}
    resultat = crm.envoyer(Fiche("Task", "t'\\1", {"Subject": "S"}))
    assert "Id_Agent__c = 't\\'\\\\1'" in sf.query.call_args.args[0]
    sf.Task.update.assert_called_once_with("00T9", {"Subject": "S"}, headers=module_crm.ENTETE_DOUBLONS)
    assert resultat.ok and resultat.cree is False


def test_tache_reference_introuvable():
    crm, sf = un_crm()
    sf.query.return_value = {"records": []}
    fiche = Fiche("Task", "t:1", {"WhatId": {"objet": "Relance__c", "Id_Agent__c": "relance:9"}})
    resultat = crm.envoyer(fiche)
    assert not resultat.ok and resultat.erreur == "référence introuvable : Relance__c relance:9"
    sf.Task.create.assert_not_called()


def test_erreur_salesforce_devient_resultat():
    crm, sf = un_crm()
    sf.restful.side_effect = SalesforceMalformedRequest("url", 400, "Lead", "champ invalide")
    resultat = crm.envoyer(Fiche("Lead", "lead:1", {}))
    assert not resultat.ok and "champ invalide" in resultat.erreur


def test_session_expiree_leve_erreur_crm():
    crm, sf = un_crm()
    sf.restful.side_effect = SalesforceExpiredSession("url", 401, "Lead", "expirée")
    with pytest.raises(ErreurCrm, match="sf org login web --alias atelier-lumiere"):
        crm.envoyer(Fiche("Lead", "lead:1", {}))


def test_supprimer_fiches_du_pont():
    crm, sf = un_crm()
    sf.query_all.side_effect = lambda q: {"records": [{"Id": "x1"}, {"Id": "x2"}] if "FROM Task " in q else []}
    sf.Task.delete.return_value = 204
    assert crm.supprimer_fiches_du_pont() == {
        "Task": 2, "Reponse_Client__c": 0, "Relance__c": 0, "Facture__c": 0, "Opportunity": 0,
        "Case": 0, "Lead": 0, "Contact": 0, "Account": 0,
    }
    assert sf.Task.delete.call_count == 2
    assert all("WHERE Id_Agent__c != null" in c.args[0] for c in sf.query_all.call_args_list)
    assert list(sf.query_all.call_args_list[0].args[0].split()) [3] == "Task"


def test_depuis_cli_sans_sf_donne_la_commande(monkeypatch):
    def absent(*a, **k):
        raise FileNotFoundError("sf")
    monkeypatch.setattr(module_crm.subprocess, "run", absent)
    with pytest.raises(ErreurCrm, match="sf org login web"):
        SalesforceCrm.depuis_cli("atelier-lumiere")


def test_depuis_cli_organisation_non_connectee(monkeypatch):
    monkeypatch.setattr(
        module_crm.subprocess, "run",
        lambda *a, **k: subprocess.CompletedProcess(a, 1, stdout="{}", stderr="pas connectée"),
    )
    with pytest.raises(ErreurCrm, match="sf org login web --alias atelier-lumiere"):
        SalesforceCrm.depuis_cli("atelier-lumiere")


def _faux_sf(monkeypatch, jeton_affiche="REDACTED" * 9, jeton="tok"):
    appels = []

    def run(commande, **k):
        appels.append(commande)
        if "show-access-token" in commande:
            sortie = {"result": {"accessToken": jeton}}
        else:
            sortie = {"result": {"accessToken": jeton_affiche, "instanceUrl": "https://x.my.salesforce.com"}}
        return subprocess.CompletedProcess(commande, 0, stdout=json.dumps(sortie), stderr="")

    monkeypatch.setattr(module_crm.subprocess, "run", run)
    return appels


def test_depuis_cli_construit_le_client(monkeypatch):
    appels = _faux_sf(monkeypatch)
    faux = MagicMock()
    monkeypatch.setattr(module_crm, "Salesforce", faux)
    crm = SalesforceCrm.depuis_cli("atelier-lumiere")
    faux.assert_called_once_with(instance_url="https://x.my.salesforce.com", session_id="tok")
    assert crm.appels == 0
    assert ["sf", "org", "auth", "show-access-token", "--target-org", "atelier-lumiere", "--json"] in appels


def test_depuis_cli_refuse_un_jeton_masque(monkeypatch):
    _faux_sf(monkeypatch, jeton="REDACTED" * 9)
    faux = MagicMock()
    monkeypatch.setattr(module_crm, "Salesforce", faux)
    with pytest.raises(ErreurCrm, match="sf org login web"):
        SalesforceCrm.depuis_cli("atelier-lumiere")
    faux.assert_not_called()


def test_supprimer_ignore_les_fiches_deja_supprimees():
    crm, sf = un_crm()
    sf.query_all.side_effect = lambda q: {"records": [{"Id": "c1"}, {"Id": "c2"}, {"Id": "c3"}] if "FROM Case " in q else []}
    sf.Case.delete.side_effect = [
        204,
        SalesforceResourceNotFound("url", 404, "Case", [{"errorCode": "NOT_FOUND"}]),
        SalesforceMalformedRequest("url", 400, "Case", [{"errorCode": "ENTITY_IS_DELETED"}]),
    ]
    assert crm.supprimer_fiches_du_pont()["Case"] == 1


def test_supprimer_signale_les_autres_echecs():
    crm, sf = un_crm()
    sf.query_all.side_effect = lambda q: {"records": [{"Id": "a1"}, {"Id": "a2"}] if "FROM Account " in q else []}
    sf.Account.delete.side_effect = [
        SalesforceRefusedRequest("url", 403, "Account", [{"errorCode": "INSUFFICIENT_ACCESS"}]),
        204,
    ]
    with pytest.raises(ErreurCrm, match="Account : 1 échec"):
        crm.supprimer_fiches_du_pont()
    assert sf.Account.delete.call_count == 2


def test_tache_rattachee_a_un_compte():
    crm, sf = un_crm()
    sf.query.side_effect = [{"records": [{"Id": "001A"}]}, {"records": []}]
    fiche = Fiche("Task", "fiche-manquante:x", {"Subject": "S", "WhatId": {"objet": "Account", "Id_Agent__c": "client:x"}})
    assert crm.envoyer(fiche).ok
    assert "FROM Account WHERE Id_Agent__c = 'client:x'" in sf.query.call_args_list[0].args[0]
    sf.Task.create.assert_called_once_with({"Subject": "S", "WhatId": "001A", "Id_Agent__c": "fiche-manquante:x"},
                                           headers=module_crm.ENTETE_DOUBLONS)


def test_ecritures_passent_les_regles_de_doublon():
    assert module_crm.ENTETE_DOUBLONS == {"Sforce-Duplicate-Rule-Header": "allowSave=true"}
    crm, sf = un_crm()
    sf.restful.return_value = reponse_composite()
    crm.envoyer(Fiche("Lead", "email:l@x.fr", {"LastName": "L", "Company": "C"}))
    assert sf.restful.call_args.kwargs["headers"] == {"Sforce-Duplicate-Rule-Header": "allowSave=true"}


def test_relances_du_pont_lues_dans_salesforce():
    crm, sf = un_crm()
    sf.query_all.return_value = {"records": [
        {"attributes": {}, "Id_Agent__c": "R-00013", "Statut__c": "Décision enregistrée", "Decision__c": "Reporter",
         "Report_Jours__c": 14.0, "Raison_Annulation__c": None, "Objet__c": None, "Texte__c": None},
        {"attributes": {}, "Id_Agent__c": "R-00014", "Statut__c": "À valider", "Decision__c": None,
         "Report_Jours__c": None, "Raison_Annulation__c": None, "Objet__c": "O", "Texte__c": "T"},
    ]}
    etats = crm.relances_du_pont()
    assert sf.query_all.call_args.args[0] == (
        "SELECT Id_Agent__c, Statut__c, Decision__c, Report_Jours__c, Raison_Annulation__c, Objet__c, Texte__c, "
        "Raison_Controle__c "
        "FROM Relance__c WHERE Id_Agent__c != null"
    )
    assert etats[0] == module_crm.EtatRelance("R-00013", "Décision enregistrée", "Reporter", 14, None, None, None)
    assert isinstance(etats[0].report_jours, int)
    assert etats[1].report_jours is None and etats[1].objet == "O"
    assert crm.appels == 1


def test_reponses_du_pont_lues_dans_salesforce():
    crm, sf = un_crm()
    sf.query_all.return_value = {"records": [
        {"attributes": {}, "Id_Agent__c": "reponse:<a@x>", "Statut__c": "Décision enregistrée",
         "Decision__c": "Confirmer", "Mensualites__c": 6.0, "Motif_Derogation__c": "Trésorerie",
         "Raison_Controle__c": None},
        {"attributes": {}, "Id_Agent__c": "reponse:<b@x>", "Statut__c": None, "Decision__c": None,
         "Mensualites__c": None, "Motif_Derogation__c": None, "Raison_Controle__c": "x"},
    ]}
    etats = crm.reponses_du_pont()
    assert sf.query_all.call_args.args[0] == (
        "SELECT Id_Agent__c, Statut__c, Decision__c, Mensualites__c, Motif_Derogation__c, Raison_Controle__c "
        "FROM Reponse_Client__c WHERE Id_Agent__c != null"
    )
    assert etats[0] == module_crm.EtatReponse("reponse:<a@x>", "Décision enregistrée", "Confirmer", 6, "Trésorerie", None)
    assert isinstance(etats[0].mensualites, int)
    assert etats[1] == module_crm.EtatReponse("reponse:<b@x>", "", None, None, None, "x")
    assert crm.appels == 1


# -- étape C : connexion sur Render, mise à jour d'une demande ------------------------------------

SECRET = "secret-tres-prive"


def _reponse_http(code, corps):
    reponse = MagicMock()
    reponse.status_code = code
    reponse.json.return_value = corps
    reponse.text = json.dumps(corps)
    return reponse


def test_identifiants_client_credentials(monkeypatch):
    post = MagicMock(return_value=_reponse_http(200, {
        "access_token": "jeton-session", "instance_url": "https://x.my.salesforce.com"}))
    monkeypatch.setattr(module_crm.requests, "post", post)
    faux = MagicMock()
    monkeypatch.setattr(module_crm, "Salesforce", faux)
    crm = SalesforceCrm.depuis_identifiants("https://x.my.salesforce.com/", "id-client", SECRET)
    post.assert_called_once_with(
        "https://x.my.salesforce.com/services/oauth2/token",
        data={"grant_type": "client_credentials", "client_id": "id-client", "client_secret": SECRET},
        timeout=30,
    )
    faux.assert_called_once_with(instance_url="https://x.my.salesforce.com", session_id="jeton-session")
    assert crm.appels == 0


def test_session_expiree_sur_render_sans_commande_sf(monkeypatch):
    # Construit par client credentials (Render) : pas de « sf org login web » dans Message__c.
    monkeypatch.setattr(module_crm.requests, "post", MagicMock(return_value=_reponse_http(200, {
        "access_token": "jeton-session", "instance_url": "https://x.my.salesforce.com"})))
    sf = MagicMock()
    monkeypatch.setattr(module_crm, "Salesforce", MagicMock(return_value=sf))
    crm = SalesforceCrm.depuis_identifiants("https://x.my.salesforce.com", "id-client", SECRET)
    sf.Demande_Agent__c.update.side_effect = SalesforceExpiredSession("url", 401, "Demande_Agent__c", "expirée")
    with pytest.raises(ErreurCrm) as e:
        crm.mettre_a_jour("Demande_Agent__c", "a0B000000000001", {})
    assert str(e.value) == "La session Salesforce a expiré : la prochaine demande se reconnectera."
    sf.restful.side_effect = SalesforceExpiredSession("url", 401, "Lead", "expirée")
    with pytest.raises(ErreurCrm, match="la prochaine demande se reconnectera") as e:
        crm.envoyer(Fiche("Lead", "lead:1", {}))
    assert "sf org login" not in str(e.value)


@pytest.mark.parametrize("code, corps", [
    (400, {"error": "invalid_client", "error_description": "detail-secret-du-serveur " + SECRET}),
    (200, {"error_description": "detail-secret-du-serveur"}),
])
def test_identifiants_refuses_sans_detail(monkeypatch, code, corps):
    monkeypatch.setattr(module_crm.requests, "post", MagicMock(return_value=_reponse_http(code, corps)))
    with pytest.raises(ErreurCrm) as e:
        SalesforceCrm.depuis_identifiants("https://x.my.salesforce.com", "id-client", SECRET)
    assert str(e.value) == "Connexion à Salesforce refusée : vérifiez SF_CLIENT_ID et SF_CLIENT_SECRET."
    assert e.value.__cause__ is None and e.value.__suppress_context__
    assert "detail-secret" not in str(e.value) and SECRET not in str(e.value)


def test_identifiants_salesforce_injoignable(monkeypatch):
    def coupe(*a, **k):
        raise module_crm.requests.ConnectionError("https://x/?client_secret=" + SECRET)

    monkeypatch.setattr(module_crm.requests, "post", coupe)
    with pytest.raises(ErreurCrm) as e:
        SalesforceCrm.depuis_identifiants("https://x.my.salesforce.com", "id-client", SECRET)
    assert SECRET not in str(e.value) and "injoignable" in str(e.value)


def _config():
    from agent_salesforce.config import Config
    return Config.depuis_env()


def test_crm_depuis_env_choisit_cli_sans_client_id(monkeypatch):
    monkeypatch.delenv("SF_CLIENT_ID", raising=False)
    cli = MagicMock(return_value="crm-cli")
    identifiants = MagicMock()
    monkeypatch.setattr(SalesforceCrm, "depuis_cli", cli)
    monkeypatch.setattr(SalesforceCrm, "depuis_identifiants", identifiants)
    assert module_crm.crm_depuis_env(_config()) == "crm-cli"
    cli.assert_called_once_with(_config().alias_org)
    identifiants.assert_not_called()


def test_crm_depuis_env_choisit_les_identifiants(monkeypatch):
    monkeypatch.setenv("SF_CLIENT_ID", "id-client")
    monkeypatch.setenv("SF_CLIENT_SECRET", SECRET)
    monkeypatch.setenv("SF_DOMAINE", "https://x.my.salesforce.com")
    identifiants = MagicMock(return_value="crm-id")
    monkeypatch.setattr(SalesforceCrm, "depuis_identifiants", identifiants)
    assert module_crm.crm_depuis_env(_config()) == "crm-id"
    identifiants.assert_called_once_with("https://x.my.salesforce.com", "id-client", SECRET)


def test_crm_depuis_env_sans_domaine(monkeypatch):
    monkeypatch.setenv("SF_CLIENT_ID", "id-client")
    monkeypatch.setenv("SF_CLIENT_SECRET", SECRET)
    monkeypatch.delenv("SF_DOMAINE", raising=False)
    with pytest.raises(ErreurCrm, match="SF_DOMAINE"):
        module_crm.crm_depuis_env(_config())


def test_identifiants_jamais_affiches(monkeypatch):
    from agent_salesforce.config import identifiants_salesforce
    monkeypatch.setenv("SF_CLIENT_ID", "id-client")
    monkeypatch.setenv("SF_CLIENT_SECRET", SECRET)
    monkeypatch.setenv("SF_DOMAINE", "https://x.my.salesforce.com")
    assert SECRET not in repr(identifiants_salesforce())


def test_mettre_a_jour():
    crm, sf = un_crm()
    resultat = crm.mettre_a_jour("Demande_Agent__c", "a0B000000000001", {"Statut__c": "En cours"})
    sf.Demande_Agent__c.update.assert_called_once_with("a0B000000000001", {"Statut__c": "En cours"})
    assert resultat.ok and resultat.id_externe == "a0B000000000001"
    assert crm.appels == 1


def test_mettre_a_jour_refusee():
    crm, sf = un_crm()
    sf.Demande_Agent__c.update.side_effect = SalesforceResourceNotFound("url", 404, "Demande_Agent__c", "absente")
    resultat = crm.mettre_a_jour("Demande_Agent__c", "a0B000000000001", {})
    assert not resultat.ok and "absente" in resultat.erreur


def test_mettre_a_jour_session_expiree():
    crm, sf = un_crm()
    sf.Demande_Agent__c.update.side_effect = SalesforceExpiredSession("url", 401, "Demande_Agent__c", "expirée")
    with pytest.raises(ErreurCrm):
        crm.mettre_a_jour("Demande_Agent__c", "a0B000000000001", {})
