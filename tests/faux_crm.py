"""Faux CRM en mémoire : mêmes règles de base que Salesforce, sans réseau."""

from agent_salesforce.crm import ORDRE_SUPPRESSION, Fiche, ResultatEnvoi

# Relation → objet pointé (Compte__r pointe vers Account).
RELATIONS = {"Account": "Account", "Contact": "Contact", "Compte__r": "Account"}


class FauxCrm:
    def __init__(self, refuser: set[str] | None = None):
        self.fiches: dict[tuple[str, str], dict] = {}
        self.refuser = set(refuser or ())
        self.appels = 0

    def _existe(self, objet: str, id_externe: str) -> bool:
        return (objet, id_externe) in self.fiches

    def _reference_manquante(self, fiche: Fiche) -> str | None:
        for relation, valeur in fiche.champs.items():
            if not (isinstance(valeur, dict) and "Id_Agent__c" in valeur):
                continue
            if relation == "WhatId":
                objet = valeur["objet"]
            elif relation in RELATIONS:
                objet = RELATIONS[relation]
            else:
                continue
            if not self._existe(objet, valeur["Id_Agent__c"]):
                return f"référence introuvable : {objet} {valeur['Id_Agent__c']}"
        return None

    def envoyer(self, fiche: Fiche) -> ResultatEnvoi:
        self.appels += 1
        if fiche.id_externe in self.refuser:
            return ResultatEnvoi(fiche.id_externe, ok=False, erreur="refusé par Salesforce (simulé)")
        manquante = self._reference_manquante(fiche)
        if manquante:
            return ResultatEnvoi(fiche.id_externe, ok=False, erreur=manquante)
        cle = (fiche.objet, fiche.id_externe)
        cree = cle not in self.fiches
        self.fiches[cle] = dict(fiche.champs)
        return ResultatEnvoi(fiche.id_externe, ok=True, cree=cree)

    def supprimer_fiches_du_pont(self) -> dict[str, int]:
        # Le pont ne possède que les fiches dont l'identifiant externe est renseigné.
        supprimees = dict.fromkeys(ORDRE_SUPPRESSION, 0)
        for cle in [c for c in self.fiches if c[1]]:
            del self.fiches[cle]
            supprimees[cle[0]] += 1
        return supprimees
