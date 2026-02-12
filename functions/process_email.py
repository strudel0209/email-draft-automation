"""
Azure Function: process_email (HTTP Trigger)

Receives Microsoft Graph webhook notifications when a new email arrives
in the shared mailbox Inbox.  Runs the RAG pipeline and creates a draft reply.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import azure.functions as func
from bs4 import BeautifulSoup

from shared.config import cfg
from shared.graph_client import create_ai_draft_reply, get_message
from shared.openai_client import generate_embedding, generate_reply
from shared.search_client import search_email_qa, search_product_manuals

bp = func.Blueprint()
logger = logging.getLogger(__name__)

# Simple in-memory dedup (use Redis / Table Storage in production)
_processed_ids: set[str] = set()
_MAX_DEDUP = 5000


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _html_to_plain(html: str) -> str:
    """Strip HTML tags and return plain text."""
    return BeautifulSoup(html, "html.parser").get_text(separator="\n", strip=True)


def _is_inbound(msg: Any) -> bool:
    """Return True if the message was sent TO the shared mailbox (inbound)."""
    sender = ""
    if msg.from_ and msg.from_.email_address:
        sender = (msg.from_.email_address.address or "").lower()
    return sender != cfg.shared_mailbox_address.lower()


# ---------------------------------------------------------------------------
# Main Function
# ---------------------------------------------------------------------------


@bp.route(route="process_email", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
async def process_email(req: func.HttpRequest) -> func.HttpResponse:
    """
    Graph webhook endpoint.  Two request types:
    1. Validation handshake (GET query param `validationToken`)
    2. Change notification payload (POST JSON body)
    """

    # --- Validation handshake ---
    validation_token = req.params.get("validationToken")
    if validation_token:
        logger.info("Webhook validation handshake received.")
        return func.HttpResponse(
            validation_token,
            status_code=200,
            mimetype="text/plain",
        )

    # --- Parse notification ---
    try:
        body = req.get_json()
    except ValueError:
        return func.HttpResponse("Invalid JSON", status_code=400)

    notifications: list[dict] = body.get("value", [])
    if not notifications:
        return func.HttpResponse("No notifications", status_code=202)

    # Verify client state
    for notif in notifications:
        if notif.get("clientState") != "email-automation-secret":
            logger.warning("Invalid clientState – ignoring notification.")
            return func.HttpResponse("Unauthorized", status_code=403)

    # Process each notification (usually just one)
    for notif in notifications:
        resource_data = notif.get("resourceData", {})
        message_id: str | None = resource_data.get("id")
        if not message_id:
            continue

        # Dedup
        if message_id in _processed_ids:
            logger.info("Skipping duplicate notification for %s", message_id)
            continue
        _processed_ids.add(message_id)
        if len(_processed_ids) > _MAX_DEDUP:
            _processed_ids.clear()

        try:
            await _handle_new_email(message_id)
        except Exception:
            logger.exception("Error processing message %s", message_id)

    return func.HttpResponse("OK", status_code=202)


async def _handle_new_email(message_id: str) -> None:
    """Core RAG pipeline: read → embed → search → generate → draft."""

    # 1. Read the full email
    msg = await get_message(message_id)
    if not _is_inbound(msg):
        logger.info("Skipping outbound/sent message %s", message_id)
        return

    subject = msg.subject or "(no subject)"
    body_html = msg.body.content if msg.body else ""
    body_text = _html_to_plain(body_html)

    logger.info("Processing inbound email: %s", subject)

    # 2. Generate embedding for the incoming question
    query_text = f"{subject}\n{body_text}"
    query_vector = generate_embedding(query_text)

    # 3. Search both knowledge sources in parallel
    email_qa_results, manual_results = await asyncio.gather(
        search_email_qa(query_text, query_vector),
        search_product_manuals(query_text, query_vector),
    )

    logger.info(
        "Search results – email Q&A: %d hits, manuals: %d hits",
        len(email_qa_results),
        len(manual_results),
    )

    # 4. Generate AI reply
    ai_reply_html = generate_reply(
        incoming_subject=subject,
        incoming_body=body_text,
        email_qa_results=email_qa_results,
        manual_results=manual_results,
    )

    # 5. Create draft reply in the shared mailbox
    draft_id = await create_ai_draft_reply(message_id, ai_reply_html)
    logger.info("Draft reply created: %s for email: %s", draft_id, subject)
