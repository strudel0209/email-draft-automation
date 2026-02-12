"""
Azure Function: feedback_loop (Timer Trigger)

Runs every hour to check sent replies from the shared mailbox.
When a sent reply originated from an AI draft, the Q&A pair is
added to the email Q&A search index, continuously enriching
the tribal-knowledge base.

Deduplication:
  - Deterministic document ID from conversationId → hourly re-runs are idempotent.
  - Semantic similarity check → if an existing Q&A already covers the same
    question (similarity ≥ threshold), the pair is skipped.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone

import azure.functions as func
from bs4 import BeautifulSoup

from shared.config import cfg
from shared.graph_client import get_message, list_sent_messages
from shared.openai_client import generate_embedding
from shared.search_client import find_similar_qa, upload_email_qa_docs

bp = func.Blueprint()
logger = logging.getLogger(__name__)


def _html_to_plain(html: str) -> str:
    return BeautifulSoup(html, "html.parser").get_text(separator="\n", strip=True)


def _was_ai_draft(body_html: str) -> bool:
    """Check whether the sent reply contains our AI banner."""
    return cfg.ai_draft_banner in body_html


@bp.timer_trigger(
    schedule="0 0 * * * *",   # every hour
    arg_name="timer",
    run_on_startup=False,
)
def feedback_loop(timer: func.TimerRequest) -> None:
    """Scan sent items for AI-drafted replies and index as new Q&A."""
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(_process_sent_items())
    except Exception:
        logger.exception("feedback_loop failed")
        raise
    finally:
        loop.close()


async def _process_sent_items() -> None:
    sent_messages = await list_sent_messages(top=20)
    indexed = 0
    skipped_semantic = 0

    for msg in sent_messages:
        body_html = msg.body.content if msg.body else ""
        if not _was_ai_draft(body_html):
            continue

        conversation_id = msg.conversation_id
        if not conversation_id:
            continue

        # Deterministic ID from the sent message's own Graph ID.
        # This ensures multiple AI replies within the same thread each
        # get their own document instead of overwriting each other.
        msg_graph_id = msg.id or ""
        doc_id = hashlib.sha256(
            f"feedback-{msg_graph_id}".encode("utf-8")
        ).hexdigest()[:32]

        # The sent reply's answer text (strip the AI banner)
        answer_text = _html_to_plain(body_html).replace(cfg.ai_draft_banner, "").strip()

        # For the question, we use the subject as a proxy (simple approach)
        question_text = msg.subject or ""
        if question_text.lower().startswith("re:"):
            question_text = question_text[3:].strip()

        if not question_text or not answer_text:
            continue

        # Generate embedding for the question
        embedding = generate_embedding(question_text)

        # Semantic dedup: check if a similar Q&A already exists
        existing = find_similar_qa(
            question_vector=embedding,
            exclude_id=doc_id,
        )
        if existing is not None:
            skipped_semantic += 1
            logger.info(
                "Feedback loop: semantic duplicate (sim=%.4f), "
                "skipping '%s' — similar to existing '%s'",
                existing["similarity"],
                question_text[:60],
                existing.get("subject", "?")[:60],
            )
            continue

        from_addr = ""
        if msg.from_ and msg.from_.email_address:
            from_addr = msg.from_.email_address.address or ""

        doc = {
            "id": doc_id,
            "questionText": question_text,
            "answerText": answer_text,
            "questionVector": embedding,
            "subject": msg.subject or "",
            "fromAddress": from_addr,
            "date": msg.received_date_time.isoformat() if msg.received_date_time else None,
            "conversationId": conversation_id,
        }

        count = upload_email_qa_docs([doc])
        indexed += count

    logger.info(
        "Feedback loop: indexed %d new Q&A pairs, skipped %d semantic duplicates.",
        indexed, skipped_semantic,
    )
