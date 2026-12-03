"""Faux CRM en mémoire : mêmes règles de base que Salesforce, sans réseau."""

from agent_salesforce.crm import ORDRE_SUPPRESSION, EtatRelance, EtatReponse, Fiche, ResultatEnvoi

# Relation → objet pointé (Compte__r pointe vers Account).
RELATIONS = {"Account": "Account", "Contact": "Contact", "Compte__r": "Account", "Relance__r": "Relance__c"}


class FauxCrm:
    def __init__(self, refuser: set[str] | None = None):
        self.fiches: dict[tuple[str, str], dict] = {}
        self.refuser = set(refuser or ())
        self.appels = 0
        self.envoyes: list[Fiche] = []
        self.mises_a_jour: list[tuple[str, str, dict]] = []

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
        regles = {"Relance__c": self._regles_relance, "Reponse_Client__c": self._regles_reponse}.get(fiche.objet)
        refus = regles(cle, fiche) if regles else None
        if refus:
            return ResultatEnvoi(fiche.id_externe, ok=False, erreur=refus)
        self.envoyes.append(fiche)
        # Comme un upsert Salesforce : les champs envoyés sont fusionnés, une valeur None vide le champ.
        self.fiches.setdefault(cle, {}).update(fiche.champs)
        return ResultatEnvoi(fiche.id_externe, ok=True, cree=cree)

    def _regles_relance(self, cle, fiche: Fiche) -> str | None:
        """Les deux règles de validation de Relance__c, sur les valeurs fusionnées comme dans Salesforce."""
        avant = self.fiches.get(cle)
        apres = {**(avant or {}), **fiche.champs}
        if avant is not None and apres.get("Statut__c") == "Validée" and avant.get("Statut__c") != "Validée" \
                and apres.get("Decision__c") != "Approuver":
            return "FIELD_CUSTOM_VALIDATION_EXCEPTION : Validee_Seulement_Si_Approuvee"
        if apres.get("Decision__c") == "Annuler" and not apres.get("Raison_Annulation__c"):
            return "FIELD_CUSTOM_VALIDATION_EXCEPTION : Raison_Si_Annulation"
        return None

    def _regles_reponse(self, cle, fiche: Fiche) -> str | None:
        """Les trois règles de validation de Reponse_Client__c, sur les valeurs fusionnées comme dans Salesforce."""
        avant = self.fiches.get(cle)
        apres = {**(avant or {}), **fiche.champs}
        if apres.get("Suspecte__c") and apres.get("Decision__c"):
            return "FIELD_CUSTOM_VALIDATION_EXCEPTION : Pas_De_Decision_Si_Suspecte"
        if avant is not None and apres.get("Statut__c") == "Appliquée" and avant.get("Statut__c") != "Appliquée" \
                and not apres.get("Decision__c"):
            return "FIELD_CUSTOM_VALIDATION_EXCEPTION : Appliquee_Seulement_Si_Decidee"
        if (apres.get("Mensualites__c") or 0) > 4 and not apres.get("Motif_Derogation__c"):
            return "FIELD_CUSTOM_VALIDATION_EXCEPTION : Motif_Si_Derogation"
        return None

    def reponses_du_pont(self) -> list[EtatReponse]:
        self.appels += 1
        return [
            EtatReponse(
                id_externe=cle[1], statut=c.get("Statut__c") or "", decision=c.get("Decision__c"),
                mensualites=c.get("Mensualites__c"), motif_derogation=c.get("Motif_Derogation__c"),
                raison_controle=c.get("Raison_Controle__c"),
            )
            for cle, c in self.fiches.items() if cle[0] == "Reponse_Client__c" and cle[1]
        ]

    def relances_du_pont(self) -> list[EtatRelance]:
        self.appels += 1
        return [
            EtatRelance(
                id_externe=cle[1], statut=c.get("Statut__c") or "", decision=c.get("Decision__c"),
                report_jours=c.get("Report_Jours__c"), raison_annulation=c.get("Raison_Annulation__c"),
                objet=c.get("Objet__c"), texte=c.get("Texte__c"),
                raison_controle=c.get("Raison_Controle__c"),
            )
            for cle, c in self.fiches.items() if cle[0] == "Relance__c" and cle[1]
        ]

    def mettre_a_jour(self, objet: str, id_sf: str, champs: dict) -> ResultatEnvoi:
        self.appels += 1
        if id_sf in self.refuser:
            return ResultatEnvoi(id_sf, ok=False, erreur="refusé par Salesforce (simulé)")
        self.mises_a_jour.append((objet, id_sf, dict(champs)))
        return ResultatEnvoi(id_sf, ok=True)

    def supprimer_fiches_du_pont(self) -> dict[str, int]:
        # Le pont ne possède que les fiches dont l'identifiant externe est renseigné.
        supprimees = dict.fromkeys(ORDRE_SUPPRESSION, 0)
        for cle in [c for c in self.fiches if c[1]]:
            del self.fiches[cle]
            supprimees[cle[0]] += 1
        return supprimees
