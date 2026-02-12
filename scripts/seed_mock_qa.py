# filepath: /workspaces/ABB-Email Automation/scripts/seed_mock_qa.py
"""
Seed the email-qa-index with mock Q&A pairs for testing.

Uses the EXISTING shared modules:
  - shared.config.cfg           → index names, endpoints
  - shared.search_client        → ensure_email_qa_index(), upload_email_qa_docs(), find_similar_qa()
  - shared.openai_client        → generate_embedding()

Run:
    python scripts/seed_mock_qa.py
"""

from __future__ import annotations

import hashlib
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.config import cfg
from shared.openai_client import generate_embedding
from shared.search_client import ensure_email_qa_index, find_similar_qa, upload_email_qa_docs

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Mock Q&A pairs — designed around the MSI Creator Z17 HX Studio manual
# ---------------------------------------------------------------------------

MOCK_QA_PAIRS: list[dict] = [
    {
        "conversationId": "mock-conv-001",
        "round": 0,
        "subject": "MSI Creator Z17 HX Studio - RAM Upgrade Question",
        "questionText": (
            "MSI Creator Z17 HX Studio - RAM Upgrade Question\n"
            "Hi Support Team,\n\n"
            "I recently purchased the MSI Creator Z17 HX Studio and I want to upgrade "
            "the RAM. Can you tell me what is the maximum RAM supported and what type of "
            "memory modules I need to buy?\n\n"
            "Also, is upgrading the RAM something I can do myself, or does it void the warranty?"
        ),
        "answerText": (
            "Hi,\n\nThank you for reaching out! The MSI Creator Z17 HX Studio supports "
            "up to 64GB of DDR5 RAM across 2 SO-DIMM slots. You'll need DDR5-4800MHz "
            "SO-DIMM modules.\n\n"
            "Regarding warranty: You can upgrade the RAM yourself. MSI considers RAM and "
            "storage upgrades as user-serviceable parts, so it does NOT void your warranty. "
            "However, any damage caused during the upgrade process would not be covered.\n\n"
            "Steps:\n"
            "1. Power off the laptop and disconnect all cables\n"
            "2. Remove the bottom panel screws (Phillips head #1)\n"
            "3. The RAM slots are accessible once the bottom panel is removed\n"
            "4. Insert the new modules at a 30-degree angle and press down until clips engage\n\n"
            "Best regards,\nSupport Team"
        ),
        "fromAddress": "john.customer@contoso.com",
        "date": "2025-01-15T10:30:00Z",
    },
    {
        "conversationId": "mock-conv-002",
        "round": 0,
        "subject": "Battery not charging past 80% - MSI Creator Z17",
        "questionText": (
            "Battery not charging past 80% - MSI Creator Z17\n"
            "Hello,\n\nMy MSI Creator Z17 HX Studio battery won't charge past 80%. "
            "I've tried different chargers and outlets. Is the battery defective?"
        ),
        "answerText": (
            "Hi,\n\nThis is actually expected behavior! MSI laptops come with a Battery "
            "Health feature called 'Best for Battery' mode in MSI Center. This limits "
            "charging to 80% to extend the battery's lifespan.\n\n"
            "To change this:\n"
            "1. Open MSI Center (pre-installed)\n"
            "2. Go to 'General Settings' > 'Battery'\n"
            "3. You'll see three modes:\n"
            "   - Best for Mobility (charges to 100%)\n"
            "   - Balanced (charges to 90%)\n"
            "   - Best for Battery (charges to 80%) ← current setting\n"
            "4. Select 'Best for Mobility' if you want full charge\n\n"
            "Note: Keeping 'Best for Battery' is recommended if your laptop is mostly plugged in.\n\n"
            "Best,\nSupport Team"
        ),
        "fromAddress": "alice.user@contoso.com",
        "date": "2025-02-03T08:15:00Z",
    },
    {
        "conversationId": "mock-conv-003",
        "round": 0,
        "subject": "Connecting dual external monitors to Creator Z17 HX Studio",
        "questionText": (
            "Connecting dual external monitors to Creator Z17 HX Studio\n"
            "Hi,\n\nI'm a graphic designer and I need to connect two external 4K monitors "
            "to my MSI Creator Z17 HX Studio. What ports should I use and will both monitors "
            "run at 4K 60Hz simultaneously while also using the built-in display?"
        ),
        "answerText": (
            "Hi,\n\nThe MSI Creator Z17 HX Studio is excellent for multi-monitor setups.\n\n"
            "Available video output ports:\n"
            "- 1x HDMI 2.1 (supports 4K@120Hz or 8K@60Hz)\n"
            "- 1x Thunderbolt 4 / USB-C (supports DisplayPort Alt Mode, 4K@60Hz)\n"
            "- 1x USB-C 3.2 Gen2 (supports DisplayPort Alt Mode, 4K@60Hz)\n\n"
            "For your setup (two external 4K@60Hz + built-in display):\n"
            "1. Connect Monitor 1 via HDMI 2.1 → 4K@60Hz ✓\n"
            "2. Connect Monitor 2 via Thunderbolt 4 using USB-C to DP cable → 4K@60Hz ✓\n"
            "3. Built-in display continues to work normally ✓\n\n"
            "The NVIDIA RTX GPU can drive all three displays simultaneously.\n\n"
            "Best,\nSupport Team"
        ),
        "fromAddress": "bob.designer@contoso.com",
        "date": "2025-02-20T16:00:00Z",
    },
    {
        "conversationId": "mock-conv-004",
        "round": 0,
        "subject": "BIOS Update Procedure for Creator Z17 HX Studio",
        "questionText": (
            "BIOS Update Procedure for Creator Z17 HX Studio\n"
            "Hello Support,\n\nWe have a fleet of 15 MSI Creator Z17 HX Studio laptops. "
            "We need to update the BIOS on all of them. What is the safest procedure? "
            "Can it be done remotely or does it require physical access?\n"
            "Also, is there any risk of bricking the laptop during BIOS update?"
        ),
        "answerText": (
            "Hi,\n\nBIOS updates should be done carefully, especially across a fleet.\n\n"
            "Prerequisites:\n"
            "- Laptop must be connected to AC power (do NOT update on battery)\n"
            "- Battery should be at least 50% charged\n"
            "- Close all running applications\n"
            "- Disable BitLocker temporarily if enabled\n\n"
            "Update Procedure:\n"
            "1. Download the latest BIOS from https://www.msi.com/Laptop/Creator-Z17-HX-Studio/support\n"
            "2. Extract the ZIP to a USB drive (FAT32 formatted)\n"
            "3. Restart and enter BIOS (press DEL during boot)\n"
            "4. Navigate to 'Advanced' > 'UEFI BIOS Update'\n"
            "5. Select the BIOS file from the USB drive\n"
            "6. Confirm and DO NOT interrupt the process\n"
            "7. Laptop will restart automatically when complete\n\n"
            "Risk of bricking is very low if you follow these steps. For 15 laptops, "
            "I recommend updating 1-2 first as a pilot.\n\n"
            "Best regards,\nSupport Team"
        ),
        "fromAddress": "carlos.admin@contoso.com",
        "date": "2025-03-10T11:00:00Z",
    },
    {
        "conversationId": "mock-conv-005",
        "round": 0,
        "subject": "Thermal throttling during video rendering",
        "questionText": (
            "Thermal throttling during video rendering\n"
            "Hi,\n\nWhen I render 4K video in DaVinci Resolve on my MSI Creator Z17 HX Studio, "
            "the CPU temperature hits 95°C and the laptop slows down significantly after about "
            "20 minutes. Is this normal? What can I do about it?"
        ),
        "answerText": (
            "Hi,\n\nThe i9 processor can run hot under sustained workloads. 95°C is within "
            "Intel's Tjunction spec (100°C), but throttling is expected. Here's what you can do:\n\n"
            "1. MSI Center: Switch to 'High Performance' mode for max fan speed\n"
            "2. Cooler Boost: Press Fn+F8 to activate maximum fan RPM\n"
            "3. Elevate the laptop: Use a laptop stand or cooling pad (reduces temps 5-10°C)\n"
            "4. Undervolt the CPU: Using MSI Center or Intel XTU, apply -50mV to -80mV\n"
            "5. Clean the vents: Use compressed air on intake and exhaust vents\n"
            "6. Ambient temperature: Keep room below 25°C\n"
            "7. DaVinci Resolve: Enable GPU-accelerated rendering in Preferences > Memory and GPU\n\n"
            "Best,\nSupport Team"
        ),
        "fromAddress": "diana.creator@contoso.com",
        "date": "2025-03-25T09:00:00Z",
    },
    {
        "conversationId": "mock-conv-006",
        "round": 0,
        "subject": "MSI Creator Z17 - WiFi keeps disconnecting",
        "questionText": (
            "MSI Creator Z17 - WiFi keeps disconnecting\n"
            "Hello,\n\nMy MSI Creator Z17 HX Studio keeps dropping the WiFi connection "
            "every 15-20 minutes. I have to toggle WiFi off and on to reconnect. "
            "This doesn't happen with my other laptops on the same network. "
            "I'm on Windows 11 with the latest updates."
        ),
        "answerText": (
            "Hi,\n\nThis is often caused by the power management settings for the WiFi adapter. "
            "Try these steps:\n\n"
            "1. Open Device Manager > Network adapters\n"
            "2. Right-click your Intel WiFi adapter > Properties\n"
            "3. Go to 'Power Management' tab\n"
            "4. UNCHECK 'Allow the computer to turn off this device to save power'\n"
            "5. Click OK\n\n"
            "Also in MSI Center:\n"
            "- Make sure you're NOT in 'Silent' mode (reduces network adapter power)\n"
            "- Switch to 'Balanced' or 'High Performance'\n\n"
            "If the issue persists, download the latest WiFi driver from:\n"
            "https://www.msi.com/Laptop/Creator-Z17-HX-Studio/support > Drivers > Wireless LAN\n\n"
            "Let me know if this helps.\n\n"
            "Best,\nSupport Team"
        ),
        "fromAddress": "emma.user@contoso.com",
        "date": "2025-04-05T13:30:00Z",
    },
    {
        "conversationId": "mock-conv-007",
        "round": 0,
        "subject": "Can I use USB-C charger instead of the original adapter?",
        "questionText": (
            "Can I use USB-C charger instead of the original adapter?\n"
            "Hi team,\n\nThe original power adapter for my MSI Creator Z17 HX Studio is "
            "quite bulky for travel. Can I use a USB-C PD charger instead? If so, what "
            "wattage do I need? Will it charge as fast as the original adapter?"
        ),
        "answerText": (
            "Hi,\n\nYes, the MSI Creator Z17 HX Studio supports USB-C Power Delivery "
            "charging through the Thunderbolt 4 port. However, there are some caveats:\n\n"
            "- The original adapter is 240W for full performance under load\n"
            "- USB-C PD chargers max out at 100W (USB PD 3.0) or 240W (USB PD 3.1 EPR)\n"
            "- A 100W USB-C PD charger will charge the laptop slowly and may not keep up "
            "during heavy workloads (rendering, gaming)\n"
            "- For light tasks (browsing, email, document editing), a 100W USB-C charger "
            "works fine and will charge adequately\n\n"
            "Recommendation for travel:\n"
            "- Get a 100W GaN USB-C PD charger (compact and lightweight) for light work\n"
            "- Bring the original adapter if you plan to do heavy rendering\n\n"
            "Note: Only the Thunderbolt 4 port supports PD charging — the other USB-C port "
            "does NOT support charging input.\n\n"
            "Best,\nSupport Team"
        ),
        "fromAddress": "frank.traveler@contoso.com",
        "date": "2025-04-12T09:15:00Z",
    },
]


def _make_doc_id(conversation_id: str, round_idx: int) -> str:
    """
    Replicate the exact same ID scheme used by index_email_history.py pair_qa():
        sha256("{conversationId}:round:{round_idx}")[:32]
    This ensures if you later run the real indexer it upserts cleanly.
    """
    round_key = f"{conversation_id}:round:{round_idx}"
    return hashlib.sha256(round_key.encode("utf-8")).hexdigest()[:32]


def main() -> None:
    print("=" * 60)
    print(f"SEEDING email-qa-index ('{cfg.search_email_index}')")
    print(f"with {len(MOCK_QA_PAIRS)} mock Q&A pairs")
    print("=" * 60)

    # 1. Ensure the index exists (uses your existing function)
    print("\n📋 Ensuring index exists...")
    ensure_email_qa_index()

    # 2. Build documents with embeddings
    docs_to_upload: list[dict] = []
    skipped_semantic = 0

    for i, pair in enumerate(MOCK_QA_PAIRS):
        doc_id = _make_doc_id(pair["conversationId"], pair["round"])
        print(f"\n[{i+1}/{len(MOCK_QA_PAIRS)}] {pair['subject'][:55]}...")
        print(f"  ID: {doc_id}")

        # Generate embedding via your existing shared.openai_client
        print("  Generating embedding...")
        embedding = generate_embedding(pair["questionText"])
        print(f"  Embedding: {len(embedding)} dims")

        # Semantic dedup via your existing shared.search_client.find_similar_qa()
        existing = find_similar_qa(
            question_vector=embedding,
            exclude_id=doc_id,
        )

        if existing is not None:
            skipped_semantic += 1
            print(
                f"  ⏭️  SKIPPED — semantic duplicate (sim={existing['similarity']:.4f}) "
                f"of '{existing.get('subject', '?')[:50]}'"
            )
            continue

        doc = {
            "id": doc_id,
            "questionText": pair["questionText"],
            "answerText": pair["answerText"],
            "questionVector": embedding,
            "subject": pair["subject"],
            "fromAddress": pair["fromAddress"],
            "date": pair["date"],
            "conversationId": pair["conversationId"],
        }
        docs_to_upload.append(doc)

        # Throttle OpenAI calls
        time.sleep(0.3)

    # 3. Upload via your existing shared.search_client.upload_email_qa_docs()
    if docs_to_upload:
        print(f"\n📤 Uploading {len(docs_to_upload)} documents...")
        count = upload_email_qa_docs(docs_to_upload)
        print(f"✅ Uploaded {count} documents")
    else:
        print("\n⚠️  No new documents to upload (all were semantic duplicates)")

    print(f"\n📊 Summary: {len(docs_to_upload)} uploaded, {skipped_semantic} skipped (dedup)")

    # 4. Quick verification — search for a known topic
    print("\n" + "=" * 60)
    print("VERIFICATION — test search")
    print("=" * 60)

    import asyncio
    from shared.search_client import search_email_qa

    test_queries = [
        "How to upgrade memory in my laptop?",
        "Battery won't charge fully",
        "overheating while rendering video",
    ]

    for query in test_queries:
        print(f"\n🔍 '{query}'")
        vec = generate_embedding(query)
        results = asyncio.run(search_email_qa(query, vec, top_k=2))
        for j, r in enumerate(results):
            print(f"   {j+1}. {r.get('subject', 'N/A')}")
            print(f"      Answer preview: {r.get('answerText', '')[:80]}...")

    print("\n🎉 Email Q&A seeding complete!")


if __name__ == "__main__":
    main()