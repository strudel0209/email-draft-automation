"""
Shared configuration module.
Loads settings from environment variables (Function App settings / local.settings.json).
"""

import json
import os
from dataclasses import dataclass, field
from pathlib import Path


def _load_local_settings() -> None:
    """
    Load values from local.settings.json into os.environ when running
    outside the Azure Functions host (e.g. scripts, tests, python3 -c).

    Only sets variables that are NOT already in the environment, so
    explicit env vars or Function App settings always take precedence.
    """
    # Walk up from this file to find the project root
    settings_path = Path(__file__).resolve().parent.parent / "local.settings.json"
    if not settings_path.exists():
        return

    try:
        with open(settings_path) as f:
            data = json.load(f)
        values = data.get("Values", {})
        for key, value in values.items():
            if key not in os.environ:
                os.environ[key] = str(value)
    except (json.JSONDecodeError, OSError):
        pass  # silently skip if file is malformed or unreadable


# Auto-load before Config is instantiated
_load_local_settings()


@dataclass(frozen=True)
class Config:
    """Immutable application configuration loaded from environment."""

    # --- Entra ID / Graph ---
    tenant_id: str = field(default_factory=lambda: os.environ["AZURE_TENANT_ID"])
    client_id: str = field(default_factory=lambda: os.environ["AZURE_CLIENT_ID"])
    client_secret: str = field(default_factory=lambda: os.environ["AZURE_CLIENT_SECRET"])
    shared_mailbox_address: str = field(default_factory=lambda: os.environ["SHARED_MAILBOX_ADDRESS"])
    shared_mailbox_user_id: str = field(default_factory=lambda: os.environ["SHARED_MAILBOX_USER_ID"])

    # --- Azure OpenAI ---
    openai_endpoint: str = field(default_factory=lambda: os.environ["AZURE_OPENAI_ENDPOINT"])
    openai_api_key: str = field(default_factory=lambda: os.environ["AZURE_OPENAI_API_KEY"])
    openai_chat_deployment: str = field(default_factory=lambda: os.environ.get("AZURE_OPENAI_CHAT_DEPLOYMENT", "gpt-4.1"))
    openai_embedding_deployment: str = field(default_factory=lambda: os.environ.get("AZURE_OPENAI_EMBEDDING_DEPLOYMENT", "text-embedding-3-small"))

    # --- Azure AI Search ---
    search_endpoint: str = field(default_factory=lambda: os.environ["AZURE_SEARCH_ENDPOINT"])
    search_api_key: str = field(default_factory=lambda: os.environ["AZURE_SEARCH_API_KEY"])
    search_email_index: str = field(default_factory=lambda: os.environ.get("AZURE_SEARCH_EMAIL_INDEX", "email-qa-index"))
    search_manuals_index: str = field(default_factory=lambda: os.environ.get("AZURE_SEARCH_MANUALS_INDEX", "product-manuals-index"))

    # --- Webhook ---
    webhook_notification_url: str = field(default_factory=lambda: os.environ.get("WEBHOOK_NOTIFICATION_URL", ""))

    # --- Tuning ---
    search_top_k: int = field(default_factory=lambda: int(os.environ.get("SEARCH_TOP_K", "5")))
    search_min_reranker_score: float = field(default_factory=lambda: float(os.environ.get("SEARCH_MIN_RERANKER_SCORE", "2.0")))
    search_min_reranker_score_email: float = field(default_factory=lambda: float(os.environ.get("SEARCH_MIN_RERANKER_SCORE_EMAIL", "2.0")))
    search_min_reranker_score_manuals: float = field(default_factory=lambda: float(os.environ.get("SEARCH_MIN_RERANKER_SCORE_MANUALS", "2.5")))
    ai_draft_banner: str = field(default_factory=lambda: os.environ.get(
        "AI_DRAFT_BANNER",
        "⚠️ AI-SUGGESTED REPLY — Please review before sending",
    ))

    # --- Deduplication ---
    dedup_similarity_threshold: float = field(default_factory=lambda: float(os.environ.get(
        "DEDUP_SIMILARITY_THRESHOLD", "0.92",
    )))


# Singleton – import `cfg` from anywhere
cfg = Config()
