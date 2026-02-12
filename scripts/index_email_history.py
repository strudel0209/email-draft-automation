"""
Bulk Email History Indexer
==========================
One-time script to export past emails from the shared mailbox,
extract Q&A pairs (inbound question → outbound expert reply),
generate embeddings, and load them into Azure AI Search.

Deduplication strategy (two layers):
  1. Deterministic document ID from conversationId + round index
     → re-running is idempotent (Azure AI Search upserts on same ID).
  2. Semantic similarity check against already-indexed questions → skips Q&A
     pairs whose question is near-identical to an existing entry (cosine
     similarity ≥ DEDUP_SIMILARITY_THRESHOLD, default 0.92).

Usage:
    python scripts/index_email_history.py [--months 12] [--batch-size 100]
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import logging
import sys
from collections import defaultdict
from pathlib import Path

# Allow imports from project root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.config import cfg  # noqa: E402
from shared.graph_client import list_messages  # noqa: E402
from shared.openai_client import generate_embedding  # noqa: E402
from shared.search_client import (  # noqa: E402
    ensure_email_qa_index,
    find_similar_qa,
    upload_email_qa_docs,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def _html_to_plain(html: str) -> str:
    from bs4 import BeautifulSoup
    return BeautifulSoup(html, "html.parser").get_text(separator="\n", strip=True)


async def fetch_all_messages(folder: str, batch_size: int) -> list[dict]:
    """Page through all messages in a folder."""
    all_msgs: list[dict] = []
    skip = 0
    while True:
        batch = await list_messages(top=batch_size, skip=skip, folder=folder)
        if not batch:
            break
        for m in batch:
            all_msgs.append({
                "id": m.id,
                "subject": m.subject or "",
                "body": _html_to_plain(m.body.content) if m.body and m.body.content else "",
                "from": (m.from_.email_address.address if m.from_ and m.from_.email_address else ""),
                "date": m.received_date_time.isoformat() if m.received_date_time else "",
                "conversationId": m.conversation_id or "",
                "isDraft": m.is_draft or False,
            })
        skip += batch_size
        logger.info("Fetched %d messages from %s so far…", len(all_msgs), folder)
    return all_msgs


def pair_qa(inbox_msgs: list[dict], sent_msgs: list[dict]) -> list[dict]:
    """
    Match inbound questions (Inbox) with outbound answers (SentItems)
    using conversationId.

    Handles multi-round threads: if a thread has N inbound questions and
    M outbound replies, we pair them chronologically (Q1→A1, Q2→A2, …)
    up to min(N, M) pairs.  Each pair gets a deterministic ID derived from
    conversationId + round index, so re-running is idempotent and no
    Q&A round overwrites another.

    Returns a list of Q&A pair dicts ready for embedding and upload.
    """
    mailbox = cfg.shared_mailbox_address.lower()

    # Group by conversationId, separating inbound vs outbound
    inbound_by_conv: dict[str, list[dict]] = defaultdict(list)
    for m in inbox_msgs:
        if m["from"].lower() != mailbox:
            inbound_by_conv[m["conversationId"]].append(m)

    outbound_by_conv: dict[str, list[dict]] = defaultdict(list)
    for m in sent_msgs:
        outbound_by_conv[m["conversationId"]].append(m)

    # Sort each group chronologically so pairing is stable across runs
    for msgs in inbound_by_conv.values():
        msgs.sort(key=lambda m: m["date"])
    for msgs in outbound_by_conv.values():
        msgs.sort(key=lambda m: m["date"])

    pairs: list[dict] = []
    total_rounds = 0

    for conv_id, questions in inbound_by_conv.items():
        answers = outbound_by_conv.get(conv_id, [])
        if not answers:
            continue

        # Pair chronologically: Q1→A1, Q2→A2, ...
        # For each inbound question, find the first outbound reply that
        # came AFTER it (by date).  This handles interleaved timestamps
        # better than naive zip().
        used_answer_indices: set[int] = set()

        for q_idx, q in enumerate(questions):
            # Find the earliest unused answer that comes after this question
            best_a_idx: int | None = None
            for a_idx, a in enumerate(answers):
                if a_idx in used_answer_indices:
                    continue
                # Answer must come after the question (or at least not before)
                if a["date"] >= q["date"]:
                    best_a_idx = a_idx
                    break

            if best_a_idx is None:
                # No remaining answer for this question
                continue

            a = answers[best_a_idx]
            used_answer_indices.add(best_a_idx)

            # Deterministic ID: conversationId + round index
            # Using round index (not message IDs) so the ID is stable
            # even if Graph returns messages in slightly different order
            # across runs — the chronological sort above ensures consistency.
            round_key = f"{conv_id}:round:{q_idx}"
            doc_id = hashlib.sha256(round_key.encode("utf-8")).hexdigest()[:32]

            pairs.append({
                "id": doc_id,
                "questionText": f"{q['subject']}\n{q['body']}",
                "answerText": a["body"],
                "subject": q["subject"],
                "fromAddress": q["from"],
                "date": q["date"],
                "conversationId": conv_id,
            })
            total_rounds += 1

    multi_round_threads = sum(
        1 for conv_id in inbound_by_conv
        if conv_id in outbound_by_conv and len(inbound_by_conv[conv_id]) > 1
    )
    logger.info(
        "Paired %d Q&A rounds from %d threads (%d threads had multiple rounds).",
        total_rounds,
        len([c for c in inbound_by_conv if c in outbound_by_conv]),
        multi_round_threads,
    )
    return pairs


def embed_and_upload(pairs: list[dict], batch_size: int = 50) -> int:
    """
    Generate embeddings and upload to Azure AI Search in batches.

    For each pair:
      1. Generate embedding for the question text.
      2. Check if a semantically similar question already exists in the index
         (cosine similarity ≥ threshold).  If so, skip it.
      3. Upload the remaining (new, non-duplicate) pairs.
    """
    total_uploaded = 0
    total_skipped_semantic = 0

    for i in range(0, len(pairs), batch_size):
        batch = pairs[i : i + batch_size]
        to_upload: list[dict] = []

        for doc in batch:
            # Step 1: embed the question
            embedding = generate_embedding(doc["questionText"])
            doc["questionVector"] = embedding

            # Step 2: semantic dedup — check existing index
            existing = find_similar_qa(
                question_vector=embedding,
                exclude_id=doc["id"],  # don't match against self if already indexed
            )

            if existing is not None:
                total_skipped_semantic += 1
                logger.info(
                    "Semantic duplicate (sim=%.4f): SKIPPING '%s' — similar to existing '%s'",
                    existing["similarity"],
                    doc["subject"][:60],
                    existing.get("subject", "?")[:60],
                )
                continue

            to_upload.append(doc)

        if to_upload:
            count = upload_email_qa_docs(to_upload)
            total_uploaded += count
            logger.info(
                "Batch %d–%d: uploaded %d, skipped %d semantic duplicates",
                i, i + len(batch), count, len(batch) - len(to_upload),
            )
        else:
            logger.info(
                "Batch %d–%d: all %d pairs were semantic duplicates — nothing to upload",
                i, i + len(batch), len(batch),
            )

    logger.info(
        "Totals: %d uploaded, %d skipped as semantic duplicates.",
        total_uploaded, total_skipped_semantic,
    )
    return total_uploaded


async def main(months: int, batch_size: int) -> None:
    logger.info("=== Email History Indexer ===")
    logger.info(
        "Mailbox: %s  |  Look-back: %d months  |  Dedup threshold: %.2f",
        cfg.shared_mailbox_address, months, cfg.dedup_similarity_threshold,
    )

    # 1. Ensure index exists
    ensure_email_qa_index()

    # 2. Fetch inbox + sent items
    logger.info("Fetching Inbox messages…")
    inbox = await fetch_all_messages("Inbox", batch_size)
    logger.info("Fetching SentItems messages…")
    sent = await fetch_all_messages("SentItems", batch_size)

    logger.info("Total: %d inbox, %d sent", len(inbox), len(sent))

    # 3. Pair Q&A
    pairs = pair_qa(inbox, sent)
    if not pairs:
        logger.warning("No Q&A pairs found. Exiting.")
        return

    # 4. Embed, dedup & upload
    indexed = embed_and_upload(pairs, batch_size=50)
    logger.info("=== Done. Indexed %d Q&A pairs. ===", indexed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Bulk-index email history into Azure AI Search.")
    parser.add_argument("--months", type=int, default=12, help="How many months of history to index.")
    parser.add_argument("--batch-size", type=int, default=100, help="Graph API page size.")
    args = parser.parse_args()

    asyncio.run(main(args.months, args.batch_size))
