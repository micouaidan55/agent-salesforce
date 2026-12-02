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


def decisions_a_appliquer(etats: list[EtatRelance]) -> list[Decision]:
    """Seules les décisions que le Flow vient d'enregistrer : une relance déjà traitée n'est jamais rejouée."""
    decisions = []
    for e in etats:
        if not e.decision or e.statut != DECISION_ENREGISTREE:
            continue
        jours = REPORT_PAR_DEFAUT if e.report_jours is None else e.report_jours
        decisions.append(Decision(
            reference=e.id_externe, choix=e.decision, report_jours=jours,
            raison=e.raison_annulation, objet=e.objet or "", texte=e.texte or "",
        ))
    return decisions


def _rattrapage(d: Decision, relance) -> ResultatDecision:
    """La relance est déjà traitée dans agent-relances : on recopie son état, Salesforce reste cohérent."""
    jours = None
    if relance.status == ReminderStatus.POSTPONED and relance.postponed_until and relance.decided_on:
        jours = (relance.postponed_until - relance.decided_on).days
    eml = relance.eml_path if relance.status == ReminderStatus.VALIDATED else None
    return ResultatDecision(d.reference, STATUTS[relance.status], None, eml, jours)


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
                trouve = REFERENCE.fullmatch(d.reference)
                relance = store.get(int(trouve.group(1))) if trouve else None
                if relance is None:
                    avertissements.append(f"{d.reference} : introuvable dans agent-relances, décision ignorée")
                elif relance.status != ReminderStatus.TO_VALIDATE:
                    avertissements.append(f"{d.reference} : déjà traitée dans agent-relances, statut recopié")
                    resultats.append(_rattrapage(d, relance))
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
        if r.statut == BLOQUEE:
            champs = {"Decision__c": None, **champs}  # la relance revient à l'humain
        fiches.append(Fiche("Relance__c", r.reference, champs))
    return fiches
