# filepath: /workspaces/ABB-Email Automation/scripts/test_rag_pipeline.py
"""
Test the RAG pipeline end-to-end WITHOUT requiring Graph API / Outlook.

Simulates what process_email._handle_new_email() does:
  1. Takes a fake incoming email (subject + body)
  2. Generates embedding     (shared.openai_client.generate_embedding)
  3. Searches both indexes   (shared.search_client.search_email_qa + search_product_manuals)
  4. Generates AI reply      (shared.openai_client.generate_reply)

This validates the core RAG logic independently of the webhook infra.

Usage:
    python scripts/test_rag_pipeline.py
"""

from __future__ import annotations

import asyncio
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.config import cfg
from shared.openai_client import generate_embedding, generate_reply
from shared.search_client import search_email_qa, search_product_manuals

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


# Simulated incoming customer emails
TEST_EMAILS = [
    {
        "label": "Direct tribal knowledge match (RAM upgrade)",
        "subject": "How to upgrade RAM on my MSI Creator Z17 HX Studio?",
        "body": (
            "Hi,\n\nI just bought the MSI Creator Z17 HX Studio and I'd like to add more RAM. "
            "What type of memory does it take and what's the maximum? Can I do it myself?\n\n"
            "Thanks,\nNew Customer"
        ),
    },
    {
        "label": "Variation of known issue (battery charging)",
        "subject": "My MSI laptop won't fully charge - stuck at 80%",
        "body": (
            "Hello,\n\nMy MSI Creator Z17 HX Studio laptop battery seems stuck at 80%. "
            "I've tried multiple chargers and it never charges fully. Is this defective? "
            "Should I return it?\n\nFrustrated User"
        ),
    },
    {
        "label": "Manual-heavy question (port specifications)",
        "subject": "Complete port list for MSI Creator Z17 HX Studio",
        "body": (
            "Hi,\n\nBefore purchasing, I need the complete I/O port list:\n"
            "- How many USB-A ports?\n"
            "- Does it have Thunderbolt?\n"
            "- What kind of SD card slot?\n"
            "- Is there an Ethernet port?\n\n"
            "Thanks for the detailed specs."
        ),
    },
    {
        "label": "Combined tribal + manual (overheating + monitors)",
        "subject": "Creator Z17 overheating during editing and dual monitor setup",
        "body": (
            "Hi,\n\nTwo issues with my MSI Creator Z17 HX Studio:\n"
            "1. It gets extremely hot and slows down when I export 4K video in Premiere Pro\n"
            "2. I want to connect two external 4K monitors — which ports should I use?\n\n"
            "Any help appreciated!"
        ),
    },
    {
        "label": "Edge case — no strong match expected",
        "subject": "Can I install Linux on the MSI Creator Z17?",
        "body": (
            "Hello,\n\nI want to dual-boot Ubuntu 24.04 alongside Windows 11 on my "
            "MSI Creator Z17 HX Studio. Any known issues with WiFi or GPU drivers on Linux?"
        ),
    },
]


async def run_test(email: dict, index: int) -> None:
    """Run the RAG pipeline for one test email."""
    print(f"\n{'═' * 70}")
    print(f"TEST {index}: {email['label']}")
    print(f"{'═' * 70}")
    print(f"  Subject: {email['subject']}")
    print(f"  Body:    {email['body'][:100]}...")

    # Step 1: Embed (same as process_email.py line: generate_embedding(query_text))
    query_text = f"{email['subject']}\n{email['body']}"
    print(f"\n  🧠 Generating embedding...")
    query_vector = generate_embedding(query_text)
    print(f"     ✅ {len(query_vector)} dimensions")

    # Step 2: Search both indexes in parallel (same as process_email.py)
    print(f"\n  🔍 Searching both indexes...")
    email_qa_results, manual_results = await asyncio.gather(
        search_email_qa(query_text, query_vector),
        search_product_manuals(query_text, query_vector),
    )

    print(f"     Email Q&A hits: {len(email_qa_results)}  (min_score={cfg.search_min_reranker_score_email})")
    for j, r in enumerate(email_qa_results[:5]):
        reranker = r.get('_reranker_score')
        raw = r.get('_search_score', 0)
        score_str = f"reranker={reranker:.4f}" if reranker is not None else f"raw={raw:.4f}"
        print(f"       {j+1}. [{score_str}] {r.get('subject', 'N/A')[:55]}")
        print(f"          Answer: {r.get('answerText', '')[:70]}...")

    print(f"     Manual hits: {len(manual_results)}  (min_score={cfg.search_min_reranker_score_manuals})")
    for j, r in enumerate(manual_results[:5]):
        reranker = r.get('_reranker_score')
        raw = r.get('_search_score', 0)
        score_str = f"reranker={reranker:.4f}" if reranker is not None else f"raw={raw:.4f}"
        page = r.get('page_numbers', '?')
        src = r.get('source_file', '?')
        print(f"       {j+1}. [{score_str}] {r.get('title', 'N/A')[:55]}")
        print(f"          Source: {src}, page {page}")
        print(f"          Chunk: {r.get('chunk', '')[:70]}...")

    # Step 3: Generate AI reply (same as process_email.py)
    print(f"\n  ✍️  Generating AI reply...")
    ai_reply = generate_reply(
        incoming_subject=email["subject"],
        incoming_body=email["body"],
        email_qa_results=email_qa_results,
        manual_results=manual_results,
    )

    print(f"\n  📬 AI-GENERATED REPLY:")
    print(f"  {'─' * 60}")
    # Strip HTML for readability in terminal
    from bs4 import BeautifulSoup
    plain = BeautifulSoup(ai_reply, "html.parser").get_text(separator="\n", strip=True)
    print(f"  {plain[:1200]}")
    if len(plain) > 1200:
        print(f"  ... ({len(plain)} chars total)")
    print(f"  {'─' * 60}")


async def main() -> None:
    print("=" * 70)
    print("RAG PIPELINE TEST — simulating process_email._handle_new_email()")
    print(f"Email Q&A index:  {cfg.search_email_index}")
    print(f"Manuals index:    {cfg.search_manuals_index}")
    print(f"Chat deployment:  {cfg.openai_chat_deployment}")
    print(f"Embed deployment: {cfg.openai_embedding_deployment}")
    print(f"Min reranker score (email):   {cfg.search_min_reranker_score_email}")
    print(f"Min reranker score (manuals): {cfg.search_min_reranker_score_manuals}")
    print("=" * 70)

    for i, email in enumerate(TEST_EMAILS, 1):
        await run_test(email, i)

    print(f"\n{'═' * 70}")
    print("🎉 ALL TESTS COMPLETE")
    print(f"{'═' * 70}")


if __name__ == "__main__":
    asyncio.run(main())