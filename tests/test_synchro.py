from datetime import date
from decimal import Decimal

import pytest
from agent_emails.models import Category
from agent_factures.extraction.models import Direction, DocumentType, Invoice
from agent_factures.storage.repository import StoredInvoice
from agent_relances.models import (
    Client, DraftSource, OverdueInvoice, ReminderStatus, Stage, Tone,
)
from agent_relances.storage.repository import StoredReminder
from fabriques import email_trie
from faux_crm import FauxCrm

import agent_salesforce.synchro as synchro
from agent_salesforce.config import DATE_DEMO, Config
from agent_salesforce.crm import ErreurCrm, Fiche, ResultatEnvoi
from agent_salesforce.synchro import Matinee, Rapport, envoyer, fiches_de_la_matinee, synchroniser

AUJOURDHUI = date(2026, 10, 15)


def facture(client="Hôtel des Canuts", numero="F-2026-031"):
    return StoredInvoice(
        id=1, source_file="f.pdf", paid_at=None,
        invoice=Invoice(
            doc_type=DocumentType.INVOICE, direction=Direction.ISSUED, supplier="Atelier Lumière SAS",
            customer=client, number=numero, issue_date=date(2026, 9, 1), due_date=date(2026, 10, 1),
            amount_excl_tax=Decimal("1000.00"), vat_amount=Decimal("200.00"), amount_incl_tax=Decimal("1200.00"),
        ),
    )


def relance(cle="hotel des canuts", nom="Hôtel des Canuts", id_=7):
    ligne = OverdueInvoice(invoice_id=1, number="F-2026-031", customer=nom, amount=Decimal("1200"),
                           issue_date=date(2026, 8, 1), due_date=date(2026, 9, 1), days_late=44)
    return StoredReminder(
        id=id_, client_key=cle, client_name=nom, stage=Stage.FIRM, tone=Tone.FIRM, profile=None,
        legal_notice=False, status=ReminderStatus.TO_VALIDATE, subject="Relance", body="Bonjour",
        original_body="x", source=DraftSource.MODEL, first_try_ok=True, problems=[], cost_usd=0.0,
        seconds=0.0, prepared_on=AUJOURDHUI, decided_on=None, postponed_until=None, eml_path=None,
        invoices=[ligne], invoice_stages={},
    )


def reponse(id_=3):
    return {"id": id_, "message_id": f"<m{id_}@x>", "client_key": "hotel des canuts", "reminder_ref": "R-00007",
            "sender": "compta@hotel-canuts.fr", "subject": "Re: Relance [Réf. R-00007]", "received_at": "2026-10-20T09:30:00",
            "summary": "Paiement annoncé.", "intent": "paiement_annonce", "proposed_action": "report",
            "suspicious": False, "status": "a_traiter"}


CLIENT = Client(name="Hôtel des Canuts", email="compta@hotel-canuts.fr", contact="Marie Dupont", notes="")


def matinee(**kw):
    base = dict(
        clients=[CLIENT], factures=[facture()],
        emails=[email_trie(Category.QUOTE, de="compta@hotel-canuts.fr", message_id="<a@x>")],
        relances=[relance()], fiches_manquantes=["Imprimerie Dupont"], reponses=[reponse()], cout_usd=0.5,
    )
    return Matinee(**(base | kw))


def envoyer_matinee(m, crm):
    return envoyer(fiches_de_la_matinee(m, AUJOURDHUI), crm)


def test_ordre_respecte_les_references():
    rapport = envoyer_matinee(matinee(), FauxCrm())
    assert rapport.erreurs == []
    assert rapport.crees["Facture__c"] == 1 and rapport.crees["Relance__c"] == 1


def test_client_sans_fiche_obtient_un_compte_minimal():
    m = matinee(factures=[facture("Atelier Neuf"), facture("Atelier Neuf", "F-2")],
                relances=[relance("bureau plus", "Bureau Plus")])
    fiches = fiches_de_la_matinee(m, AUJOURDHUI)
    comptes = {f.id_externe: f.champs for f in fiches if f.objet == "Account"}
    assert comptes["client:atelier neuf"] == {"Name": "Atelier Neuf", "Type": "Customer - Direct"}
    assert "client:bureau plus" in comptes
    rapport = envoyer(fiches, FauxCrm())
    assert rapport.erreurs == []


def test_doublon_envoye_une_seule_fois():
    m = matinee(reponses=[reponse(), reponse()])
    fiches = fiches_de_la_matinee(m, AUJOURDHUI)
    cles = [(f.objet, f.id_externe) for f in fiches]
    assert len(cles) == len(set(cles))
    assert cles.count(("Reponse_Client__c", "reponse:<m3@x>")) == 1


def test_rejouer_deux_fois_sans_doublon():
    crm = FauxCrm()
    premier = envoyer_matinee(matinee(), crm)
    nombre = len(crm.fiches)
    second = envoyer_matinee(matinee(), crm)
    assert not second.crees
    assert second.mis_a_jour == premier.crees
    assert len(crm.fiches) == nombre


def test_une_fiche_refusee_n_arrete_pas_les_autres():
    crm = FauxCrm(refuser={"facture:F-2026-031"})
    m = matinee()
    fiches = fiches_de_la_matinee(m, AUJOURDHUI)
    rapport = envoyer(fiches, crm)
    assert [e[0] for e in rapport.erreurs] == ["facture:F-2026-031"]
    assert len(crm.fiches) == len(fiches) - 1


def test_session_expiree_remonte():
    class Expire:
        appels = 0

        def envoyer(self, fiche):
            raise ErreurCrm("session expirée")

    with pytest.raises(ErreurCrm):
        envoyer([Fiche("Account", "client:x", {"Name": "x"})], Expire())


def test_rapport_lisible():
    crm = FauxCrm(refuser={"facture:F-2026-031"})
    rapport = envoyer_matinee(matinee(), crm)
    rapport.appels, rapport.secondes, rapport.cout_usd = crm.appels, 1.26, 0.5
    texte = rapport.texte()
    assert "Case" in Rapport(crees={"Case": 2}).texte()
    assert "facture:F-2026-031 : refusé par Salesforce (simulé)" in texte
    assert "Erreurs :" in texte
    assert "Durée : 1.3 s" in texte and "Coût des agents : 0.500 $" in texte
    assert "Aucune erreur." in Rapport().texte()


def test_nettoyage_puis_resynchronisation():
    crm = FauxCrm()
    premier = envoyer_matinee(matinee(), crm)
    avant = dict(crm.fiches)
    supprimees = crm.supprimer_fiches_du_pont()
    assert sum(supprimees.values()) == sum(premier.crees.values())
    assert crm.fiches == {}
    second = envoyer_matinee(matinee(), crm)
    assert second.crees == premier.crees
    assert crm.fiches == avant


def test_synchroniser_de_bout_en_bout_sans_reseau(tmp_path, monkeypatch):
    config = Config(espace=tmp_path / "espace", date=DATE_DEMO, alias_org="test",
                    instantane=Config.depuis_env().instantane)
    m = matinee()
    monkeypatch.setattr(synchro.sources, "lire_clients", lambda c: m.clients)
    monkeypatch.setattr(synchro.sources, "lire_factures_emises", lambda c: m.factures)
    monkeypatch.setattr(synchro.sources, "trier_boite", lambda c, d, api: (m.emails, 0.2))
    monkeypatch.setattr(synchro.sources, "preparer_relances",
                        lambda c, d, api: (m.relances, m.fiches_manquantes, 0.1))
    monkeypatch.setattr(synchro.sources, "lire_reponses", lambda c, d, api: (m.reponses, 0.05))
    crm = FauxCrm()
    rapport = synchroniser(config, crm, object())
    assert rapport.erreurs == []
    assert rapport.appels == crm.appels > 0
    assert rapport.cout_usd == pytest.approx(0.35)
    assert rapport.secondes >= 0
    assert (config.espace / ".espace_pret").exists()


def test_deux_synchronisations_sans_doublon_de_relance(tmp_path, monkeypatch):
    # Relances réelles (api=None : modèles de secours) ; seul le tri des emails est remplacé.
    config = Config(espace=tmp_path / "espace", date=DATE_DEMO, alias_org="test",
                    instantane=Config.depuis_env().instantane)
    monkeypatch.setattr(synchro.sources, "trier_boite", lambda c, d, api: ([], 0.0))
    crm = FauxCrm()
    premier = synchroniser(config, crm, None)
    relances = sorted(cle[1] for cle in crm.fiches if cle[0] == "Relance__c")
    assert relances and premier.crees["Relance__c"] == len(relances)
    second = synchroniser(config, crm, None)
    assert sorted(cle[1] for cle in crm.fiches if cle[0] == "Relance__c") == relances
    assert second.crees["Relance__c"] == 0
    assert second.mis_a_jour["Relance__c"] == len(relances)


def test_tache_fiche_manquante_rattachee_au_compte():
    fiches = fiches_de_la_matinee(matinee(fiches_manquantes=["Imprimerie Dupont"]), AUJOURDHUI)
    tache = next(f for f in fiches if f.id_externe == "fiche-manquante:imprimerie dupont")
    assert tache.champs["WhatId"] == {"objet": "Account", "Id_Agent__c": "client:imprimerie dupont"}
    ids = [(f.objet, f.id_externe) for f in fiches]
    assert ids.index(("Account", "client:imprimerie dupont")) < ids.index(("Task", tache.id_externe))
    crm = FauxCrm()
    assert envoyer(fiches, crm).erreurs == []


def test_compte_minimal_d_une_relance_prend_sa_cle():
    # La clé d'agent-relances fait foi, même si elle ne se déduit pas du nom affiché.
    m = matinee(clients=[], factures=[], emails=[], reponses=[], fiches_manquantes=[],
                relances=[relance("bureau plus lyon", "Bureau Plus")])
    fiches = fiches_de_la_matinee(m, AUJOURDHUI)
    assert ("Account", "client:bureau plus lyon") in [(f.objet, f.id_externe) for f in fiches]
    assert envoyer(fiches, FauxCrm()).erreurs == []


def test_reclamation_du_contact_client_rattachee_sans_erreur():
    m = matinee(emails=[email_trie(Category.COMPLAINT, de="compta@hotel-canuts.fr", message_id="<r@x>")])
    fiches = fiches_de_la_matinee(m, AUJOURDHUI)
    cas = next(f for f in fiches if f.objet == "Case")
    assert cas.champs["Contact"] == {"Id_Agent__c": "contact:compta@hotel-canuts.fr"}
    rapport = envoyer(fiches, FauxCrm())
    assert rapport.erreurs == [] and rapport.crees["Case"] == 1


# -- étape B : décisions prises dans Salesforce --------------------------------------------

@pytest.fixture
def demo(tmp_path, monkeypatch):
    config = Config(espace=tmp_path / "espace", date=DATE_DEMO, alias_org="test",
                    instantane=Config.depuis_env().instantane)
    monkeypatch.setattr(synchro.sources, "trier_boite", lambda c, d, api: ([], 0.0))
    return config, FauxCrm()


def relance_sf(crm, ref):
    return crm.fiches[("Relance__c", ref)]


def poser_decision(crm, ref, choix, **champs):
    fiche = relance_sf(crm, ref)
    fiche.update({"Decision__c": choix, "Statut__c": "Décision enregistrée", **champs})


def statut_agent(config, numero):
    from agent_salesforce.espace import chemins
    from agent_salesforce.sources import lire_relances
    return next(r for r in lire_relances(chemins(config)) if r.id == numero).status


def test_appliquer_decisions_bout_en_bout(demo):
    config, crm = demo
    synchroniser(config, crm, None)
    poser_decision(crm, "R-00013", "Approuver")
    rapport = synchro.appliquer_decisions(config, crm)
    assert rapport.erreurs == []
    assert relance_sf(crm, "R-00013")["Statut__c"] == "Validée"
    assert len(list((config.espace / "boite_envoi").glob("*.eml"))) == 1
    assert "R-00013 : Validée — email prêt (non envoyé) : " in rapport.texte()
    assert statut_agent(config, 13) == ReminderStatus.VALIDATED


def test_resynchroniser_garde_la_validation(demo):
    config, crm = demo
    synchroniser(config, crm, None)
    poser_decision(crm, "R-00013", "Approuver")
    synchro.appliquer_decisions(config, crm)
    nombre = sum(1 for c in crm.fiches if c[0] == "Relance__c")
    crm.envoyes.clear()
    rapport = synchroniser(config, crm, None)
    assert rapport.erreurs == [] and rapport.decisions_reappliquees >= 1
    assert len(list((config.espace / "boite_envoi").glob("*.eml"))) == 1
    assert relance_sf(crm, "R-00013")["Decision__c"] == "Approuver"
    envoyees = [f for f in crm.envoyes if f.id_externe == "R-00013"]
    assert len(envoyees) == 1 and "Decision__c" not in envoyees[0].champs  # aucun retour
    assert relance_sf(crm, "R-00013")["Statut__c"] == "Validée"
    assert sum(1 for c in crm.fiches if c[0] == "Relance__c") == nombre
    assert statut_agent(config, 13) == ReminderStatus.VALIDATED


def test_resynchroniser_garde_texte_et_blocage(demo):
    config, crm = demo
    synchroniser(config, crm, None)
    relance_sf(crm, "R-00013").update({"Objet__c": "Mon objet", "Texte__c": "Mon texte corrigé"})
    relance_sf(crm, "R-00014").update({"Statut__c": "Bloquée par le contrôle", "Raison_Controle__c": "montant faux"})
    synchroniser(config, crm, None)
    assert relance_sf(crm, "R-00013")["Texte__c"] == "Mon texte corrigé"
    assert relance_sf(crm, "R-00013")["Objet__c"] == "Mon objet"
    assert relance_sf(crm, "R-00013")["Statut__c"] == "À valider"
    assert relance_sf(crm, "R-00014")["Statut__c"] == "Bloquée par le contrôle"
    assert relance_sf(crm, "R-00014")["Raison_Controle__c"] == "montant faux"
    assert statut_agent(config, 14) == ReminderStatus.TO_VALIDATE


def test_resynchroniser_garde_l_annulation_du_controle(demo):
    config, crm = demo
    synchroniser(config, crm, None)
    relance_sf(crm, "R-00013").update({"Statut__c": "Annulée", "Raison_Controle__c": "facture payée entre-temps",
                                       "Decision__c": "Approuver"})
    rapport = synchroniser(config, crm, None)
    assert rapport.decisions_reappliquees == 1
    assert relance_sf(crm, "R-00013")["Statut__c"] == "Annulée"
    assert relance_sf(crm, "R-00013")["Raison_Controle__c"] == "facture payée entre-temps"
    assert statut_agent(config, 13) == ReminderStatus.CANCELLED


def test_resynchroniser_garde_le_report(demo):
    config, crm = demo
    synchroniser(config, crm, None)
    poser_decision(crm, "R-00013", "Reporter", Report_Jours__c=14)
    synchro.appliquer_decisions(config, crm)
    synchroniser(config, crm, None)
    assert relance_sf(crm, "R-00013")["Statut__c"] == "Reportée"
    assert statut_agent(config, 13) == ReminderStatus.POSTPONED


def test_relances_historiques_validees_sans_decision_intactes(demo):
    config, crm = demo
    synchroniser(config, crm, None)
    validees = [c[1] for c, f in crm.fiches.items() if c[0] == "Relance__c" and f.get("Statut__c") == "Validée"]
    assert validees  # R-00009 est validée dans l'instantané
    avant = {r: dict(relance_sf(crm, r)) for r in validees}
    rapport = synchroniser(config, crm, None)
    assert rapport.decisions_reappliquees == 0
    assert {r: relance_sf(crm, r) for r in validees} == avant


def test_synchroniser_lit_salesforce_et_remonte_l_erreur(demo):
    config, _ = demo

    class CrmHorsLigne(FauxCrm):
        def relances_du_pont(self):
            raise ErreurCrm("session expirée")

    with pytest.raises(ErreurCrm):
        synchroniser(config, CrmHorsLigne(), None)


def test_approbation_refusee_au_rejeu_devient_bloquee(demo):
    config, crm = demo
    synchroniser(config, crm, None)
    # « Validée » dans Salesforce avec un texte que le contrôle refuse : le retour dit « Bloquée ».
    relance_sf(crm, "R-00013").update({"Statut__c": "Validée", "Decision__c": "Approuver",
                                       "Objet__c": "x", "Texte__c": "Montant : 1,00 €"})
    synchroniser(config, crm, None)
    fiche = relance_sf(crm, "R-00013")
    assert fiche["Statut__c"] == "Bloquée par le contrôle" and fiche["Raison_Controle__c"]
    assert fiche["Decision__c"] is None


def test_decision_enregistree_pendant_synchroniser_appliquee_une_fois(demo):
    config, crm = demo
    synchroniser(config, crm, None)
    poser_decision(crm, "R-00013", "Approuver")
    crm.envoyes.clear()
    rapport = synchroniser(config, crm, None)
    assert rapport.erreurs == [] and rapport.decisions_reappliquees == 1
    assert len(list((config.espace / "boite_envoi").glob("*.eml"))) == 1
    assert len([f for f in crm.envoyes if f.id_externe == "R-00013"]) == 1
    assert relance_sf(crm, "R-00013")["Statut__c"] == "Validée"
    assert relance_sf(crm, "R-00013")["Decision__c"] == "Approuver"
    assert statut_agent(config, 13) == ReminderStatus.VALIDATED


def test_historique_valide_avec_decision_reporter_sans_erreur(demo, monkeypatch, capsys):
    import agent_salesforce.cli as cli
    config, crm = demo
    synchroniser(config, crm, None)
    poser_decision(crm, "R-00009", "Reporter", Report_Jours__c=5)
    rapport = synchroniser(config, crm, None)
    assert rapport.erreurs == []
    assert rapport.decisions_reappliquees == 0  # déjà validée dans agent-relances : rattrapage
    assert relance_sf(crm, "R-00009")["Statut__c"] == "Validée"
    assert relance_sf(crm, "R-00009")["Decision__c"] == "Approuver"
    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(cli.SalesforceCrm, "depuis_cli", lambda alias: crm)
    monkeypatch.setattr(cli, "synchroniser", lambda c, k, a: rapport)
    assert cli.main(["synchroniser"]) == 0


def test_relance_connue_ne_recoit_plus_son_texte(demo):
    config, crm = demo
    synchroniser(config, crm, None)
    relance_sf(crm, "R-00013").update({"Statut__c": "Annulée", "Raison_Controle__c": "payée",
                                       "Objet__c": "Mon objet", "Texte__c": "Mon texte"})
    synchroniser(config, crm, None)
    assert relance_sf(crm, "R-00013")["Texte__c"] == "Mon texte"
    assert relance_sf(crm, "R-00013")["Objet__c"] == "Mon objet"


def test_reponse_connue_a_traiter_garde_le_statut_salesforce():
    connue = frozenset({"reponse:<m3@x>"})
    fiches = fiches_de_la_matinee(matinee(reponses_connues=connue), AUJOURDHUI)
    champs = next(f.champs for f in fiches if f.objet == "Reponse_Client__c")
    assert "Statut__c" not in champs and "Raison_Controle__c" not in champs
    assert champs["Intention__c"] == "Paiement annoncé"


def test_reponse_inconnue_a_traiter_recoit_son_statut():
    fiches = fiches_de_la_matinee(matinee(), AUJOURDHUI)
    champs = next(f.champs for f in fiches if f.objet == "Reponse_Client__c")
    assert champs["Statut__c"] == "À décider"


def test_reponse_connue_deja_traitee_garde_son_statut_d_agent():
    connue = frozenset({"reponse:<m3@x>"})
    m = matinee(reponses=[reponse() | {"status": "appliquee"}], reponses_connues=connue)
    champs = next(f.champs for f in fiches_de_la_matinee(m, AUJOURDHUI) if f.objet == "Reponse_Client__c")
    assert champs["Statut__c"] == "Appliquée"


def test_reponse_dans_l_ordre_apres_la_relance():
    fiches = fiches_de_la_matinee(matinee(), AUJOURDHUI)
    ordre = [f.objet for f in fiches]
    assert ordre.index("Relance__c") < ordre.index("Reponse_Client__c")


# -- étape C : décisions sur les réponses des clients ---------------------------------------

PROMESSE = "reponse:<demo-reponse_1_promesse_date@demo.local>"


@pytest.fixture
def demo_reponses(demo, monkeypatch):
    """Comme `demo`, mais les réponses sont lues par le faux lecteur (actions proposées réalistes, sans Claude)."""
    import agent_relances.replies.process as process
    from fabriques import lecteur_de_demo
    monkeypatch.setattr(process, "read_reply", lecteur_de_demo)
    lire = synchro.sources.lire_reponses
    monkeypatch.setattr(synchro.sources, "lire_reponses", lambda c, d, api: lire(c, d, object()))
    return demo


def reponse_sf(crm, ref):
    return crm.fiches[("Reponse_Client__c", ref)]


def pauses(config):
    from agent_salesforce.espace import chemins
    from agent_salesforce.sources import bases_relances
    source, _, recovery = bases_relances(chemins(config))
    try:
        return recovery.list_active_holds(config.date)
    finally:
        recovery._conn.close()  # noqa: SLF001
        source._conn.close()  # noqa: SLF001


def test_appliquer_decisions_traite_les_reponses(demo_reponses):
    config, crm = demo_reponses
    synchroniser(config, crm, None)
    assert reponse_sf(crm, PROMESSE)["Statut__c"] == "À décider"
    reponse_sf(crm, PROMESSE).update({"Decision__c": "Confirmer", "Statut__c": "Décision enregistrée"})
    rapport = synchro.appliquer_decisions(config, crm, None)
    assert rapport.erreurs == []
    assert [(r.reference, r.statut) for r in rapport.reponses] == [(PROMESSE, "Appliquée")]
    assert f"{PROMESSE} : Appliquée" in rapport.texte()
    assert reponse_sf(crm, PROMESSE)["Statut__c"] == "Appliquée"
    assert reponse_sf(crm, PROMESSE)["Decision__c"] == "Confirmer"
    assert len(pauses(config)) == 1


def test_synchroniser_reapplique_les_reponses(demo_reponses):
    config, crm = demo_reponses
    synchroniser(config, crm, None)
    reponse_sf(crm, PROMESSE).update({"Decision__c": "Confirmer", "Statut__c": "Décision enregistrée"})
    synchro.appliquer_decisions(config, crm, None)
    crm.envoyes.clear()
    rapport = synchroniser(config, crm, None)
    assert rapport.erreurs == []
    assert rapport.reponses_reappliquees == 1
    assert "Réponses réappliquées : 1" in rapport.texte()
    assert reponse_sf(crm, PROMESSE)["Statut__c"] == "Appliquée"
    assert reponse_sf(crm, PROMESSE)["Decision__c"] == "Confirmer"
    envoyees = [f for f in crm.envoyes if f.id_externe == PROMESSE]
    assert len(envoyees) == 1 and "Statut__c" not in envoyees[0].champs  # aucun retour : rien ne change
    assert len(pauses(config)) == 1


def test_synchroniser_applique_une_reponse_decidee_et_la_renvoie(demo_reponses):
    config, crm = demo_reponses
    synchroniser(config, crm, None)
    reponse_sf(crm, PROMESSE).update({"Decision__c": "Confirmer", "Statut__c": "Décision enregistrée"})
    rapport = synchroniser(config, crm, None)
    assert rapport.erreurs == [] and rapport.reponses_reappliquees == 1
    assert reponse_sf(crm, PROMESSE)["Statut__c"] == "Appliquée"


def test_synchroniser_renvoie_la_reponse_suspecte_bloquee(demo_reponses):
    config, crm = demo_reponses
    synchroniser(config, crm, None)
    fraude = "reponse:<demo-reponse_5_reponse_frauduleuse@demo.local>"
    assert reponse_sf(crm, fraude)["Statut__c"] == "Suspecte : non proposée"
    # Posée à la main malgré la règle : le pont la bloque quand même (FauxCrm ne la rejoue pas ici).
    reponse_sf(crm, fraude).update({"Decision__c": "Confirmer", "Statut__c": "Décision enregistrée"})
    rapport = synchro.appliquer_decisions(config, crm, None)
    assert rapport.reponses[0].statut == "Bloquée par le contrôle"
    assert rapport.erreurs == []
    assert reponse_sf(crm, fraude)["Decision__c"] is None
    assert pauses(config) == []
