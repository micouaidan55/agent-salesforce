from datetime import date

import pytest
from agent_factures.storage.db import connect as connecter_factures
from agent_factures.storage.repository import InvoiceRepository
from agent_relances.models import ReminderStatus

from agent_salesforce.config import DATE_DEMO, Config
from agent_salesforce.crm import EtatRelance, Fiche
from agent_salesforce.decisions import (
    Decision, ResultatDecision, appliquer, decisions_a_appliquer, fiches_de_retour,
)
from agent_salesforce.espace import reinitialiser
from agent_salesforce.sources import bases_relances, preparer_relances

DEPOT = Config.depuis_env().instantane
JOUR = date(2026, 10, 15)


@pytest.fixture
def espace(tmp_path):
    """Espace de démo remis à zéro ; relances préparées par le texte de secours, sans appel à Claude."""
    config = Config(espace=tmp_path / "espace", date=DATE_DEMO, alias_org="test", instantane=DEPOT)
    chemins = reinitialiser(config)
    preparer_relances(chemins, JOUR, None)
    return chemins


def statut_en_base(chemins, numero):
    _, store, _ = bases_relances(chemins)
    return store.get(numero)


def texte_de(chemins, numero):
    relance = statut_en_base(chemins, numero)
    return relance.subject, relance.body


def decision(reference="R-00013", choix="Approuver", objet="Relance", texte="Bonjour", jours=7, raison=None):
    return Decision(reference=reference, choix=choix, report_jours=jours, raison=raison, objet=objet, texte=texte)


def test_approuver_valide_et_ecrit_l_eml(espace):
    objet, texte = texte_de(espace, 13)
    resultats, avertissements = appliquer([decision(objet=objet, texte=texte)], espace, JOUR)
    assert avertissements == []
    assert len(resultats) == 1
    r = resultats[0]
    assert (r.reference, r.statut, r.raison) == ("R-00013", "Validée", None)
    assert r.eml and r.eml.endswith(".eml") and (espace.boite_envoi / r.eml.rsplit("/", 1)[-1]).exists()
    assert statut_en_base(espace, 13).status == ReminderStatus.VALIDATED


def test_texte_corrige_au_mauvais_montant_est_bloque(espace):
    objet, texte = texte_de(espace, 13)
    faux = texte.replace("2 450,00", "1 000,00").replace("2450,00", "1000,00")
    assert faux != texte
    resultats, _ = appliquer([decision(objet=objet, texte=faux)], espace, JOUR)
    r = resultats[0]
    assert r.statut == "Bloquée par le contrôle" and r.raison and r.eml is None
    assert not list(espace.boite_envoi.glob("*.eml"))
    assert statut_en_base(espace, 13).status == ReminderStatus.TO_VALIDATE
    # une décision corrigée passe ensuite
    resultats, _ = appliquer([decision(objet=objet, texte=texte)], espace, JOUR)
    assert resultats[0].statut == "Validée"


def test_facture_payee_entre_temps_annule(espace):
    InvoiceRepository(connecter_factures(str(espace.base_factures))).mark_paid(8, JOUR)
    objet, texte = texte_de(espace, 13)
    resultats, _ = appliquer([decision(objet=objet, texte=texte)], espace, JOUR)
    r = resultats[0]
    assert r.statut == "Annulée" and "payée entre-temps" in r.raison and r.eml is None
    assert statut_en_base(espace, 13).status == ReminderStatus.CANCELLED
    fiche = fiches_de_retour(resultats)[0]
    assert fiche.champs["Statut__c"] == "Annulée"
    assert fiche.champs["Raison_Controle__c"] == r.raison
    assert "Decision__c" not in fiche.champs


def test_reporter_et_annuler(espace):
    resultats, _ = appliquer([
        decision("R-00013", "Reporter", jours=7),
        decision("R-00014", "Annuler", raison="Client en litige"),
    ], espace, JOUR)
    assert [(r.reference, r.statut) for r in resultats] == [("R-00013", "Reportée"), ("R-00014", "Annulée")]
    reportee = statut_en_base(espace, 13)
    assert reportee.status == ReminderStatus.POSTPONED and reportee.postponed_until == date(2026, 10, 22)
    assert statut_en_base(espace, 14).status == ReminderStatus.CANCELLED
    _, store, _ = bases_relances(espace)
    journal = [e for e in store.list_log() if e["reminder_id"] == 14 and e["action"] == "annulee"]
    assert journal and journal[0]["detail"]["raison"] == "Client en litige"


def test_reference_inconnue_avertit(espace):
    resultats, avertissements = appliquer([
        decision("R-00999"), decision("R-00009"),  # absente, et déjà validée
    ], espace, JOUR)
    assert resultats == []
    assert avertissements == [
        "R-00999 : introuvable ou déjà traitée dans agent-relances, décision ignorée",
        "R-00009 : introuvable ou déjà traitée dans agent-relances, décision ignorée",
    ]


def etat(ref="R-00001", statut="Décision enregistrée", decision=None, **kw):
    return EtatRelance(id_externe=ref, statut=statut, decision=decision, report_jours=kw.get("jours"),
                       raison_annulation=kw.get("raison"), objet=kw.get("objet"), texte=kw.get("texte"))


def test_decisions_a_appliquer_filtre():
    etats = [
        etat("R-00001", decision="Approuver", objet="O", texte="T"),
        etat("R-00002", statut="Validée", decision="Approuver"),
        etat("R-00003", decision=None),
        etat("R-00004", decision="Reporter"),
        etat("R-00005", decision="Annuler", raison="x"),
    ]
    decisions = decisions_a_appliquer(etats)
    assert [d.reference for d in decisions] == ["R-00001", "R-00004", "R-00005"]
    assert decisions[0] == Decision("R-00001", "Approuver", 7, None, "O", "T")
    assert decisions[1].report_jours == 7 and decisions[1].objet == "" and decisions[1].texte == ""
    assert decisions[2].raison == "x"


def test_fiches_de_retour_vident_la_decision_si_bloquee():
    fiches = fiches_de_retour([
        ResultatDecision("R-00013", "Bloquée par le contrôle", "montant faux\nautre", None),
        ResultatDecision("R-00014", "Validée", None, "x.eml"),
        ResultatDecision("R-00015", "Reportée", None, None),
    ])
    bloquee, validee, reportee = fiches
    assert bloquee == Fiche("Relance__c", "R-00013", {
        "Decision__c": None, "Statut__c": "Bloquée par le contrôle", "Raison_Controle__c": "montant faux\nautre",
    })
    assert "Decision__c" in bloquee.champs and bloquee.champs["Decision__c"] is None
    assert validee.champs == {"Statut__c": "Validée", "Raison_Controle__c": None}
    assert reportee.champs == {"Statut__c": "Reportée", "Raison_Controle__c": None}
