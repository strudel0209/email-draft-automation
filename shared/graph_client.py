"""
Microsoft Graph API client for shared-mailbox operations.

Handles:
 - Reading emails
 - Creating draft replies
 - Updating draft body
 - Sending drafts
 - Managing webhook subscriptions
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from azure.identity import ClientSecretCredential
from msgraph import GraphServiceClient
from msgraph.generated.models.message import Message
from msgraph.generated.models.item_body import ItemBody
from msgraph.generated.models.body_type import BodyType
from msgraph.generated.models.subscription import Subscription
from msgraph.generated.users.item.messages.item.create_reply.create_reply_post_request_body import CreateReplyPostRequestBody
from msgraph.generated.users.item.messages.messages_request_builder import (
    MessagesRequestBuilder,
)

from shared.config import cfg

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

_credential = ClientSecretCredential(
    tenant_id=cfg.tenant_id,
    client_id=cfg.client_id,
    client_secret=cfg.client_secret,
)

_graph_client = GraphServiceClient(
    credentials=_credential,
    scopes=["https://graph.microsoft.com/.default"],
)


# ---------------------------------------------------------------------------
# Email helpers
# ---------------------------------------------------------------------------

async def get_message(message_id: str) -> Message:
    """Fetch a single message from the shared mailbox."""
    return await (
        _graph_client
        .users.by_user_id(cfg.shared_mailbox_user_id)
        .messages.by_message_id(message_id)
        .get()
    )


async def list_messages(
    top: int = 50,
    skip: int = 0,
    folder: str = "Inbox",
    order_by: str = "receivedDateTime desc",
    select: list[str] | None = None,
) -> list[Message]:
    """
    List messages from a folder in the shared mailbox.
    Useful for the bulk-export / indexer script.
    """
    if select is None:
        select = [
            "id", "subject", "bodyPreview", "body",
            "from", "toRecipients", "receivedDateTime",
            "conversationId", "isRead", "isDraft",
        ]

    query = MessagesRequestBuilder.MessagesRequestBuilderGetQueryParameters(
        top=top,
        skip=skip,
        orderby=[order_by],
        select=select,
    )
    config = MessagesRequestBuilder.MessagesRequestBuilderGetRequestConfiguration(
        query_parameters=query,
    )

    result = await (
        _graph_client
        .users.by_user_id(cfg.shared_mailbox_user_id)
        .mail_folders.by_mail_folder_id(folder)
        .messages.get(request_configuration=config)
    )
    return result.value if result and result.value else []


async def list_sent_messages(top: int = 50, skip: int = 0) -> list[Message]:
    """List recently sent messages (SentItems folder)."""
    return await list_messages(top=top, skip=skip, folder="SentItems")


# ---------------------------------------------------------------------------
# Draft reply helpers
# ---------------------------------------------------------------------------

async def create_draft_reply(message_id: str) -> Message:
    """Create a draft reply to an existing message (preserves thread)."""
    # msgraph-sdk v1.x requires a CreateReplyPostRequestBody, even if empty.
    # Passing an empty Message() as the "message" field creates a blank draft
    # that we later overwrite with the AI-generated body via update_draft_body().
    request_body = CreateReplyPostRequestBody(
        message=Message(),
    )
    return await (
        _graph_client
        .users.by_user_id(cfg.shared_mailbox_user_id)
        .messages.by_message_id(message_id)
        .create_reply.post(request_body)
    )


async def update_draft_body(draft_id: str, html_body: str) -> None:
    """Overwrite the body of a draft message with the AI-generated reply."""
    body = ItemBody(content_type=BodyType.Html, content=html_body)
    draft = Message(body=body)
    await (
        _graph_client
        .users.by_user_id(cfg.shared_mailbox_user_id)
        .messages.by_message_id(draft_id)
        .patch(draft)
    )


async def send_draft(draft_id: str) -> None:
    """Send an existing draft message."""
    await (
        _graph_client
        .users.by_user_id(cfg.shared_mailbox_user_id)
        .messages.by_message_id(draft_id)
        .send.post()
    )


async def create_ai_draft_reply(
    original_message_id: str,
    ai_html_body: str,
    banner: str | None = None,
) -> str:
    """
    End-to-end helper: create a draft reply and fill it with AI content.
    Returns the draft message ID.
    """
    if banner is None:
        banner = cfg.ai_draft_banner

    full_html = (
        f'<div style="background:#fff3cd;padding:10px;margin-bottom:12px;'
        f'border-left:4px solid #ffc107;font-weight:600;">{banner}</div>'
        f"{ai_html_body}"
    )

    draft = await create_draft_reply(original_message_id)
    draft_id: str = draft.id
    await update_draft_body(draft_id, full_html)
    logger.info("Created AI draft reply %s for message %s", draft_id, original_message_id)
    return draft_id


# ---------------------------------------------------------------------------
# Webhook subscription management
# ---------------------------------------------------------------------------

SUBSCRIPTION_RESOURCE = "users/{mailbox_id}/mailFolders('Inbox')/messages"
MAX_SUBSCRIPTION_MINUTES = 4230  # ~2.9 days


async def create_or_renew_subscription() -> dict[str, Any]:
    """
    Create a new Graph change-notification subscription for the shared
    mailbox Inbox – or renew an existing one if its ID is known.
    """
    resource = SUBSCRIPTION_RESOURCE.format(mailbox_id=cfg.shared_mailbox_user_id)
    expiration = datetime.now(timezone.utc) + timedelta(minutes=MAX_SUBSCRIPTION_MINUTES)

    subscription = Subscription(
        change_type="created",
        notification_url=cfg.webhook_notification_url,
        resource=resource,
        expiration_date_time=expiration,
        client_state="email-automation-secret",
    )

    result = await _graph_client.subscriptions.post(subscription)
    logger.info(
        "Graph subscription created/renewed – id=%s, expires=%s",
        result.id,
        result.expiration_date_time,
    )
    return {
        "subscriptionId": result.id,
        "resource": result.resource,
        "expirationDateTime": str(result.expiration_date_time),
    }


async def renew_subscription(subscription_id: str) -> dict[str, Any]:
    """Renew an existing subscription by extending its expiration."""
    expiration = datetime.now(timezone.utc) + timedelta(minutes=MAX_SUBSCRIPTION_MINUTES)
    update = Subscription(expiration_date_time=expiration)
    result = await (
        _graph_client
        .subscriptions.by_subscription_id(subscription_id)
        .patch(update)
    )
    logger.info("Subscription %s renewed until %s", subscription_id, result.expiration_date_time)
    return {
        "subscriptionId": result.id,
        "expirationDateTime": str(result.expiration_date_time),
    }
