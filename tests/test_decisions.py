from datetime import date, timedelta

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
    resultats, avertissements = appliquer([decision("R-00999"), decision("R-XYZ")], espace, JOUR)
    assert resultats == []
    assert avertissements == [
        "R-00999 : introuvable dans agent-relances, décision ignorée. Lancez synchroniser pour reconstruire l'espace.",
        "R-XYZ : introuvable dans agent-relances, décision ignorée. Lancez synchroniser pour reconstruire l'espace.",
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
    assert [d.reference for d in decisions] == ["R-00001", "R-00003", "R-00004", "R-00005"]
    assert decisions[0] == Decision("R-00001", "Approuver", 7, None, "O", "T")
    assert decisions[1].choix == ""  # statut posé à la main : bloqué plus tard
    assert decisions[2].report_jours == 7 and decisions[2].objet == "" and decisions[2].texte == ""
    assert decisions[3].raison == "x"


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


def test_raison_de_controle_coupee_a_4000():
    fiche = fiches_de_retour([ResultatDecision("R-00013", "Bloquée par le contrôle", "x" * 5000, None)])[0]
    assert len(fiche.champs["Raison_Controle__c"]) == 4000


def test_rattrapage_d_une_relance_deja_traitee(espace):
    # R-00009 est déjà validée dans la démo, R-00014 est reportée à la main avant la décision.
    _, store, _ = bases_relances(espace)
    store.postpone(14, 5, JOUR)
    resultats, avertissements = appliquer([decision("R-00009"), decision("R-00014", "Annuler")], espace, JOUR)
    assert avertissements == [
        "R-00009 : déjà traitée dans agent-relances, statut recopié",
        "R-00014 : Déjà reportée dans agent-relances avant votre décision « Annuler » : elle n'a pas pu être appliquée.",
    ]
    assert resultats[0].statut == "Validée"  # eml recopié : voir le test d'idempotence
    assert (resultats[1].statut, resultats[1].report_jours) == ("Reportée", 5)
    assert statut_en_base(espace, 14).status == ReminderStatus.POSTPONED  # rien n'a été rejoué


def test_choix_inconnu_est_bloque(espace):
    resultats, _ = appliquer([decision(choix="Peut-être")], espace, JOUR)
    r = resultats[0]
    assert r.statut == "Bloquée par le contrôle"
    assert r.raison == "Décision inconnue : Peut-être. Choisissez Approuver, Reporter ou Annuler."
    assert fiches_de_retour(resultats)[0].champs["Decision__c"] is None
    assert statut_en_base(espace, 13).status == ReminderStatus.TO_VALIDATE


def test_statut_decision_enregistree_sans_decision_est_bloque(espace):
    decisions = decisions_a_appliquer([etat("R-00013", decision=None)])
    resultats, _ = appliquer(decisions, espace, JOUR)
    r = resultats[0]
    assert r.statut == "Bloquée par le contrôle"
    assert r.raison == "Décision absente : utilisez le bouton Décider."
    assert fiches_de_retour(resultats)[0].champs["Decision__c"] is None
    assert statut_en_base(espace, 13).status == ReminderStatus.TO_VALIDATE


def test_une_exception_ne_fait_pas_perdre_le_lot(espace, monkeypatch):
    from agent_relances.storage.repository import ReminderStore
    vrai = ReminderStore.postpone

    def casse(self, numero, jours, today):
        if numero == 13:
            raise RuntimeError("base verrouillée")
        return vrai(self, numero, jours, today)

    monkeypatch.setattr(ReminderStore, "postpone", casse)
    resultats, _ = appliquer([decision("R-00013", "Reporter"), decision("R-00014", "Reporter")], espace, JOUR)
    assert resultats[0].statut == "Bloquée par le contrôle" and "base verrouillée" in resultats[0].raison
    assert resultats[1].statut == "Reportée"


@pytest.mark.parametrize("demande, applique", [(0, 1), (-3, 1), (120, 90), (30, 30)])
def test_report_hors_bornes(espace, demande, applique):
    resultats, avertissements = appliquer([decision(choix="Reporter", jours=demande)], espace, JOUR)
    assert resultats[0].report_jours == applique
    assert fiches_de_retour(resultats)[0].champs["Report_Jours__c"] == applique
    assert statut_en_base(espace, 13).postponed_until == date(2026, 10, 15) + timedelta(days=applique)
    assert bool(avertissements) == (demande != applique)


def test_appliquer_deux_fois_est_idempotent(espace):
    objet, texte = texte_de(espace, 13)
    premier, _ = appliquer([decision(objet=objet, texte=texte)], espace, JOUR)
    second, avertissements = appliquer([decision(objet=objet, texte=texte)], espace, JOUR)
    assert len(list(espace.boite_envoi.glob("*.eml"))) == 1
    assert second[0].statut == "Validée" and second[0].eml == premier[0].eml
    assert avertissements == ["R-00013 : déjà traitée dans agent-relances, statut recopié"]


def test_rattrapage_validee_malgre_un_autre_choix(espace):
    resultats, avertissements = appliquer([decision("R-00009", "Reporter")], espace, JOUR)
    phrase = "Déjà validée dans agent-relances avant votre décision « Reporter » : elle n'a pas pu être appliquée."
    assert avertissements == [f"R-00009 : {phrase}"]
    assert fiches_de_retour(resultats)[0].champs == {
        "Decision__c": "Approuver", "Statut__c": "Validée", "Raison_Controle__c": phrase,
    }
