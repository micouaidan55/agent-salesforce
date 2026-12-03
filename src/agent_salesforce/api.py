"""API HTTP du pont : Salesforce dépose une demande, le pont répond 202 tout de suite et travaille ensuite.

Lancement : `uv run uvicorn agent_salesforce.api:app`. Aucune variable n'est lue au chargement du module :
`PONT_CLE` est relue à chaque demande, les identifiants Salesforce à chaque travail.
Un seul travail à la fois n'est garanti que dans un processus : uvicorn doit tourner avec un seul worker.
"""

import hmac
import json
import os
from collections.abc import Callable
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from agent_salesforce import taches
from agent_salesforce.cli import _api
from agent_salesforce.config import DEPOT, Config, cle_pont, identifiants_salesforce
from agent_salesforce.crm import crm_depuis_env
from agent_salesforce.taches import ACTIONS, AVEC_COMPTE, MOTIF_DEMANDE, Demande, FilDeTravail, compte_valide

ENTETE_CLE = "X-Cle-Pont"
# Variables dont /sante dit seulement si elles sont présentes (jamais leur valeur).
VARIABLES_SANTE = ("PONT_CLE", "SF_DOMAINE", "SF_CLIENT_ID", "SF_CLIENT_SECRET", "ANTHROPIC_API_KEY")


def _refus(code: int, detail) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=code)


def _cle_correcte(recue: str | None, attendue: str) -> bool:
    # Comparaison en temps constant, sur des octets (une clé reçue non ASCII ne fait pas lever compare_digest).
    # Les espaces autour sont retirés des deux côtés, comme pour PONT_CLE.
    return recue is not None and hmac.compare_digest(recue.strip().encode("utf-8"), attendue.encode("utf-8"))


def _pont_mal_configure() -> bool:
    """Mode Render (`SF_CLIENT_ID` défini) sans `SF_DOMAINE` ou `SF_CLIENT_SECRET` : aucun travail ne pourrait
    se connecter à Salesforce, et la demande resterait « En attente » ; mieux vaut un 503 qu'Apex enregistre."""
    identifiants = identifiants_salesforce()
    return identifiants is not None and not (identifiants.domaine and identifiants.client_secret)


def _demande(corps: object) -> tuple[Demande | None, list[str]]:
    """Le corps validé, ou la liste des problèmes (aucun ne recopie la valeur reçue)."""
    if not isinstance(corps, dict):
        return None, ["Le corps doit être un objet JSON."]
    problemes = []
    demande_id, action, compte = corps.get("demande_id"), corps.get("action"), corps.get("compte")
    if not (isinstance(demande_id, str) and MOTIF_DEMANDE.fullmatch(demande_id)):
        problemes.append("demande_id : identifiant Salesforce de 15 ou 18 caractères attendu.")
    if action not in ACTIONS:
        problemes.append(f"action : une de {', '.join(ACTIONS)}.")
    if compte is not None and not compte_valide(compte):
        problemes.append("compte : client:<clé> attendu.")
    elif compte is None and action in AVEC_COMPTE:
        problemes.append("compte : obligatoire pour cette action.")
    if problemes:
        return None, problemes
    return Demande(demande_id, action, compte), []


def creer_app(config: Config, fabrique_crm: Callable = crm_depuis_env, fabrique_api: Callable = _api,
              demarrer_fil: bool = True) -> FastAPI:
    fil = FilDeTravail(config, fabrique_crm, fabrique_api)

    @asynccontextmanager
    async def cycle(app: FastAPI):
        if demarrer_fil:
            load_dotenv(DEPOT / ".env", override=False)  # en local seulement : sur Render, pas de fichier
            fil.demarrer()
        yield

    app = FastAPI(title="Pont des agents", lifespan=cycle, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.fil = fil

    @app.get("/sante")
    def sante():
        # Des booléens seulement : aucune valeur, même partielle, ne sort d'ici.
        return {"ok": True, "variables": {nom: bool((os.environ.get(nom) or "").strip()) for nom in VARIABLES_SANTE}}

    @app.post("/taches")
    async def deposer(request: Request):
        attendue = cle_pont()
        if attendue is None:
            return _refus(503, "Pont non configuré.")
        if not _cle_correcte(request.headers.get(ENTETE_CLE), attendue):
            return _refus(401, "Clé absente ou invalide.")
        if _pont_mal_configure():
            return _refus(503, "Pont mal configuré.")
        try:
            corps = json.loads(await request.body())
        except (ValueError, UnicodeDecodeError):
            return _refus(422, ["Le corps doit être un objet JSON."])
        demande, problemes = _demande(corps)
        if demande is None:
            return _refus(422, problemes)
        if not fil.soumettre(demande):
            return JSONResponse({"acceptee": False, "detail": "Demande déjà reçue."}, status_code=202)
        return JSONResponse({"acceptee": True}, status_code=202)

    return app


app = creer_app(Config.depuis_env())

__all__ = ["app", "creer_app", "taches"]
