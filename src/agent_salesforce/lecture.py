"""Lecture seule du CRM pour serveur-mcp-pme : comptes, impayés, demandes en cours.

Toutes les requêtes sont `WITH USER_MODE` : Salesforce applique les droits de l'utilisateur connecté.
"""

import re

from agent_salesforce.crm import _echappe

TEXTE_MIN, TEXTE_MAX = 2, 80
# Les identifiants ressemblent à « client:hotel des canuts » : tout caractère imprimable, échappé dans la requête.
ID_AGENT = re.compile(r"^[^\x00-\x1f\x7f]{1,120}$")


def _echappe_like(texte: str) -> str:
    return _echappe(texte).replace("%", "\\%").replace("_", "\\_")


def _id_agent(valeur: str) -> str:
    if not isinstance(valeur, str) or not ID_AGENT.fullmatch(valeur):
        raise ValueError("Identifiant de compte invalide : utilisez celui rendu par chercher_compte.")
    return _echappe(valeur)


def _lignes(sf, soql: str) -> list[dict]:
    return [{k: v for k, v in r.items() if k != "attributes"} for r in sf.query_all(soql)["records"]]


def chercher_comptes(sf, texte: str, limite: int = 5) -> list[dict]:
    texte = " ".join(texte.split()) if isinstance(texte, str) else ""
    if not TEXTE_MIN <= len(texte) <= TEXTE_MAX:
        raise ValueError(f"Le texte cherché doit faire de {TEXTE_MIN} à {TEXTE_MAX} caractères.")
    limite = max(1, min(int(limite), 20))
    comptes = _lignes(
        sf, "SELECT Id_Agent__c, Name FROM Account "
            f"WHERE Id_Agent__c != null AND Name LIKE '%{_echappe_like(texte)}%' "
            f"WITH USER_MODE ORDER BY Name LIMIT {limite}")
    ids = [c["Id_Agent__c"] for c in comptes]
    impayes: dict[str, int] = {}
    if ids:
        liste = ", ".join(f"'{_echappe(i)}'" for i in ids)
        for f in _lignes(
                sf, "SELECT Compte__r.Id_Agent__c FROM Facture__c "
                    f"WHERE Statut_Paiement__c != 'Payée' AND Compte__r.Id_Agent__c IN ({liste}) WITH USER_MODE"):
            ref = (f.get("Compte__r") or {}).get("Id_Agent__c")
            impayes[ref] = impayes.get(ref, 0) + 1
    return [{"Name": c["Name"], "Id_Agent__c": c["Id_Agent__c"], "impayes": impayes.get(c["Id_Agent__c"], 0)}
            for c in comptes]


def impayes(sf, id_agent: str) -> list[dict]:
    return _lignes(
        sf, "SELECT Name, Montant_TTC__c, Echeance__c, Anomalies__c FROM Facture__c "
            f"WHERE Compte__r.Id_Agent__c = '{_id_agent(id_agent)}' AND Statut_Paiement__c != 'Payée' "
            "WITH USER_MODE ORDER BY Echeance__c LIMIT 50")


def demandes(sf, id_agent: str) -> dict:
    ident = _id_agent(id_agent)
    return {
        "cases": _lignes(
            sf, f"SELECT Subject, Status FROM Case WHERE Account.Id_Agent__c = '{ident}' AND IsClosed = false "
                "WITH USER_MODE ORDER BY CreatedDate DESC LIMIT 20"),
        "relances": _lignes(
            sf, f"SELECT Name, Statut__c, Montant_Total__c FROM Relance__c WHERE Compte__r.Id_Agent__c = '{ident}' "
                "AND Statut__c != 'Validée' WITH USER_MODE ORDER BY CreatedDate DESC LIMIT 20"),
        "reponses": _lignes(
            sf, "SELECT Name, Statut__c, Intention__c, Action_Proposee__c FROM Reponse_Client__c "
                f"WHERE Compte__r.Id_Agent__c = '{ident}' AND Statut__c = 'À décider' "
                "WITH USER_MODE ORDER BY CreatedDate DESC LIMIT 20"),
    }
