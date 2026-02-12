# filepath: /workspaces/ABB-Email Automation/scripts/validate_env.py
"""Quick validation that all services are reachable with the current config."""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def check_config():
    """Verify shared.config.cfg loads without errors."""
    print("\n📋 1. Checking Config...")
    try:
        from shared.config import cfg
        print(f"   ✅ Tenant ID:            {cfg.tenant_id[:8]}...")
        print(f"   ✅ Client ID:            {cfg.client_id[:8]}...")
        print(f"   ✅ Mailbox:              {cfg.shared_mailbox_address}")
        print(f"   ✅ Mailbox User ID:      {cfg.shared_mailbox_user_id[:8]}...")
        print(f"   ✅ OpenAI Endpoint:      {cfg.openai_endpoint}")
        print(f"   ✅ Chat Deployment:      {cfg.openai_chat_deployment}")
        print(f"   ✅ Embedding Deployment: {cfg.openai_embedding_deployment}")
        print(f"   ✅ Search Endpoint:      {cfg.search_endpoint}")
        print(f"   ✅ Email QA Index:       {cfg.search_email_index}")
        print(f"   ✅ Manuals Index:        {cfg.search_manuals_index}")
        print(f"   ✅ Dedup Threshold:      {cfg.dedup_similarity_threshold}")
        return True
    except Exception as e:
        print(f"   ❌ Config failed: {e}")
        return False


def check_openai():
    """Test Azure OpenAI embedding + chat endpoints."""
    print("\n📋 2. Checking Azure OpenAI...")
    try:
        from shared.openai_client import generate_embedding, _oai
        from shared.config import cfg

        # Test embedding
        vec = generate_embedding("test connectivity")
        print(f"   ✅ Embedding works — {len(vec)} dimensions")

        # Test chat
        resp = _oai.chat.completions.create(
            model=cfg.openai_chat_deployment,
            messages=[{"role": "user", "content": "Reply with only the word OK."}],
            max_tokens=5,
        )
        reply = resp.choices[0].message.content.strip()
        print(f"   ✅ Chat works — response: '{reply}'")
        return True
    except Exception as e:
        print(f"   ❌ OpenAI failed: {e}")
        return False


def check_search():
    """Test Azure AI Search connectivity and list indexes."""
    print("\n📋 3. Checking Azure AI Search...")
    try:
        from shared.search_client import _get_index_client, _get_search_client
        from shared.config import cfg

        idx_client = _get_index_client()
        indexes = list(idx_client.list_indexes())
        names = [idx.name for idx in indexes]
        print(f"   ✅ Connected — found {len(indexes)} index(es): {names}")

        # Check email-qa-index
        if cfg.search_email_index in names:
            sc = _get_search_client(cfg.search_email_index)
            results = sc.search(search_text="*", top=0, include_total_count=True)
            count = results.get_count()
            print(f"   ✅ '{cfg.search_email_index}' exists — {count} document(s)")
        else:
            print(f"   ⚠️  '{cfg.search_email_index}' NOT found (will be created during ingestion)")

        # Check product-manuals-index
        if cfg.search_manuals_index in names:
            sc = _get_search_client(cfg.search_manuals_index)
            results = sc.search(search_text="*", top=0, include_total_count=True)
            count = results.get_count()
            print(f"   ✅ '{cfg.search_manuals_index}' exists — {count} document(s)")
        else:
            print(f"   ⚠️  '{cfg.search_manuals_index}' NOT found (needs to be created for manual ingestion)")

        return True
    except Exception as e:
        print(f"   ❌ Search failed: {e}")
        return False


def check_graph():
    """Test Microsoft Graph API — get mailbox info."""
    print("\n📋 4. Checking Microsoft Graph API...")
    try:
        import asyncio
        from shared.graph_client import _graph_client
        from shared.config import cfg

        async def _test():
            # Try to read the Inbox folder metadata
            folder = await (
                _graph_client
                .users.by_user_id(cfg.shared_mailbox_user_id)
                .mail_folders.by_mail_folder_id("Inbox")
                .get()
            )
            return folder

        folder = asyncio.run(_test())
        print(f"   ✅ Mailbox accessible")
        print(f"      Folder: {folder.display_name}")
        print(f"      Total items: {folder.total_item_count}")
        print(f"      Unread items: {folder.unread_item_count}")
        return True
    except Exception as e:
        print(f"   ❌ Graph failed: {e}")
        return False


def main():
    print("=" * 60)
    print("ENVIRONMENT VALIDATION")
    print("=" * 60)

    r1 = check_config()
    r2 = check_openai()
    r3 = check_search()
    r4 = check_graph()

    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    for name, passed in [("Config", r1), ("OpenAI", r2), ("AI Search", r3), ("Graph API", r4)]:
        print(f"  {'✅' if passed else '❌'} {name}")

    if all([r1, r2, r3, r4]):
        print("\n🎉 All checks passed. Ready to test.")
    else:
        print("\n⚠️  Fix failing checks before proceeding.")


if __name__ == "__main__":
    main()