"""Limites de longueur des champs Salesforce et coupe des textes trop longs."""

TEXTE_COURT = 255
TEXTE_MOYEN = 4000
TEXTE_LONG = 32768


def coupe(texte: str | None, limite: int) -> str | None:
    """Coupe `texte` à `limite` caractères au plus, en terminant par « … »."""
    if texte is None or len(texte) <= limite:
        return texte
    return texte[: limite - 1] + "…"
