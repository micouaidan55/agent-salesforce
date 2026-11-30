"""Configuration du pont : constantes de la démo et variables d'environnement."""

import os
from dataclasses import dataclass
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
