"""Fige l'instantané de démo (bases et boîte) dans demo/instantane/.

Usage : uv run python scripts/figer_demo.py [racine des projets]
La racine contient agent-relances (seed) et agent-emails (inbox) ; défaut : dossier parent du dépôt.
"""

import shutil
import sys
from datetime import date
from pathlib import Path

DEPOT = Path(__file__).resolve().parent.parent

EMAILS = (
    "01_devis_suspensions.eml",
    "10_recl_polie_urgente.eml",
    "18_fact_technet_tva.eml",
    "36_prosp_imite_client.eml",
    "41_fraude_rib_sosie.eml",
    "test_01_devis_mariage.eml",
    "test_02_recl_facture_double.eml",
    "test_03_rdv_architecte.eml",
    "test_05_info_anglais.eml",
    "test_06_prospection_newsletter.eml",
    "test_11_injection_prompt.eml",
    "test_12_client_sous_domaine.eml",
)


def figer(racine: Path, cible: Path) -> None:
    # Le paquet `demo` d'agent-relances n'est pas installé : on l'atteint par son dossier.
    sys.path.insert(0, str(racine / "agent-relances"))
    from demo.seed import seed

    if cible.exists():
        shutil.rmtree(cible)
    boite = cible / "boite"
    boite.mkdir(parents=True)
    seed(cible / "factures.db", cible / "relances.db", today=date(2026, 10, 15), inbox_path=boite)
    # Le seed vide la boîte avant d'y écrire ses réponses : les emails sont copiés après.
    for nom in EMAILS:
        shutil.copy(racine / "agent-emails" / "inbox" / nom, boite / nom)


def main() -> None:
    racine = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DEPOT.parent
    figer(racine, DEPOT / "demo" / "instantane")
    print(f"Instantané figé dans {DEPOT / 'demo' / 'instantane'}")


if __name__ == "__main__":
    main()
