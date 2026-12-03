"""Fabriques de vrais objets agent_emails et agent_relances (pas de doubles) pour les tests."""

from datetime import datetime

from agent_relances.models import ReplyIntent, ReplyReading, Usage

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


# Lecture que Claude ferait des six réponses de la démo : le faux lecteur remplace `read_reply` d'agent-relances,
# tout le reste (rattachement, contrôle de fraude, action proposée par le code) est le vrai.
LECTURES_DEMO = {
    "<demo-reponse_1_promesse_date@demo.local>": ReplyReading(
        intent=ReplyIntent.PROMISED_DATE, promised_date="2026-10-30", summary="Paiement promis le 30 octobre."),
    "<demo-reponse_2_demande_echeancier@demo.local>": ReplyReading(
        intent=ReplyIntent.PLAN_REQUEST, requested_installments=6, summary="Demande à payer en 6 fois."),
    "<demo-reponse_3_contestation@demo.local>": ReplyReading(
        intent=ReplyIntent.DISPUTE, summary="Conteste une prestation non réalisée."),
    "<demo-reponse_4_paiement_annonce@demo.local>": ReplyReading(
        intent=ReplyIntent.PAYMENT_ANNOUNCED, summary="Dit avoir payé par virement hier."),
    "<demo-reponse_5_reponse_frauduleuse@demo.local>": ReplyReading(
        intent=ReplyIntent.OTHER, summary="Communique un nouveau RIB."),
    "<demo-reponse_6_accord_echeancier@demo.local>": ReplyReading(
        intent=ReplyIntent.PLAN_AGREEMENT, summary="Accepte l'échéancier en trois mensualités."),
}


def lecteur_de_demo(client, email, company, today, model=None):
    """Même signature que `agent_relances.replies.reader.read_reply`, sans appel à Claude (coût nul)."""
    lecture = LECTURES_DEMO.get(email.message_id, ReplyReading(intent=ReplyIntent.OTHER, summary="Autre."))
    return lecture, Usage()
