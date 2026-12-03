"""Décisions prises dans Salesforce sur les réponses des clients : appliquées par agent-relances, qui recontrôle tout."""

from dataclasses import dataclass
from datetime import date

from agent_relances.models import PlanStatus, ReplyStatus
from agent_relances.replies.process import confirm_reply, dismiss_reply, record_agreement

from agent_salesforce.config import ENTREPRISE
from agent_salesforce.correspondance.relances import BLOQUEE, DECISION_ENREGISTREE, STATUTS_REPONSE
from agent_salesforce.crm import EtatReponse, Fiche
from agent_salesforce.espace import Chemins
from agent_salesforce.sources import bases_relances
from agent_salesforce.textes import TEXTE_MOYEN, coupe

CONFIRMER = "Confirmer"
ECARTER = "Écarter"
ACCORD = "Accord par téléphone"
APPLIQUEE = STATUTS_REPONSE[ReplyStatus.APPLIED]
ECARTEE = STATUTS_REPONSE[ReplyStatus.DISMISSED]
PREFIXE = "reponse:"


@dataclass(frozen=True)
class DecisionReponse:
    reference: str  # Id_Agent__c : « reponse:<message_id> »
    choix: str  # « Confirmer », « Écarter » ou « Accord par téléphone »
    mensualites: int | None
    motif: str | None


@dataclass(frozen=True)
class ResultatReponse:
    reference: str
    statut: str  # libellé Salesforce final
    raison: str | None
    rattrape: bool = False  # la réponse était déjà traitée : la décision n'a pas été appliquée
    decision: str | None = None  # imposée au retour


def _decision(e: EtatReponse, choix: str) -> DecisionReponse:
    return DecisionReponse(e.id_externe, choix, e.mensualites, e.motif_derogation)


def decisions_reponses_a_appliquer(etats: list[EtatReponse]) -> list[DecisionReponse]:
    """Seules les décisions que le Flow vient d'enregistrer : une réponse déjà traitée n'est jamais rejouée."""
    return [_decision(e, e.decision or "") for e in etats if e.statut == DECISION_ENREGISTREE]


def decisions_reponses_a_reappliquer(etats: list[EtatReponse]) -> list[DecisionReponse]:
    """Après la remise à zéro de l'espace : tout ce que Salesforce a déjà tranché est rejoué dans agent-relances.

    L'accord par téléphone n'est proposé que sur une réponse déjà confirmée (échéancier proposé) : dans un espace
    neuf, l'échéancier n'existe plus, la confirmation est donc rejouée d'abord, puis l'accord.
    """
    decisions = []
    for e in etats:
        if e.statut == DECISION_ENREGISTREE and e.decision == ACCORD:
            decisions += [_decision(e, CONFIRMER), _decision(e, ACCORD)]
        elif e.statut == DECISION_ENREGISTREE:
            decisions.append(_decision(e, e.decision or ""))
    for e in etats:
        if e.statut == APPLIQUEE and e.decision == ACCORD:
            decisions += [_decision(e, CONFIRMER), _decision(e, ACCORD)]
        elif e.statut == APPLIQUEE:
            decisions.append(_decision(e, CONFIRMER))
        elif e.statut == ECARTEE:
            decisions.append(_decision(e, ECARTER))
    return decisions


ATTENDUS = {ReplyStatus.APPLIED: CONFIRMER, ReplyStatus.DISMISSED: ECARTER}


def _rattrapage(d: DecisionReponse, reponse: dict) -> tuple[ResultatReponse, str]:
    """La réponse n'est plus « à traiter » dans agent-relances : on recopie son statut (la vérité), avec l'avertissement."""
    statut = STATUTS_REPONSE[reponse["status"]]
    raison = None
    message = f"{d.reference} : déjà traitée dans agent-relances, statut recopié"
    if ATTENDUS.get(reponse["status"]) != d.choix:
        raison = (f"Déjà « {statut} » dans agent-relances avant votre décision « {d.choix} » : "
                  "elle n'a pas pu être appliquée.")
        message = f"{d.reference} : {raison}"
    # Le choix n'est jamais vide ici : Decision__c reste celle de l'humain, la règle Appliquee_Seulement_Si_Decidee
    # (qui ne refuse qu'une décision vide) l'accepte ; la raison explique l'écart.
    return ResultatReponse(d.reference, statut, raison, True), message


def _accord_rattrape(d: DecisionReponse, plan, erreurs: list[str]) -> tuple[ResultatReponse, str]:
    """Accord refusé sur une réponse déjà confirmée (double accord, échéancier déjà actif ou annulé) : elle reste
    « Appliquée », sinon le prochain rejeu perdrait la confirmation et l'échéancier. La décision dit ce qui est vrai."""
    actif = plan is not None and plan.status == PlanStatus.ACTIVE
    raison = "\n".join(erreurs)
    resultat = ResultatReponse(d.reference, APPLIQUEE, raison, True, ACCORD if actif else CONFIRMER)
    return resultat, f"{d.reference} : accord non appliqué, réponse déjà confirmée ({raison})"


def _bloquee(d: DecisionReponse, erreurs: list[str]) -> ResultatReponse:
    return ResultatReponse(d.reference, BLOQUEE, "\n".join(erreurs))


def _appliquer_une(d: DecisionReponse, reponse: dict, source, store, recovery, chemins: Chemins, aujourd_hui: date,
                   api, avertissements: list[str]) -> ResultatReponse:
    if d.choix in (CONFIRMER, ECARTER) and reponse["status"] != ReplyStatus.TO_REVIEW:
        resultat, message = _rattrapage(d, reponse)
        avertissements.append(message)
        return resultat
    if d.choix == CONFIRMER:
        erreurs = confirm_reply(reponse["id"], store, recovery, source, chemins.boite_envoi, api, ENTREPRISE,
                                aujourd_hui, installments=d.mensualites, exception_reason=d.motif)
        return _bloquee(d, erreurs) if erreurs else ResultatReponse(d.reference, APPLIQUEE, None)
    if d.choix == ECARTER:
        if dismiss_reply(reponse["id"], recovery, aujourd_hui):
            return ResultatReponse(d.reference, ECARTEE, None)
        resultat, message = _rattrapage(d, recovery.get_reply(reponse["id"]))
        avertissements.append(message)
        return resultat
    if d.choix == ACCORD:
        plan = recovery.open_plan_for(reponse["client_key"]) if reponse["client_key"] else None
        if plan is None:
            erreurs = ["Aucun échéancier proposé à activer pour ce client."]
        else:
            erreurs = record_agreement(plan.id, store, recovery, source, chemins.boite_envoi, api, ENTREPRISE,
                                       aujourd_hui)
        if not erreurs:
            return ResultatReponse(d.reference, APPLIQUEE, None, decision=ACCORD)
        if reponse["status"] == ReplyStatus.APPLIED:
            resultat, message = _accord_rattrape(d, plan, erreurs)
            avertissements.append(message)
            return resultat
        return _bloquee(d, erreurs)
    return _bloquee(d, ["Décision absente : utilisez le bouton Décider."])


def appliquer_reponses(decisions: list[DecisionReponse], chemins: Chemins, aujourd_hui: date,
                       api) -> tuple[list[ResultatReponse], list[str]]:
    """Applique chaque décision dans l'espace ; agent-relances garde le dernier mot (règles, fraude, échéancier).

    Une décision en échec ne fait jamais perdre les autres : elle devient « Bloquée par le contrôle ».
    """
    source, store, recovery = bases_relances(chemins)
    chemins.boite_envoi.mkdir(parents=True, exist_ok=True)
    resultats: list[ResultatReponse] = []
    avertissements: list[str] = []
    try:
        for d in decisions:
            try:
                message_id = d.reference.removeprefix(PREFIXE)
                reponse = next((r for r in recovery.list_replies() if r["message_id"] == message_id), None)
                if reponse is None:
                    avertissements.append(f"{d.reference} : introuvable dans agent-relances, décision ignorée")
                elif reponse["suspicious"]:
                    resultats.append(_bloquee(d, ["Réponse suspecte : jamais confirmée automatiquement."]))
                else:
                    resultats.append(_appliquer_une(d, reponse, source, store, recovery, chemins, aujourd_hui, api,
                                                    avertissements))
            except Exception as exc:  # noqa: BLE001 — une décision en échec ne fait pas perdre les suivantes
                resultats.append(_bloquee(d, [f"Erreur inattendue pendant l'application : {type(exc).__name__} : {exc}"]))
    finally:
        for base in (store._conn, source._conn):  # noqa: SLF001 — les deux connexions sont à nous
            base.close()
    return resultats, avertissements


def fiches_de_retour_reponses(resultats: list[ResultatReponse]) -> list[Fiche]:
    """Fiches partielles `Reponse_Client__c`, une par réponse (les résultats suivants l'emportent) ; un None vide le champ."""
    par_reference: dict[str, dict[str, object]] = {}
    for r in resultats:
        champs: dict[str, object] = {"Statut__c": r.statut, "Raison_Controle__c": coupe(r.raison, TEXTE_MOYEN)}
        if r.decision is not None:
            champs = {"Decision__c": r.decision, **champs}
        if r.statut == BLOQUEE:
            champs = {"Decision__c": None, **champs}  # la réponse revient à l'humain
        par_reference[r.reference] = {**par_reference.get(r.reference, {}), **champs}
    return [Fiche("Reponse_Client__c", reference, champs) for reference, champs in par_reference.items()]
