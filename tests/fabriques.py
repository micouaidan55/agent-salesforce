"""Fabriques de vrais objets agent_emails (pas de doubles) pour les tests."""

from datetime import datetime

from agent_emails.models import (
    Category, Email, EmailResult, EmailStatus, Triage, Urgency,
)


def email_trie(
    categorie: Category,
    statut: EmailStatus = EmailStatus.DRAFT_READY,
    de: str = "x@inconnu.fr",
    nom: str = "",
    extraction: dict | None = None,
    brouillon: str = "Bonjour, merci pour votre message.",
    objet: str = "Objet de test",
    resume: str = "Résumé de test",
    urgence: Urgency = Urgency.NORMAL,
    note: str | None = None,
    message_id: str = "<test-1@inconnu.fr>",
    corps: str = "Corps du message.",
) -> EmailResult:
    return EmailResult(
        email=Email(
            message_id=message_id, sender_name=nom, sender_address=de, subject=objet,
            received_at=datetime(2026, 10, 15, 9, 0), body=corps,
        ),
        status=statut,
        triage=Triage(
            category=categorie, urgency=urgence, confidence=0.9,
            explanation="Test.", summary=resume,
        ),
        extraction=extraction,
        draft=brouillon,
        note=note,
    )
