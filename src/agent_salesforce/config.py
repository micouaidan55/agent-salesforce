"""Configuration du pont : constantes de la démo et variables d'environnement."""

import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ENTREPRISE = "Atelier Lumière SAS"
DOMAINE = "atelier-lumiere.fr"
DATE_DEMO = date(2026, 10, 15)

DEPOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Config:
    espace: Path
    date: date
    alias_org: str
    instantane: Path

    @classmethod
    def depuis_env(cls) -> "Config":
        return cls(
            espace=Path(os.environ.get("SF_ESPACE") or DEPOT / "espace_demo"),
            date=date.fromisoformat(os.environ.get("SF_DATE") or DATE_DEMO.isoformat()),
            alias_org=os.environ.get("SF_ALIAS") or "atelier-lumiere",
            instantane=DEPOT / "demo" / "instantane",
        )


# -- secrets : lus à la demande (jamais au chargement du module), jamais affichés --------------


def cle_pont() -> str | None:
    """`PONT_CLE`, la clé que Salesforce envoie dans l'en-tête X-Cle-Pont ; None si absente ou vide."""
    return (os.environ.get("PONT_CLE") or "").strip() or None


@dataclass(frozen=True)
class IdentifiantsSalesforce:
    """Application cliente externe (flux client credentials). Le secret n'apparaît jamais dans un repr."""
    domaine: str | None
    client_id: str
    client_secret: str = field(repr=False)


def identifiants_salesforce() -> IdentifiantsSalesforce | None:
    """`SF_DOMAINE`, `SF_CLIENT_ID`, `SF_CLIENT_SECRET` ; None sans `SF_CLIENT_ID` (on garde alors `sf`)."""
    client_id = (os.environ.get("SF_CLIENT_ID") or "").strip()
    if not client_id:
        return None
    return IdentifiantsSalesforce(
        domaine=(os.environ.get("SF_DOMAINE") or "").strip() or None,
        client_id=client_id,
        client_secret=(os.environ.get("SF_CLIENT_SECRET") or "").strip(),
    )
