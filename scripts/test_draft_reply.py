"""
Test the COMPLETE draft reply flow end-to-end:

  1. Read recent unread emails from the shared mailbox Inbox
  2. Run the full RAG pipeline (embed → search → generate)
  3. Create an AI draft reply in the Drafts folder via Graph API
  4. Verify the draft exists

This is exactly what process_email._handle_new_email() does,
but triggered manually so you can test without a webhook.

Usage:
    python scripts/test_draft_reply.py
"""

from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bs4 import BeautifulSoup

from shared.config import cfg
from shared.graph_client import (
    create_ai_draft_reply,
    get_message,
    list_messages,
    _graph_client,
)
from shared.openai_client import generate_embedding, generate_reply
from shared.search_client import search_email_qa, search_product_manuals

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def _html_to_plain(html: str) -> str:
    return BeautifulSoup(html, "html.parser").get_text(separator="\n", strip=True)


async def list_drafts(top: int = 10) -> list:
    """List recent drafts in the shared mailbox."""
    return await list_messages(top=top, folder="Drafts", order_by="lastModifiedDateTime desc")


async def main() -> None:
    print("=" * 70)
    print("DRAFT REPLY TEST — Full End-to-End")
    print(f"Mailbox: {cfg.shared_mailbox_address}")
    print(f"Min reranker (email):   {cfg.search_min_reranker_score_email}")
    print(f"Min reranker (manuals): {cfg.search_min_reranker_score_manuals}")
    print("=" * 70)

    # ── Step 1: Fetch unread inbound emails ──
    print("\n📧 Fetching recent Inbox messages...")
    messages = await list_messages(top=10, folder="Inbox")

    if not messages:
        print("❌ No messages in Inbox.")
        print("   Send a test email TO the shared mailbox and try again.")
        return

    # Filter: unread + inbound only
    unread = [
        m for m in messages
        if not m.is_read
        and m.from_
        and m.from_.email_address
        and m.from_.email_address.address.lower() != cfg.shared_mailbox_address.lower()
    ]

    if not unread:
        print("⚠️  No unread inbound emails. Showing all recent messages:")
        for m in messages[:5]:
            sender = m.from_.email_address.address if m.from_ and m.from_.email_address else "?"
            status = "UNREAD" if not m.is_read else "read"
            print(f"   [{status}] {m.subject}  (from: {sender})")
        print("\n   Send a new test email or mark one as unread, then re-run.")
        return

    print(f"\n📬 Found {len(unread)} unread inbound email(s):")
    for i, m in enumerate(unread):
        sender = m.from_.email_address.address if m.from_ and m.from_.email_address else "?"
        print(f"   {i+1}. {m.subject}  (from: {sender})")

    # Pick the first (most recent) one
    target = unread[0]
    message_id = target.id
    subject = target.subject or "(no subject)"
    body_html = target.body.content if target.body else ""
    body_text = _html_to_plain(body_html)
    sender = target.from_.email_address.address if target.from_ and target.from_.email_address else "?"

    print(f"\n🎯 Processing email:")
    print(f"   Message ID: {message_id[:40]}...")
    print(f"   From:       {sender}")
    print(f"   Subject:    {subject}")
    print(f"   Body:       {body_text[:200]}...")

    # ── Step 2: RAG pipeline ──
    print("\n🧠 Generating embedding...")
    query_text = f"{subject}\n{body_text}"
    query_vector = generate_embedding(query_text)
    print(f"   ✅ {len(query_vector)} dimensions")

    print("\n🔍 Searching knowledge sources...")
    email_qa_results, manual_results = await asyncio.gather(
        search_email_qa(query_text, query_vector),
        search_product_manuals(query_text, query_vector),
    )

    print(f"   Email Q&A hits: {len(email_qa_results)}  (min_score={cfg.search_min_reranker_score_email})")
    for j, r in enumerate(email_qa_results[:3]):
        reranker = r.get('_reranker_score')
        score_str = f"reranker={reranker:.4f}" if reranker is not None else f"raw={r.get('_search_score', 0):.4f}"
        print(f"     {j+1}. [{score_str}] {r.get('subject', 'N/A')[:55]}")

    print(f"   Manual hits:   {len(manual_results)}  (min_score={cfg.search_min_reranker_score_manuals})")
    for j, r in enumerate(manual_results[:3]):
        reranker = r.get('_reranker_score')
        score_str = f"reranker={reranker:.4f}" if reranker is not None else f"raw={r.get('_search_score', 0):.4f}"
        page = r.get('page_numbers', '?')
        src = r.get('source_file', '?')
        print(f"     {j+1}. [{score_str}] {r.get('title', 'N/A')[:45]} (p.{page}, {src})")

    print("\n✍️  Generating AI reply...")
    ai_reply_html = generate_reply(
        incoming_subject=subject,
        incoming_body=body_text,
        email_qa_results=email_qa_results,
        manual_results=manual_results,
    )

    plain_reply = _html_to_plain(ai_reply_html)
    print(f"\n{'─' * 60}")
    print("GENERATED REPLY (plain text preview):")
    print(f"{'─' * 60}")
    print(plain_reply[:1000])
    if len(plain_reply) > 1000:
        print(f"... ({len(plain_reply)} chars total)")
    print(f"{'─' * 60}")

    # ── Step 3: Create draft reply ──
    print(f"\n💾 Create this as a draft reply in the mailbox?")
    print(f"   This will:")
    print(f"   1. Call Graph API: POST createReply on message {message_id[:30]}...")
    print(f"   2. Prepend the '{cfg.ai_draft_banner}' banner")
    print(f"   3. Set the draft body to the AI-generated HTML reply")
    print(f"   4. The draft will appear in: Outlook → Drafts folder")

    answer = input("\n   Type 'yes' to create the draft: ").strip().lower()

    if answer != "yes":
        print("   ⏭️  Skipped. No draft created.")
        return

    print("\n📤 Creating draft reply via Graph API...")
    try:
        draft_id = await create_ai_draft_reply(message_id, ai_reply_html)
        print(f"   ✅ Draft created successfully!")
        print(f"   Draft ID: {draft_id}")
    except Exception as e:
        print(f"   ❌ Failed to create draft: {e}")
        logger.exception("Draft creation failed")
        return

    # ── Step 4: Verify the draft exists ──
    print("\n🔍 Verifying draft in Drafts folder...")
    try:
        draft_msg = await get_message(draft_id)
        print(f"   ✅ Draft verified!")
        print(f"      Subject:  {draft_msg.subject}")
        print(f"      Is Draft: {draft_msg.is_draft}")
        to_recipients = []
        if draft_msg.to_recipients:
            for r in draft_msg.to_recipients:
                if r.email_address:
                    to_recipients.append(r.email_address.address)
        print(f"      To:       {', '.join(to_recipients)}")

        # Check banner is present
        draft_body = draft_msg.body.content if draft_msg.body else ""
        has_banner = cfg.ai_draft_banner in draft_body
        print(f"      Banner:   {'✅ Present' if has_banner else '❌ Missing!'}")

        # Check citations
        has_references = "References:" in _html_to_plain(draft_body)
        print(f"      Citations: {'✅ References section found' if has_references else '⚠️  No References section'}")

    except Exception as e:
        print(f"   ⚠️  Could not verify draft: {e}")

    # ── Step 5: Show existing drafts ──
    print("\n📂 Current drafts in mailbox:")
    try:
        drafts = await list_drafts(top=5)
        if drafts:
            for i, d in enumerate(drafts):
                subj = d.subject or "(no subject)"
                print(f"   {i+1}. {subj}")
        else:
            print("   (no drafts found)")
    except Exception as e:
        print(f"   ⚠️  Could not list drafts: {e}")

    print(f"\n{'=' * 70}")
    print("🎉 DONE!")
    print(f"{'=' * 70}")
    print(f"\n📌 Next steps:")
    print(f"   1. Open Outlook (https://outlook.office.com)")
    print(f"   2. Navigate to the shared mailbox: {cfg.shared_mailbox_address}")
    print(f"   3. Go to the Drafts folder")
    print(f"   4. Open the draft reply to: '{subject}'")
    print(f"   5. You should see the yellow '⚠️ AI-SUGGESTED REPLY' banner at the top")
    print(f"   6. Review the AI-generated reply and citations")
    print(f"   7. Edit if needed, then click Send")
    print(f"\n   After sending, run the feedback loop test:")
    print(f"   python scripts/test_feedback_loop.py")


if __name__ == "__main__":
    asyncio.run(main())