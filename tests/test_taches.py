"""Le travail d'une demande venue de Salesforce, sans HTTP : espace réel, faux CRM, faux lecteurs d'agents."""

import threading
import time

import agent_relances.replies.process as process
import pytest
from fabriques import lecteur_de_demo
from faux_crm import FauxCrm

import agent_salesforce.synchro as synchro
from agent_salesforce import espace, taches
from agent_salesforce.config import DATE_DEMO, Config
from agent_salesforce.crm import ErreurCrm, Fiche
from agent_salesforce.espace import PRET
from agent_salesforce.taches import ACTIONS, Demande, FilDeTravail, executer

CANUTS = "client:hotel des canuts"


@pytest.fixture
def demo(tmp_path, monkeypatch):
    config = Config(espace=tmp_path / "espace", date=DATE_DEMO, alias_org="test",
                    instantane=Config.depuis_env().instantane)
    monkeypatch.setattr(synchro.sources, "trier_boite", lambda c, d, api: ([], 0.0))
    monkeypatch.setattr(process, "read_reply", lecteur_de_demo)
    lire = synchro.sources.lire_reponses
    monkeypatch.setattr(synchro.sources, "lire_reponses", lambda c, d, api: lire(c, d, object()))
    return config, FauxCrm()


def test_actions():
    assert ACTIONS == ("verifier_factures", "preparer_relance", "lire_reponses", "appliquer_decisions",
                       "synchroniser")


def test_verifier_factures_ecrit_les_anomalies(demo):
    config, crm = demo
    espace.reinitialiser(config)
    crm.envoyer(Fiche("Account", CANUTS, {"Name": "Hôtel des Canuts"}))
    rapport = executer("verifier_factures", CANUTS, config, crm, None)
    assert rapport.statut == "Terminée", rapport.message
    en_retard = crm.fiches[("Facture__c", "facture:AL-2026-118")]
    assert en_retard["Anomalies__c"].startswith("Échéance du 10/10/2026 dépassée de 5 jours")
    assert en_retard["Verifiee_Le__c"] == "2026-10-15"
    # facture payée : l'échéance passée n'est pas une anomalie
    assert crm.fiches[("Facture__c", "facture:AL-2026-040")]["Anomalies__c"] == "Aucune anomalie."
    assert "AL-2026-118 : Échéance du 10/10/2026 dépassée" in rapport.message
    factures = {cle[1] for cle in crm.fiches if cle[0] == "Facture__c"}
    assert factures == {"facture:AL-2026-040", "facture:AL-2026-041", "facture:AL-2026-042",
                        "facture:AL-2026-118"}
    assert rapport.cout_usd == 0 and rapport.secondes >= 0


def test_verifier_factures_client_sans_facture(demo):
    config, crm = demo
    espace.reinitialiser(config)
    rapport = executer("verifier_factures", "client:inconnu", config, crm, None)
    assert rapport.statut == "Terminée" and rapport.message == "Aucune facture émise pour ce client."


def test_espace_absent_rejoue_la_matinee(demo):
    config, crm = demo
    rapport = executer("lire_reponses", CANUTS, config, crm, None)
    assert rapport.statut == "Terminée", rapport.message
    assert rapport.message.startswith("Espace reconstruit (matinée rejouée, décisions réappliquées).")
    assert (config.espace / PRET).exists()
    assert ("Relance__c", "R-00013") in crm.fiches  # toute la matinée a été envoyée
    assert "1 réponse(s) pour ce client, dont 1 à décider." in rapport.message


def test_synchroniser_sans_prefixe(demo):
    config, crm = demo
    rapport = executer("synchroniser", None, config, crm, None)
    assert rapport.statut == "Terminée", rapport.message
    assert not rapport.message.startswith("Espace reconstruit")
    assert "Relance__c : " in rapport.message


def test_espace_pret_pas_de_rejeu(demo):
    config, crm = demo
    executer("synchroniser", None, config, crm, None)
    rapport = executer("lire_reponses", CANUTS, config, crm, None)
    assert rapport.message == "1 réponse(s) pour ce client, dont 1 à décider."


def test_preparer_relance_seulement_ce_client(demo):
    config, crm = demo
    espace.reinitialiser(config)  # rien n'est encore préparé : prepare_today prépare pour tous les clients
    rapport = executer("preparer_relance", CANUTS, config, crm, None)
    assert rapport.statut == "Terminée", rapport.message
    relances = [f for f in crm.envoyes if f.objet == "Relance__c"]
    assert relances
    assert {f.champs["Compte__r"]["Id_Agent__c"] for f in relances} == {CANUTS}
    assert ("Account", CANUTS) in crm.fiches
    assert not [c for c in crm.fiches if c[0] == "Account" and c[1] != CANUTS and c[1].startswith("client:")]
    assert rapport.message == "R-00013 : À valider"


def test_preparer_relance_aucune_due(demo):
    config, crm = demo
    espace.reinitialiser(config)
    rapport = executer("preparer_relance", "client:cafe des arts", config, crm, None)
    assert rapport.statut == "Terminée", rapport.message
    assert rapport.message == "Aucune relance due pour ce client."
    assert not [f for f in crm.envoyes if f.objet == "Relance__c"]


def test_preparer_relance_garde_le_texte_de_l_humain(demo):
    config, crm = demo
    executer("synchroniser", None, config, crm, None)
    crm.fiches[("Relance__c", "R-00013")]["Texte__c"] = "Texte corrigé par l'humain"
    executer("preparer_relance", CANUTS, config, crm, None)
    assert crm.fiches[("Relance__c", "R-00013")]["Texte__c"] == "Texte corrigé par l'humain"


def _relances_sf(crm):
    return {cle[1]: champs for cle, champs in crm.fiches.items() if cle[0] == "Relance__c"}


def test_preparer_relance_ne_refait_pas_la_journee(demo, monkeypatch):
    # prepare_today supprime toutes les relances « à valider » de l'espace et les renumérote : rejoué, il
    # laisserait des Relance__c orphelines et ferait ignorer les décisions des autres clients.
    config, crm = demo
    executer("synchroniser", None, config, crm, None)
    avant = set(_relances_sf(crm))
    autre = next(ref for ref, champs in _relances_sf(crm).items()
                 if champs["Statut__c"] == "À valider" and champs["Compte__r"]["Id_Agent__c"] != CANUTS)

    def interdit(*a, **k):
        raise AssertionError("la journée est déjà préparée : prepare_today ne doit pas être rappelé")

    monkeypatch.setattr(taches.sources, "preparer_relances", interdit)
    rapport = executer("preparer_relance", CANUTS, config, crm, None)
    assert rapport.statut == "Terminée", rapport.message
    assert rapport.message == "R-00013 : À valider" and rapport.cout_usd == 0
    assert set(_relances_sf(crm)) == avant
    envoyees = {f.id_externe for f in crm.envoyes if f.objet == "Relance__c"}
    assert envoyees <= avant
    # la décision prise sur la relance d'un autre client est toujours appliquée
    _relances_sf(crm)[autre].update({"Decision__c": "Approuver", "Statut__c": "Décision enregistrée"})
    rapport = executer("appliquer_decisions", None, config, crm, None)
    assert rapport.statut == "Terminée", rapport.message
    assert f"{autre} : Validée" in rapport.message and "introuvable" not in rapport.message
    assert _relances_sf(crm)[autre]["Statut__c"] == "Validée"


def test_preparer_relance_espace_reconstruit_sans_seconde_preparation(demo, monkeypatch):
    config, crm = demo
    appels = []
    preparer = taches.sources.preparer_relances
    monkeypatch.setattr(taches.sources, "preparer_relances", lambda *a: appels.append(1) or preparer(*a))
    rapport = executer("preparer_relance", CANUTS, config, crm, None)
    assert rapport.statut == "Terminée", rapport.message
    assert rapport.message == f"{taches.ESPACE_RECONSTRUIT}\nR-00013 : À valider"
    assert len(appels) == 1  # celle de la matinée rejouée, pas une seconde pour ce client
    assert ("Relance__c", "R-00013") in crm.fiches and ("Relance__c", "R-00018") not in crm.fiches


def test_lire_reponses_deux_fois_ne_relit_rien(demo, monkeypatch):
    # process_replies ne lit que les emails dont le message_id est inconnu : un second passage ne rappelle
    # pas Claude et ne recrée aucune réponse.
    config, crm = demo
    executer("synchroniser", None, config, crm, None)
    avant = {cle for cle in crm.fiches if cle[0] == "Reponse_Client__c"}
    appels = []
    monkeypatch.setattr(process, "read_reply", lambda *a, **k: appels.append(1) or lecteur_de_demo(*a, **k))
    rapport = executer("lire_reponses", CANUTS, config, crm, None)
    assert rapport.statut == "Terminée" and rapport.cout_usd == 0
    assert not appels
    assert {cle for cle in crm.fiches if cle[0] == "Reponse_Client__c"} == avant


def test_appliquer_decisions(demo):
    config, crm = demo
    executer("synchroniser", None, config, crm, None)
    crm.fiches[("Relance__c", "R-00013")].update({"Decision__c": "Approuver", "Statut__c": "Décision enregistrée"})
    rapport = executer("appliquer_decisions", None, config, crm, None)
    assert rapport.statut == "Terminée", rapport.message
    assert "R-00013 : Validée" in rapport.message
    assert crm.fiches[("Relance__c", "R-00013")]["Statut__c"] == "Validée"


def test_exception_devient_erreur(demo, monkeypatch):
    config, crm = demo
    espace.reinitialiser(config)

    def boum(c):
        raise RuntimeError("boum")

    monkeypatch.setattr(taches.sources, "lire_factures_emises", boum)
    rapport = executer("verifier_factures", CANUTS, config, crm, None)
    assert rapport.statut == "Erreur" and rapport.message == "RuntimeError: boum"


def test_erreur_crm_rendue_telle_quelle(demo, monkeypatch):
    config, crm = demo
    espace.reinitialiser(config)

    def expire():
        raise ErreurCrm("La session Salesforce a expiré.")

    monkeypatch.setattr(crm, "reponses_du_pont", expire)
    rapport = executer("lire_reponses", CANUTS, config, crm, None)
    assert rapport.statut == "Erreur" and rapport.message == "La session Salesforce a expiré."


def test_action_ou_compte_invalide_sans_exception(demo):
    config, crm = demo
    assert executer("supprimer_tout", None, config, crm, None).statut == "Erreur"
    rapport = executer("verifier_factures", None, config, crm, None)
    assert rapport.statut == "Erreur" and "compte" in rapport.message
    assert not crm.envoyes


# -- le fil de travail ------------------------------------------------------------------


def test_deux_demandes_jamais_en_meme_temps(demo):
    config, _ = demo
    crms = []
    liberer = threading.Event()
    premiere_commencee = threading.Event()
    verrou = threading.Lock()
    etat = {"en_cours": 0, "max": 0, "commencees": 0}

    def lent(action, compte, config, crm, api):
        with verrou:
            etat["en_cours"] += 1
            etat["commencees"] += 1
            etat["max"] = max(etat["max"], etat["en_cours"])
        premiere_commencee.set()
        liberer.wait(5)
        time.sleep(0.05)
        with verrou:
            etat["en_cours"] -= 1
        return taches.RapportTache("Terminée", action, 0.0, 0.0)

    def fabrique(c):
        crms.append(FauxCrm())
        return crms[-1]

    fil = FilDeTravail(config, fabrique_crm=fabrique, fabrique_api=lambda: None, executer=lent)
    fil.demarrer()
    fil.demarrer()  # un second démarrage ne crée pas de second fil
    assert fil.soumettre(Demande("a0B000000000001", "synchroniser", None))
    assert fil.soumettre(Demande("a0B000000000002", "appliquer_decisions", None))
    assert premiere_commencee.wait(5)
    assert etat["commencees"] == 1  # la première est bloquée sur `liberer` : la seconde attend dans la file
    assert fil.file.qsize() == 1
    liberer.set()
    fin = time.monotonic() + 5
    while fil.traitees < 2 and time.monotonic() < fin:
        time.sleep(0.02)
    assert fil.traitees == 2
    assert etat["max"] == 1
    assert len(crms) == 2  # un CRM neuf par demande
    assert [m[2]["Statut__c"] for m in crms[0].mises_a_jour] == ["En cours", "Terminée"]
    assert len([t for t in threading.enumerate() if t.name == "fil-de-travail-du-pont"]) == 1


def test_demande_en_double_refusee_par_le_fil(demo):
    config, _ = demo
    fil = FilDeTravail(config, fabrique_crm=lambda c: FauxCrm(), fabrique_api=lambda: None)
    assert fil.soumettre(Demande("a0B000000000001", "synchroniser", None))
    assert not fil.soumettre(Demande("a0B000000000001", "synchroniser", None))
    assert fil.file.qsize() == 1


def test_mise_a_jour_finale_echouee_journalisee(demo, caplog):
    config, _ = demo
    crm = FauxCrm(refuser={"a0B000000000001"})

    def rapide(action, compte, config, crm, api):
        return taches.RapportTache("Terminée", "x" * 40000, 0.123, 1.5)

    fil = FilDeTravail(config, fabrique_crm=lambda c: crm, fabrique_api=lambda: None, executer=rapide)
    fil.soumettre(Demande("a0B000000000001", "synchroniser", None))
    with caplog.at_level("WARNING"):
        fil.traiter_suivante()
    assert "a0B000000000001" in caplog.text
    assert fil.traitees == 1


def test_message_coupe_a_32000(demo):
    config, _ = demo
    crm = FauxCrm()

    def rapide(action, compte, config, crm, api):
        return taches.RapportTache("Terminée", "x" * 40000, 0.123, 1.5)

    fil = FilDeTravail(config, fabrique_crm=lambda c: crm, fabrique_api=lambda: None, executer=rapide)
    fil.soumettre(Demande("a0B000000000001", "synchroniser", None))
    fil.traiter_suivante()
    objet, ident, champs = crm.mises_a_jour[-1]
    assert (objet, ident) == ("Demande_Agent__c", "a0B000000000001")
    assert len(champs["Message__c"]) == 32000
    assert champs["Cout_USD__c"] == 0.123 and champs["Duree_S__c"] == 1.5


def test_connexion_impossible_journalisee(demo, caplog):
    config, _ = demo

    def refuse(c):
        raise ErreurCrm("Connexion à Salesforce refusée : vérifiez SF_CLIENT_ID et SF_CLIENT_SECRET.")

    fil = FilDeTravail(config, fabrique_crm=refuse, fabrique_api=lambda: None)
    fil.soumettre(Demande("a0B000000000001", "synchroniser", None))
    with caplog.at_level("WARNING"):
        fil.traiter_suivante()
    assert "Connexion à Salesforce refusée" in caplog.text
    assert fil.traitees == 1
