"""Limites de longueur des champs Salesforce et coupe des textes trop longs."""

TEXTE_COURT = 255
TEXTE_MOYEN = 4000
TEXTE_LONG = 32768  # champs sur mesure (Brouillon_Reponse__c, Texte__c)
# Description des objets standard (Case, Lead, Opportunity, Task) : 32 000, pas 32 768.
DESCRIPTION_STANDARD = 32000
# Case.SuppliedName, Case.SuppliedEmail, Lead.Email, Contact.Email.
NOM_OU_ADRESSE = 80


def coupe(texte: str | None, limite: int) -> str | None:
    """Coupe `texte` à `limite` caractères au plus, en terminant par « … »."""
    if texte is None or len(texte) <= limite:
        return texte
    return texte[: limite - 1] + "…"


def adresse_bornee(adresse: str) -> str | None:
    """Adresse email telle quelle si elle tient dans 80 caractères ; sinon rien (coupée, elle serait invalide)."""
    return adresse if len(adresse) <= NOM_OU_ADRESSE else None


def propres(champs: dict) -> dict:
    """Retire les valeurs vides : on n'envoie jamais de chaîne vide ni de None."""
    return {cle: valeur for cle, valeur in champs.items() if valeur not in (None, "")}
