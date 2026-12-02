"""Lecture des trois agents dans l'espace de démo : clients, factures émises, tri de la boîte, relances, réponses."""

from datetime import date, datetime, time
from pathlib import Path

from agent_emails.models import Email, EmailResult, EmailStatus
from agent_emails.parsing import parse_eml
from agent_emails.pipeline.fraud import KnownSenders
from agent_emails.pipeline.runner import Pipeline, PipelineConfig
from agent_factures.agent.loop import InvoiceAgent
from agent_factures.extraction.models import Direction
from agent_factures.storage.db import connect as connecter_factures
from agent_factures.storage.repository import InvoiceRepository, StoredInvoice
from agent_relances.models import Client
from agent_relances.prepare import prepare_today
from agent_relances.replies.process import process_replies
from agent_relances.sources import InvoiceSource
from agent_relances.storage.db import connect as connecter_relances
from agent_relances.storage.recovery import RecoveryStore
from agent_relances.storage.repository import ReminderStore, StoredReminder

from agent_salesforce.config import DOMAINE, ENTREPRISE
from agent_salesforce.espace import Chemins

DOMAINES_CONNUS = ("hotel-canuts.fr", "bureauplus.fr", "imprimerie-dupont.fr", "transports-martin.fr")


def bases_relances(c: Chemins):
    conn = connecter_relances(str(c.base_relances))
    return InvoiceSource.open_readonly(c.base_factures), ReminderStore(conn), RecoveryStore(conn)


_bases_relances = bases_relances  # ancien nom, gardé


def lire_clients(c: Chemins) -> list[Client]:
    _, store, _ = bases_relances(c)
    return store.list_clients()


def lire_factures_emises(c: Chemins) -> list[StoredInvoice]:
    repo = InvoiceRepository(connecter_factures(str(c.base_factures)))
    return [f for f in repo.list_all() if f.invoice.direction == Direction.ISSUED]


def _pipeline(api, c: Chemins, aujourd_hui: date) -> Pipeline:
    """Un pipeline par email : la connexion SQLite d'agent-factures ne se partage pas."""
    analyseur = InvoiceAgent(client=api, repo=InvoiceRepository(connecter_factures(str(c.base_factures))),
                             today=aujourd_hui, company=ENTREPRISE)
    config = PipelineConfig(company=ENTREPRISE, attachments_dir=Path(c.pieces_jointes),
                            company_domain=DOMAINE, extra_domains=DOMAINES_CONNUS)
    return Pipeline(api, analyseur, config)


def _email_minimal(fichier: Path, aujourd_hui: date) -> Email:
    return Email(message_id=fichier.name, sender_address="", subject="",
                 received_at=datetime.combine(aujourd_hui, time()), body="")


def trier_boite(c: Chemins, aujourd_hui: date, api) -> tuple[list[EmailResult], float]:
    if api is None:
        raise ValueError("Clé ANTHROPIC_API_KEY manquante dans agent-salesforce/.env")
    connus = KnownSenders(domains=frozenset({DOMAINE, *DOMAINES_CONNUS}))
    resultats: list[EmailResult] = []
    for fichier in sorted(Path(c.boite).glob("*.eml")):
        email = None
        try:
            email = parse_eml(fichier.read_bytes())
            resultats.append(_pipeline(api, c, aujourd_hui).process(email, known=connus))
        except Exception as exc:  # noqa: BLE001 — un email en échec ne fait pas perdre les autres
            resultats.append(EmailResult(email=email or _email_minimal(fichier, aujourd_hui),
                                         status=EmailStatus.ERROR, error=f"{type(exc).__name__} : {exc}"))
    return resultats, sum(r.usage.cost_usd for r in resultats)


def preparer_relances(c: Chemins, aujourd_hui: date, api) -> tuple[list[StoredReminder], list[str], float]:
    source, store, recovery = bases_relances(c)
    resultat = prepare_today(source, store, api, ENTREPRISE, aujourd_hui, recovery=recovery)
    cout = sum(p.usage.cost_usd for p in resultat.prepared)
    return store.list_reminders(), resultat.missing_clients, cout


def lire_reponses(c: Chemins, aujourd_hui: date, api) -> tuple[list[dict], float]:
    source, store, recovery = bases_relances(c)
    nouvelles = set(process_replies(Path(c.boite), store, recovery, source, api, ENTREPRISE, DOMAINE, aujourd_hui))
    reponses = recovery.list_replies()
    cout = sum(float(r.get("cost_usd") or 0) for r in reponses if r["id"] in nouvelles)
    return reponses, cout


def lire_relances(c: Chemins) -> list[StoredReminder]:
    """Les relances de l'espace telles qu'elles sont (sans rien préparer, donc sans appel à Claude)."""
    source, store, _ = bases_relances(c)
    try:
        return store.list_reminders()
    finally:
        store._conn.close()  # noqa: SLF001
        source._conn.close()  # noqa: SLF001
