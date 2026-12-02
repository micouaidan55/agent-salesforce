"""Décisions prises dans Salesforce : lues, appliquées par agent-relances (qui recontrôle tout), renvoyées en fiches."""

import re
from dataclasses import dataclass
from datetime import date

from agent_relances.models import ReminderStatus
from agent_relances.prepare import validate_reminder

from agent_salesforce.correspondance.relances import BLOQUEE, DECISION_ENREGISTREE
from agent_salesforce.crm import EtatRelance, Fiche
from agent_salesforce.espace import Chemins
from agent_salesforce.sources import bases_relances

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


def decisions_a_appliquer(etats: list[EtatRelance]) -> list[Decision]:
    """Seules les décisions que le Flow vient d'enregistrer : une relance déjà traitée n'est jamais rejouée."""
    decisions = []
    for e in etats:
        if not e.decision or e.statut != DECISION_ENREGISTREE:
            continue
        jours = e.report_jours if e.report_jours else REPORT_PAR_DEFAUT
        decisions.append(Decision(
            reference=e.id_externe, choix=e.decision, report_jours=max(1, min(jours, REPORT_MAXIMUM)),
            raison=e.raison_annulation, objet=e.objet or "", texte=e.texte or "",
        ))
    return decisions


def appliquer(decisions: list[Decision], chemins: Chemins, aujourd_hui: date) -> tuple[list[ResultatDecision], list[str]]:
    """Applique chaque décision dans l'espace ; agent-relances garde le dernier mot (contrôle du brouillon)."""
    source, store, _ = bases_relances(chemins)
    chemins.boite_envoi.mkdir(parents=True, exist_ok=True)
    resultats: list[ResultatDecision] = []
    avertissements: list[str] = []
    for d in decisions:
        trouve = REFERENCE.fullmatch(d.reference)
        relance = store.get(int(trouve.group(1))) if trouve else None
        if relance is None or relance.status != ReminderStatus.TO_VALIDATE:
            avertissements.append(f"{d.reference} : introuvable ou déjà traitée dans agent-relances, décision ignorée")
            continue
        numero = relance.id
        if d.choix == "Approuver":
            verdict = validate_reminder(store, source, numero, d.objet, d.texte, chemins.boite_envoi, aujourd_hui)
            raison = "\n".join(verdict.problems)
            if verdict.ok:
                eml = store.get(numero).eml_path
                resultats.append(ResultatDecision(d.reference, "Validée", None, eml))
            elif verdict.cancelled:
                resultats.append(ResultatDecision(d.reference, "Annulée", raison, None))
            else:
                resultats.append(ResultatDecision(d.reference, BLOQUEE, raison, None))
        elif d.choix == "Reporter":
            store.postpone(numero, d.report_jours, aujourd_hui)
            resultats.append(ResultatDecision(d.reference, "Reportée", None, None))
        elif d.choix == "Annuler":
            store.cancel(numero, aujourd_hui)
            store.log(numero, "annulee", {"raison": d.raison})
            resultats.append(ResultatDecision(d.reference, "Annulée", None, None))
        else:
            avertissements.append(f"{d.reference} : décision « {d.choix} » inconnue, ignorée")
    return resultats, avertissements


def fiches_de_retour(resultats: list[ResultatDecision]) -> list[Fiche]:
    """Fiches partielles `Relance__c` ; elles ne passent pas par `propres()` : un None vide le champ."""
    fiches = []
    for r in resultats:
        champs: dict[str, object] = {"Statut__c": r.statut, "Raison_Controle__c": r.raison}
        if r.statut == BLOQUEE:
            champs = {"Decision__c": None, **champs}  # la relance revient à l'humain
        fiches.append(Fiche("Relance__c", r.reference, champs))
    return fiches
