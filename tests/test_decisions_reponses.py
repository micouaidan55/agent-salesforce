from datetime import date

import agent_relances.replies.process as process
import pytest
from agent_relances.models import PlanStatus, ReplyStatus
from fabriques import lecteur_de_demo

from agent_salesforce.config import DATE_DEMO, Config
from agent_salesforce.crm import EtatReponse
from agent_salesforce.decisions_reponses import (
    DecisionReponse, ResultatReponse, appliquer_reponses, decisions_reponses_a_appliquer,
    decisions_reponses_a_reappliquer, fiches_de_retour_reponses,
)
from agent_salesforce.espace import reinitialiser
from agent_salesforce.sources import bases_relances, lire_reponses

DEPOT = Config.depuis_env().instantane
JOUR = date(2026, 10, 15)

PROMESSE = "reponse:<demo-reponse_1_promesse_date@demo.local>"
ECHEANCIER = "reponse:<demo-reponse_2_demande_echeancier@demo.local>"
CONTESTATION = "reponse:<demo-reponse_3_contestation@demo.local>"
FRAUDE = "reponse:<demo-reponse_5_reponse_frauduleuse@demo.local>"


def espace_neuf(dossier, monkeypatch):
    """Espace de démo remis à zéro, réponses lues par le faux lecteur (aucun appel à Claude)."""
    monkeypatch.setattr(process, "read_reply", lecteur_de_demo)
    config = Config(espace=dossier, date=DATE_DEMO, alias_org="test", instantane=DEPOT)
    chemins = reinitialiser(config)
    lire_reponses(chemins, JOUR, object())
    return chemins


@pytest.fixture
def espace(tmp_path, monkeypatch):
    return espace_neuf(tmp_path / "espace", monkeypatch)


def reponse_agent(chemins, reference):
    _, _, recovery = bases_relances(chemins)
    message_id = reference.removeprefix("reponse:")
    return next(r for r in recovery.list_replies() if r["message_id"] == message_id)


def recovery_de(chemins):
    return bases_relances(chemins)[2]


def confirmer(reference, mensualites=None, motif=None):
    return DecisionReponse(reference, "Confirmer", mensualites, motif)


def test_confirmer_un_report_applique(espace):
    resultats, avertissements = appliquer_reponses([confirmer(PROMESSE)], espace, JOUR, None)
    assert avertissements == []
    assert resultats == [ResultatReponse(PROMESSE, "Appliquée", None)]
    assert reponse_agent(espace, PROMESSE)["status"] == ReplyStatus.APPLIED
    pauses = recovery_de(espace).list_active_holds(JOUR)
    assert [(p["client_key"], p["kind"]) for p in pauses] == [("bistrot saint-paul", "report")]


def test_confirmer_echeancier_depose_un_brouillon(espace):
    resultats, _ = appliquer_reponses([confirmer(ECHEANCIER)], espace, JOUR, None)
    assert resultats[0].statut == "Appliquée"
    assert len(list(espace.boite_envoi.glob("*.eml"))) == 1  # brouillon de secours : api=None
    plan = recovery_de(espace).open_plan_for("galerie nova")
    assert plan is not None and plan.status == PlanStatus.PROPOSED


def test_echeancier_trop_long_sans_motif_bloque(espace):
    resultats, _ = appliquer_reponses([confirmer(ECHEANCIER, mensualites=8)], espace, JOUR, None)
    r = resultats[0]
    assert r.statut == "Bloquée par le contrôle" and "dérogation" in r.raison
    assert reponse_agent(espace, ECHEANCIER)["status"] == ReplyStatus.TO_REVIEW
    assert not list(espace.boite_envoi.glob("*.eml"))


def test_reponse_suspecte_jamais_confirmee(espace):
    assert reponse_agent(espace, FRAUDE)["suspicious"]
    for choix in ("Confirmer", "Écarter", "Accord par téléphone"):
        resultats, _ = appliquer_reponses([DecisionReponse(FRAUDE, choix, None, None)], espace, JOUR, None)
        assert resultats == [ResultatReponse(
            FRAUDE, "Bloquée par le contrôle", "Réponse suspecte : jamais confirmée automatiquement.")]
    assert reponse_agent(espace, FRAUDE)["status"] == ReplyStatus.TO_REVIEW
    assert recovery_de(espace).list_active_holds(JOUR) == []


def test_ecarter(espace):
    resultats, avertissements = appliquer_reponses(
        [DecisionReponse(CONTESTATION, "Écarter", None, None)], espace, JOUR, None)
    assert avertissements == []
    assert resultats == [ResultatReponse(CONTESTATION, "Écartée", None)]
    assert reponse_agent(espace, CONTESTATION)["status"] == ReplyStatus.DISMISSED


def test_accord_par_telephone_sans_echeancier_bloque(espace):
    resultats, _ = appliquer_reponses([DecisionReponse(PROMESSE, "Accord par téléphone", None, None)],
                                      espace, JOUR, None)
    assert resultats == [ResultatReponse(
        PROMESSE, "Bloquée par le contrôle", "Aucun échéancier proposé à activer pour ce client.")]


def test_accord_par_telephone_apres_confirmation_active(espace):
    resultats, avertissements = appliquer_reponses(
        [confirmer(ECHEANCIER), DecisionReponse(ECHEANCIER, "Accord par téléphone", None, None)], espace, JOUR, None)
    assert avertissements == []
    assert [r.statut for r in resultats] == ["Appliquée", "Appliquée"]
    assert resultats[1].decision == "Accord par téléphone"
    plan = recovery_de(espace).open_plan_for("galerie nova")
    assert plan.status == PlanStatus.ACTIVE
    assert len(list(espace.boite_envoi.glob("*.eml"))) == 2  # proposition puis confirmation


def test_double_confirmation_rattrapee(espace):
    appliquer_reponses([confirmer(PROMESSE)], espace, JOUR, None)
    resultats, avertissements = appliquer_reponses([confirmer(PROMESSE)], espace, JOUR, None)
    r = resultats[0]
    assert r.rattrape and r.statut == "Appliquée" and r.decision == "Confirmer"
    assert len(avertissements) == 1 and PROMESSE in avertissements[0]
    assert len(recovery_de(espace).list_active_holds(JOUR)) == 1  # appliquée une seule fois


def test_ecarter_une_reponse_deja_appliquee_rattrape(espace):
    appliquer_reponses([confirmer(PROMESSE)], espace, JOUR, None)
    resultats, avertissements = appliquer_reponses(
        [DecisionReponse(PROMESSE, "Écarter", None, None)], espace, JOUR, None)
    r = resultats[0]
    assert r.rattrape and r.statut == "Appliquée" and r.decision == "Confirmer" and r.raison
    assert avertissements


def test_reponse_introuvable_avertit(espace):
    resultats, avertissements = appliquer_reponses([confirmer("reponse:<inconnue@x>")], espace, JOUR, None)
    assert resultats == []
    assert avertissements == ["reponse:<inconnue@x> : introuvable dans agent-relances, décision ignorée"]


def test_choix_absent_bloque(espace):
    resultats, _ = appliquer_reponses([DecisionReponse(PROMESSE, "", None, None)], espace, JOUR, None)
    assert resultats == [ResultatReponse(
        PROMESSE, "Bloquée par le contrôle", "Décision absente : utilisez le bouton Décider.")]


def test_une_exception_ne_fait_pas_perdre_le_lot(espace, monkeypatch):
    import agent_salesforce.decisions_reponses as module

    def panne(*a, **k):
        raise RuntimeError("panne")

    monkeypatch.setattr(module, "dismiss_reply", panne)
    resultats, _ = appliquer_reponses(
        [DecisionReponse(CONTESTATION, "Écarter", None, None), confirmer(PROMESSE)], espace, JOUR, None)
    assert resultats[0].statut == "Bloquée par le contrôle" and "panne" in resultats[0].raison
    assert resultats[1].statut == "Appliquée"


def etat(reference, statut, decision=None, mensualites=None, motif=None):
    return EtatReponse(reference, statut, decision, mensualites, motif, None)


def test_decisions_reponses_a_appliquer_filtre():
    etats = [etat(PROMESSE, "Décision enregistrée", "Confirmer"),
             etat(ECHEANCIER, "Appliquée", "Confirmer"), etat(CONTESTATION, "À décider")]
    assert decisions_reponses_a_appliquer(etats) == [DecisionReponse(PROMESSE, "Confirmer", None, None)]


def test_decisions_reponses_a_reappliquer_ordre():
    etats = [etat(PROMESSE, "Appliquée", "Confirmer"),
             etat(ECHEANCIER, "Appliquée", "Accord par téléphone", 6, None),
             etat(CONTESTATION, "Écartée", "Écarter"),
             etat(FRAUDE, "Suspecte : non proposée"), etat("reponse:<b@x>", "Bloquée par le contrôle")]
    assert decisions_reponses_a_reappliquer(etats) == [
        DecisionReponse(PROMESSE, "Confirmer", None, None),
        DecisionReponse(ECHEANCIER, "Confirmer", 6, None),
        DecisionReponse(ECHEANCIER, "Accord par téléphone", 6, None),
        DecisionReponse(CONTESTATION, "Écarter", None, None),
    ]


def test_reappliquer_apres_remise_a_zero(espace, tmp_path, monkeypatch):
    appliquer_reponses([confirmer(PROMESSE), DecisionReponse(CONTESTATION, "Écarter", None, None),
                        confirmer(ECHEANCIER), DecisionReponse(ECHEANCIER, "Accord par téléphone", None, None)],
                       espace, JOUR, None)
    etats = [etat(PROMESSE, "Appliquée", "Confirmer"), etat(CONTESTATION, "Écartée", "Écarter"),
             etat(ECHEANCIER, "Appliquée", "Accord par téléphone")]
    neuf = espace_neuf(tmp_path / "neuf", monkeypatch)
    resultats, avertissements = appliquer_reponses(decisions_reponses_a_reappliquer(etats), neuf, JOUR, None)
    assert avertissements == []
    assert [(r.reference, r.statut, r.rattrape) for r in resultats] == [
        (PROMESSE, "Appliquée", False), (CONTESTATION, "Écartée", False),
        (ECHEANCIER, "Appliquée", False), (ECHEANCIER, "Appliquée", False),  # confirmation puis accord
    ]
    assert reponse_agent(neuf, CONTESTATION)["status"] == ReplyStatus.DISMISSED
    assert recovery_de(neuf).open_plan_for("galerie nova").status == PlanStatus.ACTIVE
    assert len(recovery_de(neuf).list_active_holds(JOUR)) == 1


def test_fiche_de_retour_bloquee_vide_la_decision():
    fiches = fiches_de_retour_reponses([
        ResultatReponse(PROMESSE, "Bloquée par le contrôle", "x" * 5000),
        ResultatReponse(CONTESTATION, "Écartée", None),
        ResultatReponse(ECHEANCIER, "Appliquée", None, rattrape=True, decision="Confirmer"),
    ])
    assert [(f.objet, f.id_externe) for f in fiches] == [
        ("Reponse_Client__c", PROMESSE), ("Reponse_Client__c", CONTESTATION), ("Reponse_Client__c", ECHEANCIER)]
    bloquee, ecartee, rattrapee = (f.champs for f in fiches)
    assert bloquee["Decision__c"] is None and bloquee["Statut__c"] == "Bloquée par le contrôle"
    assert len(bloquee["Raison_Controle__c"]) <= 4000
    assert ecartee == {"Statut__c": "Écartée", "Raison_Controle__c": None}
    assert rattrapee["Decision__c"] == "Confirmer"


def test_fiche_de_retour_une_seule_par_reponse():
    fiches = fiches_de_retour_reponses([
        ResultatReponse(ECHEANCIER, "Appliquée", None),
        ResultatReponse(ECHEANCIER, "Appliquée", None, decision="Accord par téléphone"),
    ])
    assert len(fiches) == 1
    assert fiches[0].champs == {"Decision__c": "Accord par téléphone", "Statut__c": "Appliquée",
                                "Raison_Controle__c": None}
