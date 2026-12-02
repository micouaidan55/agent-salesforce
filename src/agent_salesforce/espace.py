"""Espace de démo : boîte, bases et pièces jointes recopiées à l'identique depuis l'instantané figé."""

import shutil
from dataclasses import dataclass
from pathlib import Path

from agent_salesforce.config import Config

MARQUEUR = ".espace_demo"  # posé à la création : seul un dossier qui le porte peut être effacé
PRET = ".espace_pret"  # posé en dernier : un espace sans lui est incomplet et sera refait


class EspaceRefuse(Exception):
    """Le dossier de l'espace de démo existe mais n'en est pas un : on refuse de l'effacer."""


@dataclass(frozen=True)
class Chemins:
    boite: Path
    base_factures: Path
    base_relances: Path
    pieces_jointes: Path
    boite_envoi: Path


def chemins(config: Config) -> Chemins:
    e = config.espace
    return Chemins(boite=e / "boite", base_factures=e / "factures.db", base_relances=e / "relances.db",
                   pieces_jointes=e / "pieces_jointes",
                   boite_envoi=e / "boite_envoi")


def reinitialiser(config: Config) -> Chemins:
    c = chemins(config)
    e = config.espace
    if e.exists():
        if not (e / MARQUEUR).exists() and any(e.iterdir()):
            raise EspaceRefuse(f"{e} n'est pas un espace de démo (témoin {MARQUEUR} absent) : je ne l'efface pas. "
                               "Choisis un dossier vide ou dédié avec SF_ESPACE.")
        shutil.rmtree(e)
    e.mkdir(parents=True)
    (e / MARQUEUR).write_text("Espace de démo d'agent-salesforce : recréé depuis l'instantané figé.\n")
    shutil.copytree(config.instantane / "boite", c.boite)
    shutil.copy(config.instantane / "factures.db", c.base_factures)
    shutil.copy(config.instantane / "relances.db", c.base_relances)
    c.pieces_jointes.mkdir()
    c.boite_envoi.mkdir()
    (e / PRET).write_text("ok\n")
    return c


def assurer(config: Config) -> Chemins:
    if not (config.espace / PRET).exists():
        return reinitialiser(config)
    return chemins(config)
