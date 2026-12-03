"""Ligne de commande : lecture des arguments et affichage, rien d'autre."""

import argparse
import os
import sys

from dotenv import load_dotenv

from agent_salesforce import espace
from agent_salesforce.config import DEPOT, Config
from agent_salesforce.crm import ORDRE_SUPPRESSION, ErreurCrm, SalesforceCrm
from agent_salesforce.espace import PRET, EspaceRefuse
from agent_salesforce.synchro import appliquer_decisions, synchroniser


def _parseur() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agent-salesforce", description="Pont entre les agents et Salesforce.")
    sous = p.add_subparsers(dest="commande", required=True)
    sous.add_parser("reinitialiser", help="remet l'espace de démo à zéro (sans toucher à Salesforce)")
    sous.add_parser("synchroniser",
                    help="remet l'espace de démo à zéro, rejoue la matinée et envoie les résultats dans Salesforce")
    sous.add_parser("appliquer-decisions",
                    help="applique dans l'espace de démo les décisions prises dans Salesforce (rien n'est envoyé)")
    n = sous.add_parser("nettoyer-salesforce", help="supprime les fiches créées par le pont dans Salesforce")
    n.add_argument("--oui", action="store_true", help="confirme la suppression")
    return p


def _api():
    if not (os.environ.get("ANTHROPIC_API_KEY") or "").strip():
        return None
    import anthropic
    return anthropic.Anthropic()


def _executer(args: argparse.Namespace, config: Config) -> int:
    if args.commande == "reinitialiser":
        espace.reinitialiser(config)
        print(f"Espace de démo remis à zéro : {config.espace}")
        return 0
    if args.commande == "synchroniser":
        rapport = synchroniser(config, SalesforceCrm.depuis_cli(config.alias_org), _api())
        print(rapport.texte())
        return 1 if rapport.erreurs else 0
    if args.commande == "appliquer-decisions":
        if not (config.espace / PRET).exists():
            raise EspaceRefuse("Lancez d'abord synchroniser.")
        rapport = appliquer_decisions(config, SalesforceCrm.depuis_cli(config.alias_org), _api())
        print(rapport.texte())
        return 1 if rapport.erreurs else 0
    if not args.oui:
        print("Je supprimerais toutes les fiches créées par le pont (celles qui ont un Id_Agent__c) sur "
              f"{', '.join(ORDRE_SUPPRESSION)} de l'organisation « {config.alias_org} ».\n"
              "Attention : supprimer un compte du pont supprime aussi en cascade les contacts, "
              "opportunités et demandes (Case) rattachés à ce compte, même créés à la main.\n"
              "Cela supprime aussi les décisions prises dans Salesforce (relances validées, bloquées, "
              "textes corrigés) : elles ne seront pas rejouées.\n"
              "Relancez avec --oui pour confirmer.")
        return 0
    for objet, nombre in SalesforceCrm.depuis_cli(config.alias_org).supprimer_fiches_du_pont().items():
        print(f"{objet} : {nombre} supprimée(s)")
    return 0


def main(argv: list[str] | None = None) -> int:
    load_dotenv(DEPOT / ".env", override=False)
    args = _parseur().parse_args(argv)
    try:
        return _executer(args, Config.depuis_env())
    except (ErreurCrm, ValueError, EspaceRefuse) as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
