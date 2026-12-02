"""Décisions prises dans Salesforce : lues, appliquées par agent-relances (qui recontrôle tout), renvoyées en fiches."""

import re
from dataclasses import dataclass
from datetime import date

from agent_relances.models import ReminderStatus
from agent_relances.prepare import validate_reminder

from agent_salesforce.correspondance.relances import BLOQUEE, DECISION_ENREGISTREE, STATUTS
from agent_salesforce.crm import EtatRelance, Fiche
from agent_salesforce.espace import Chemins
from agent_salesforce.sources import bases_relances
from agent_salesforce.textes import TEXTE_MOYEN, coupe

REPORT_PAR_DEFAUT = 7
REPORT_MAXIMUM = 90
REFERENCE = re.compile(r"R-(\d+)")


@dataclass(frozen=True)
class Decision:
    reference: str
    choix: str  # « Approuver », « Reporter » ou « Annuler »
    report_jours: int
    raison: str | None
    objet: str
    texte: str


@dataclass(frozen=True)
class ResultatDecision:
    reference: str
    statut: str  # libellé Salesforce final
    raison: str | None
    eml: str | None
    report_jours: int | None = None  # valeur réellement appliquée, pour « Reportée »
    decision: str | None = None  # imposée au retour (rattrapage d'une relance validée malgré un autre choix)
    rattrape: bool = False  # la relance était déjà traitée : la décision n'a pas été appliquée


def decisions_a_appliquer(etats: list[EtatRelance]) -> list[Decision]:
    """Seules les décisions que le Flow vient d'enregistrer : une relance déjà traitée n'est jamais rejouée."""
    decisions = []
    for e in etats:
        if e.statut != DECISION_ENREGISTREE:
            continue
        jours = REPORT_PAR_DEFAUT if e.report_jours is None else e.report_jours
        decisions.append(Decision(
            reference=e.id_externe, choix=e.decision or "", report_jours=jours,
            raison=e.raison_annulation, objet=e.objet or "", texte=e.texte or "",
        ))
    return decisions


def decisions_a_reappliquer(etats: list[EtatRelance]) -> list[Decision]:
    """Après la remise à zéro de l'espace : tout ce que Salesforce a déjà tranché est rejoué dans agent-relances.

    L'espace refait perd les décisions (et le paiement d'une facture enregistré par le contrôle) ;
    Salesforce, lui, les a gardées. Une relance « Bloquée » ou « À valider » n'a rien à rejouer.
    """
    decisions = decisions_a_appliquer(etats)
    for e in etats:
        if e.statut == "Validée" and e.decision == "Approuver":
            choix, jours, raison = "Approuver", REPORT_PAR_DEFAUT, None
        elif e.statut == "Reportée":
            choix, jours, raison = "Reporter", REPORT_PAR_DEFAUT if e.report_jours is None else e.report_jours, None
        elif e.statut == "Annulée":
            choix, jours = "Annuler", REPORT_PAR_DEFAUT
            raison = e.raison_annulation or e.raison_controle or "Annulée dans Salesforce"
        else:
            continue
        decisions.append(Decision(e.id_externe, choix, jours, raison, e.objet or "", e.texte or ""))
    return decisions


ETATS_RATTRAPES = {
    ReminderStatus.VALIDATED: ("validée", {"Approuver"}),
    ReminderStatus.POSTPONED: ("reportée", {"Reporter"}),
    ReminderStatus.CANCELLED: ("annulée", {"Annuler", "Approuver"}),  # Approuver + annulée : contrôle (facture payée)
    ReminderStatus.HUMAN: ("passée à un humain", set()),
}


def _rattrapage(d: Decision, relance) -> tuple[ResultatDecision, str]:
    """La relance est déjà traitée dans agent-relances : on recopie son état (la vérité), avec l'avertissement."""
    jours = None
    if relance.status == ReminderStatus.POSTPONED and relance.postponed_until and relance.decided_on:
        jours = (relance.postponed_until - relance.decided_on).days
    eml = relance.eml_path if relance.status == ReminderStatus.VALIDATED else None
    mot, attendus = ETATS_RATTRAPES[relance.status]
    raison = decision = None
    message = f"{d.reference} : déjà traitée dans agent-relances, statut recopié"
    if d.choix not in attendus:
        raison = f"Déjà {mot} dans agent-relances avant votre décision « {d.choix} » : elle n'a pas pu être appliquée."
        message = f"{d.reference} : {raison}"
        if relance.status == ReminderStatus.VALIDATED:
            decision = "Approuver"  # sinon la règle Validee_Seulement_Si_Approuvee refuse la mise à jour
    return ResultatDecision(d.reference, STATUTS[relance.status], raison, eml, jours, decision, True), message


def _appliquer_une(d: Decision, relance, source, store, chemins: Chemins, aujourd_hui: date,
                   avertissements: list[str]) -> ResultatDecision:
    numero = relance.id
    if d.choix == "Approuver":
        verdict = validate_reminder(store, source, numero, d.objet, d.texte, chemins.boite_envoi, aujourd_hui)
        raison = "\n".join(verdict.problems)
        if verdict.ok:
            return ResultatDecision(d.reference, "Validée", None, store.get(numero).eml_path)
        if verdict.cancelled:
            return ResultatDecision(d.reference, "Annulée", raison, None)
        return ResultatDecision(d.reference, BLOQUEE, raison, None)
    if d.choix == "Reporter":
        jours = max(1, min(d.report_jours, REPORT_MAXIMUM))
        if jours != d.report_jours:
            avertissements.append(f"{d.reference} : report de {d.report_jours} jours ramené à {jours} (de 1 à {REPORT_MAXIMUM})")
        store.postpone(numero, jours, aujourd_hui)
        return ResultatDecision(d.reference, "Reportée", None, None, jours)
    if d.choix == "Annuler":
        store.cancel(numero, aujourd_hui)
        store.log(numero, "annulee", {"raison": d.raison})
        return ResultatDecision(d.reference, "Annulée", None, None)
    return ResultatDecision(
        d.reference, BLOQUEE, f"Décision inconnue : {d.choix}. Choisissez Approuver, Reporter ou Annuler.", None)


def appliquer(decisions: list[Decision], chemins: Chemins, aujourd_hui: date) -> tuple[list[ResultatDecision], list[str]]:
    """Applique chaque décision dans l'espace ; agent-relances garde le dernier mot (contrôle du brouillon).

    Une décision en échec ne fait jamais perdre les autres : elle devient « Bloquée par le contrôle ».
    """
    source, store, _ = bases_relances(chemins)
    chemins.boite_envoi.mkdir(parents=True, exist_ok=True)
    resultats: list[ResultatDecision] = []
    avertissements: list[str] = []
    try:
        for d in decisions:
            try:
                if not d.choix:  # statut « Décision enregistrée » posé à la main, sans passer par le Flow
                    resultats.append(ResultatDecision(
                        d.reference, BLOQUEE, "Décision absente : utilisez le bouton Décider.", None))
                    continue
                trouve = REFERENCE.fullmatch(d.reference)
                relance = store.get(int(trouve.group(1))) if trouve else None
                if relance is None:
                    avertissements.append(f"{d.reference} : introuvable dans agent-relances, décision ignorée. Lancez synchroniser pour reconstruire l'espace.")
                elif relance.status != ReminderStatus.TO_VALIDATE:
                    rattrape, message = _rattrapage(d, relance)
                    avertissements.append(message)
                    resultats.append(rattrape)
                else:
                    resultats.append(_appliquer_une(d, relance, source, store, chemins, aujourd_hui, avertissements))
            except Exception as exc:  # noqa: BLE001 — une décision en échec ne fait pas perdre les suivantes
                resultats.append(ResultatDecision(
                    d.reference, BLOQUEE, f"Erreur inattendue pendant l'application : {type(exc).__name__} : {exc}", None))
    finally:
        for base in (store._conn, source._conn):  # noqa: SLF001 — les deux connexions sont à nous
            base.close()
    return resultats, avertissements


def fiches_de_retour(resultats: list[ResultatDecision]) -> list[Fiche]:
    """Fiches partielles `Relance__c` ; elles ne passent pas par `propres()` : un None vide le champ."""
    fiches = []
    for r in resultats:
        champs: dict[str, object] = {"Statut__c": r.statut, "Raison_Controle__c": coupe(r.raison, TEXTE_MOYEN)}
        if r.report_jours is not None:
            champs["Report_Jours__c"] = r.report_jours
        if r.decision is not None:
            champs = {"Decision__c": r.decision, **champs}
        if r.statut == BLOQUEE:
            champs = {"Decision__c": None, **champs}  # la relance revient à l'humain
        fiches.append(Fiche("Relance__c", r.reference, champs))
    return fiches
