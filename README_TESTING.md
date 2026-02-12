# Testing Guide — AI-Assisted Email Automation

> **End-to-end local testing playbook** for the RAG pipeline, semantic reranking,
> draft reply creation, and feedback loop.

---

## Table of Contents

1. [Prerequisites](#1-prerequisites)
2. [Environment Validation](#2-environment-validation)
3. [Data Seeding](#3-data-seeding)
   - 3.1 [Seed Mock Email Q&A](#31-seed-mock-email-qa)
   - 3.2 [Ingest PDF Product Manuals](#32-ingest-pdf-product-manuals)
4. [Test 1 — RAG Pipeline (No Outlook Required)](#4-test-1--rag-pipeline-no-outlook-required)
   - 4.1 [What It Tests](#41-what-it-tests)
   - 4.2 [Running the Test](#42-running-the-test)
   - 4.3 [Understanding the Output](#43-understanding-the-output)
   - 4.4 [Test Cases Explained](#44-test-cases-explained)
   - 4.5 [Semantic Reranker Score Filtering](#45-semantic-reranker-score-filtering)
   - 4.6 [Expected LLM Output Format](#46-expected-llm-output-format)
5. [Test 2 — Draft Reply Creation (Requires Outlook)](#5-test-2--draft-reply-creation-requires-outlook)
   - 5.1 [What It Tests](#51-what-it-tests)
   - 5.2 [Sending a Test Email](#52-sending-a-test-email)
   - 5.3 [Running the Test](#53-running-the-test)
   - 5.4 [Expected Output](#54-expected-output)
   - 5.5 [Verifying in Outlook](#55-verifying-in-outlook)
6. [Test 3 — Feedback Loop](#6-test-3--feedback-loop)
   - 6.1 [What It Tests](#61-what-it-tests)
   - 6.2 [Triggering the Feedback Loop](#62-triggering-the-feedback-loop)
   - 6.3 [Verifying the Index Was Updated](#63-verifying-the-index-was-updated)
7. [Semantic Reranker Tuning Guide](#7-semantic-reranker-tuning-guide)
   - 7.1 [How Scores Work](#71-how-scores-work)
   - 7.2 [Separate Thresholds per Index](#72-separate-thresholds-per-index)
   - 7.3 [Tuning Process](#73-tuning-process)
8. [Citations and References in LLM Output](#8-citations-and-references-in-llm-output)
9. [Troubleshooting](#9-troubleshooting)
10. [Full Test Sequence (Checklist)](#10-full-test-sequence-checklist)

---

## 1. Prerequisites

| Requirement | How to Verify |
|---|---|
| Python 3.11+ | `python3 --version` |
| Project dependencies installed | `pip install -r requirements.txt` |
| `local.settings.json` configured | File exists at project root with all env vars |
| Azure OpenAI deployed | GPT-4.1 + text-embedding-3-small models |
| Azure AI Search (S1 tier) | Required for semantic ranking |
| Entra ID App Registration | With `Mail.Read`, `Mail.ReadWrite`, `Mail.Send` application permissions |
| Shared mailbox accessible | Graph API can read/write to the configured mailbox |
| PDF manuals in `test_data/manuals/` | At least one MSI Creator Z17 HX Studio PDF |

### Install dependencies

```bash
pip install -r requirements.txt
```

### Verify `local.settings.json` exists

```bash
cat local.settings.json | python3 -c "import json,sys; d=json.load(sys.stdin); print(f'✅ {len(d[\"Values\"])} settings loaded')"
```

Key settings to verify:

| Setting | Purpose |
|---|---|
| `AZURE_TENANT_ID` | Entra ID tenant |
| `AZURE_CLIENT_ID` / `AZURE_CLIENT_SECRET` | App registration credentials |
| `SHARED_MAILBOX_ADDRESS` | e.g. `admin@MngEnvMCAP016522.onmicrosoft.com` |
| `SHARED_MAILBOX_USER_ID` | Object ID of the mailbox user |
| `AZURE_OPENAI_ENDPOINT` / `AZURE_OPENAI_API_KEY` | OpenAI connectivity |
| `AZURE_SEARCH_ENDPOINT` / `AZURE_SEARCH_API_KEY` | AI Search connectivity |
| `SEARCH_MIN_RERANKER_SCORE_EMAIL` | Default: `2.0` |
| `SEARCH_MIN_RERANKER_SCORE_MANUALS` | Default: `2.5` |

---

## 2. Environment Validation

Before running any tests, validate that all Azure services are reachable:

```bash
python3 scripts/validate_env.py
```

### Expected output

```
==============================================================
ENVIRONMENT VALIDATION
==============================================================

📋 1. Checking Config...
   ✅ Tenant ID:            babcd128...
   ✅ Client ID:            f8268e2d...
   ✅ Mailbox:              admin@MngEnvMCAP016522.onmicrosoft.com
   ✅ OpenAI Endpoint:      https://oai-email-xxx.openai.azure.com/
   ✅ Search Endpoint:      https://srch-email-xxx.search.windows.net
   ✅ Email QA Index:       email-qa-index
   ✅ Manuals Index:        product-manuals-index
   ✅ Dedup Threshold:      0.92

📋 2. Checking Azure OpenAI...
   ✅ Embedding works — 1536 dimensions
   ✅ Chat works — response: 'OK'

📋 3. Checking Azure AI Search...
   ✅ Connected — found 2 index(es): ['email-qa-index', 'product-manuals-index']
   ✅ 'email-qa-index' exists — 7 document(s)
   ✅ 'product-manuals-index' exists — 42 document(s)

📋 4. Checking Microsoft Graph API...
   ✅ Mailbox accessible
      Folder: Inbox
      Total items: 5
      Unread items: 2

==============================================================
SUMMARY
==============================================================
  ✅ Config
  ✅ OpenAI
  ✅ AI Search
  ✅ Graph API

🎉 All checks passed. Ready to test.
```

### What to do if checks fail

| Check | Common Fix |
|---|---|
| Config | Ensure `local.settings.json` has all required keys |
| OpenAI | Verify endpoint URL ends with `/`, check API key, ensure models are deployed |
| AI Search | Check endpoint URL, verify API key, run seeding scripts (Step 3) |
| Graph API | Verify `SHARED_MAILBOX_USER_ID` is correct, check app permissions have admin consent |

---

## 3. Data Seeding

The RAG pipeline needs data in both search indexes before testing.

### 3.1 Seed Mock Email Q&A

Seeds 7 mock Q&A pairs into the `email-qa-index`, covering topics like
RAM upgrades, battery health, dual monitors, BIOS updates, thermal throttling,
WiFi issues, and USB-C charging.

```bash
python3 scripts/seed_mock_qa.py
```

#### Expected output

```
============================================================
SEEDING email-qa-index ('email-qa-index')
with 7 mock Q&A pairs
============================================================

📋 Ensuring index exists...

[1/7] MSI Creator Z17 HX Studio - RAM Upgrade Question...
  ID: a1b2c3d4e5f6...
  Generating embedding...
  Embedding: 1536 dims

[2/7] Battery not charging past 80% - MSI Creator Z17...
  ...

📤 Uploading 7 documents...
✅ Uploaded 7 documents

📊 Summary: 7 uploaded, 0 skipped (dedup)

VERIFICATION — test search
🔍 'How to upgrade memory in my laptop?'
   1. MSI Creator Z17 HX Studio - RAM Upgrade Question
      Answer preview: Hi, Thank you for reaching out! The MSI Creator Z17 HX Studio supports...

🎉 Email Q&A seeding complete!
```

#### Deduplication behavior

If you re-run `seed_mock_qa.py`, the semantic dedup layer detects that
identical Q&A pairs already exist (similarity ≥ 0.92) and skips them:

```
[1/7] MSI Creator Z17 HX Studio - RAM Upgrade Question...
  ⏭️  SKIPPED — semantic duplicate (sim=0.9987) of 'MSI Creator Z17 HX Studio - RAM Upgrade Question'

📊 Summary: 0 uploaded, 7 skipped (dedup)
```

### 3.2 Ingest PDF Product Manuals

Place your PDF manual(s) in `test_data/manuals/`, then run:

```bash
# Ensure the directory exists
mkdir -p test_data/manuals

# Copy your PDF(s) there
# e.g.: cp ~/Downloads/MSI_Creator_Z17_HX_Studio_Manual.pdf test_data/manuals/

# Run ingestion
python3 scripts/ingest_pdf_manuals.py
```

#### Expected output

```
============================================================
PDF MANUAL INGESTION → 'product-manuals-index'
============================================================

📚 Found 1 PDF(s):
   - MSI_Creator_Z17_HX_Studio.pdf → 'MSI Creator Z17 HX Studio'

📋 Ensuring index 'product-manuals-index' exists...

📄 Processing: MSI_Creator_Z17_HX_Studio.pdf (MSI Creator Z17 HX Studio)
   Extracted 52 pages
   Created 38 chunks
   Embedding chunk 1/38 ...
   ...
   Embedding chunk 38/38 ...

📤 Uploading 38 total chunks...
Uploaded 38/38 chunks to 'product-manuals-index'.

🎉 Done. Uploaded 38 chunks from 1 PDF(s).
```

#### Index fields created

| Field | Type | Purpose |
|---|---|---|
| `chunk_id` | String (key) | Deterministic hash from filename + chunk index |
| `title` | String | e.g. `MSI Creator Z17 HX Studio — Section (page 48)` |
| `chunk` | String | Actual text content of the chunk |
| `product_name` | String | e.g. `MSI Creator Z17 HX Studio` |
| `page_numbers` | String | e.g. `48` or `12-13` |
| `source_file` | String | e.g. `MSI_Creator_Z17_HX_Studio.pdf` |
| `contentVector` | Vector (1536) | Embedding for hybrid search |

---

## 4. Test 1 — RAG Pipeline (No Outlook Required)

### 4.1 What It Tests

The `test_rag_pipeline.py` script simulates what `process_email._handle_new_email()`
does, **without** requiring Graph API, webhooks, or Outlook:

```
Simulated email (subject + body)
        │
        ├─► generate_embedding()          → 1536-dim vector
        │
        ├─► search_email_qa()             → past Q&A matches (with reranker filtering)
        ├─► search_product_manuals()      → manual chunk matches (with reranker filtering)
        │
        └─► generate_reply()              → AI-drafted HTML reply with citations
```

### 4.2 Running the Test

```bash
python3 scripts/test_rag_pipeline.py
```

### 4.3 Understanding the Output

The script prints a detailed header showing which thresholds are active:

```
======================================================================
RAG PIPELINE TEST — simulating process_email._handle_new_email()
Email Q&A index:  email-qa-index
Manuals index:    product-manuals-index
Chat deployment:  gpt-4.1
Embed deployment: text-embedding-3-small
Min reranker score (email):   2.0          ◄── Filtering threshold for Q&A index
Min reranker score (manuals): 2.5          ◄── Filtering threshold for manuals index
======================================================================
```

For each test case, you'll see:

```
══════════════════════════════════════════════════════════════════════
TEST 2: Variation of known issue (battery charging)
══════════════════════════════════════════════════════════════════════
  Subject: My MSI laptop won't fully charge - stuck at 80%
  Body:    Hello, My MSI Creator Z17 HX Studio laptop battery seems stuck at 80%...

  🧠 Generating embedding...
     ✅ 1536 dimensions

  🔍 Searching both indexes...
     Email Q&A hits: 1  (min_score=2.0)           ◄── Only results above 2.0
       1. [reranker=3.0393] Battery not charging past 80% - MSI Creator Z17
          Answer: Hi, This is actually expected behavior! MSI laptops come with a Batte...
     Manual hits: 1  (min_score=2.5)               ◄── Only results above 2.5
       1. [reranker=2.8706] MSI Creator Z17 HX Studio — Section (page 48)
          Source: MSI_Creator_Z17_HX_Studio.pdf, page 48
          Chunk: otebook with an Apple Certified Charging Cable and activate MSI Cente...

  ✍️  Generating AI reply...

  📬 AI-GENERATED REPLY:
  ────────────────────────────────────────────────────────────
  Dear Frustrated User,
  ...
  ────────────────────────────────────────────────────────────
```

### 4.4 Test Cases Explained

| Test | Label | Expected Q&A Hits | Expected Manual Hits | What It Validates |
|---|---|---|---|---|
| **1** | Direct tribal knowledge match (RAM upgrade) | 1 (RAM Upgrade, score ~2.8+) | 0–2 | Strong Q&A match; manual may or may not pass 2.5 threshold |
| **2** | Variation of known issue (battery charging) | 1 (Battery 80%, score ~3.0) | 0–1 (page 48 battery section) | Q&A rephrase matching; manual citation for battery settings |
| **3** | Manual-heavy question (port specifications) | 0–1 (dual monitors, lower score) | 1–3 (port/connectivity pages) | Primarily uses manual chunks; should produce detailed port list |
| **4** | Combined tribal + manual (overheating + monitors) | 1–2 (thermal + monitors) | 1–3 | Both knowledge sources used; reply should address both issues |
| **5** | Edge case — no strong match expected | 0 | 0 | **All results filtered out** by reranker thresholds; LLM should honestly say it lacks information |

### 4.5 Semantic Reranker Score Filtering

Azure AI Search's semantic reranker scores results on a **0 to 4 scale**:

| Score Range | Meaning | Example |
|---|---|---|
| **3.0 – 4.0** | Strong semantic match | "Battery not charging past 80%" matching "laptop won't fully charge" |
| **2.5 – 3.0** | Moderate match | Manual chunk about battery health matching battery question |
| **2.0 – 2.5** | Weak match | Table-of-contents page matching a specific technical question |
| **0.0 – 2.0** | Irrelevant | "WiFi disconnecting" matching "install Linux" |

#### Why separate thresholds?

The two indexes have different content characteristics:

| Index | Content Type | Score Distribution | Threshold |
|---|---|---|---|
| `email-qa-index` | Well-structured Q&A text, 7 focused documents | Scores spread widely (1.5–3.5) | **2.0** — filters clearly irrelevant matches |
| `product-manuals-index` | Mixed quality chunks (TOC pages, feature lists, actual content) | Scores cluster tightly (2.0–2.5) for weak matches | **2.5** — filters TOC/index page junk |

#### Configuration

Thresholds are set in `local.settings.json`:

```json
{
  "Values": {
    "SEARCH_MIN_RERANKER_SCORE_EMAIL": "2.0",
    "SEARCH_MIN_RERANKER_SCORE_MANUALS": "2.5"
  }
}
```

These are loaded by `shared/config.py` into:

- `cfg.search_min_reranker_score_email`
- `cfg.search_min_reranker_score_manuals`

And used in `shared/search_client.py`:

- `search_email_qa()` passes `min_score=cfg.search_min_reranker_score_email`
- `search_product_manuals()` passes `min_score=cfg.search_min_reranker_score_manuals`

The filtering happens inside `hybrid_search()`:

```python
reranker_score = doc.get("@search.reranker_score")
raw_score = doc.get("@search.score", 0.0)
score = reranker_score if reranker_score is not None else raw_score

if min_score is not None and score < min_score:
    continue  # Filtered out
```

### 4.6 Expected LLM Output Format

The AI-generated reply should follow these rules (defined in `SYSTEM_PROMPT`
in `shared/openai_client.py`):

#### Inline citations

When using information from past Q&A:

```
The MSI Creator Z17 HX Studio supports up to 64GB of DDR5 RAM [Based on previous support case].
```

When using information from product documentation:

```
The laptop features an HDMI 2.1 port [Source: MSI Creator Z17 HX Studio — Section (page 12), page 12].
```

When a sentence uses both sources:

```
The battery limit is controlled by MSI Center [Based on previous support case],
which offers three charging modes [Source: MSI Creator Z17 HX Studio — Section (page 48), page 48].
```

#### References section (at the end of the reply)

Only appears when product documentation was cited:

```html
<hr>
<p><b>References:</b></p>
<ul>
  <li>MSI Creator Z17 HX Studio — Section (page 48), page 48 (MSI_Creator_Z17_HX_Studio.pdf)</li>
</ul>
```

#### Edge case (no strong match — Test 5)

When no relevant context is found (all results filtered by reranker threshold),
the LLM should respond honestly:

```
Dear Customer,

Thank you for your inquiry regarding dual-booting Ubuntu 24.04
on your MSI Creator Z17 HX Studio.

Unfortunately, the available product documentation and our support
knowledge base do not contain specific information about Linux
compatibility for this model. We cannot confirm whether there are
known issues with WiFi or GPU drivers on Linux.

We recommend:
- Checking MSI's official support forums
- Consulting the Ubuntu hardware compatibility lists
- ...

Best regards,
Support Team
```

**No citations should appear** since no context was used.

---

## 5. Test 2 — Draft Reply Creation (Requires Outlook)

### 5.1 What It Tests

The `test_draft_reply.py` script runs the **complete end-to-end flow**,
identical to what happens when a Graph webhook fires in production:

```
Real email in Inbox
        │
        ├─► Read email via Graph API
        ├─► RAG pipeline (embed → search → generate)
        ├─► Graph API: POST createReply (creates draft in thread)
        ├─► Graph API: PATCH draft body (AI reply + yellow banner)
        │
        └─► Draft appears in Outlook Drafts folder
```

### 5.2 Sending a Test Email

From a **different email account** (personal email, phone, another M365 account),
send an email to the shared mailbox:

```
To:      admin@MngEnvMCAP016522.onmicrosoft.com
Subject: How to upgrade RAM on my MSI Creator Z17 HX Studio?
Body:    Hi, what type of RAM does it take? What's the maximum?
         Can I do it myself?
```

Wait ~30 seconds for delivery.

**Test email suggestions** for different scenarios:

| Scenario | Subject | Body |
|---|---|---|
| Strong Q&A match | `How to upgrade RAM on my MSI Creator Z17 HX Studio?` | `Hi, what type of RAM does it take?` |
| Manual-heavy | `Complete port list for MSI Creator Z17 HX Studio` | `How many USB-A ports? Thunderbolt? SD card?` |
| Edge case | `Can I install Linux on the MSI Creator Z17?` | `Any known issues with WiFi or GPU drivers?` |
| Battery issue | `My MSI laptop won't fully charge - stuck at 80%` | `Is the battery defective? Should I return it?` |

### 5.3 Running the Test

```bash
python3 scripts/test_draft_reply.py
```

The script will:

1. **Fetch** unread inbound emails from the Inbox
2. **Select** the most recent unread email
3. **Run** the full RAG pipeline with score logging
4. **Show** the generated reply preview
5. **Ask for confirmation** before creating the draft (type `yes`)
6. **Create** the draft reply via Graph API
7. **Verify** the draft exists and contains the banner + citations

### 5.4 Expected Output

```
======================================================================
DRAFT REPLY TEST — Full End-to-End
Mailbox: admin@MngEnvMCAP016522.onmicrosoft.com
Min reranker (email):   2.0
Min reranker (manuals): 2.5
======================================================================

📧 Fetching recent Inbox messages...

📬 Found 1 unread inbound email(s):
   1. How to upgrade RAM on my MSI Creator Z17 HX Studio?  (from: user@example.com)

🎯 Processing email:
   Message ID: AAMkADJiZmJjM2E4LTU5MDEtNGE2OS...
   From:       user@example.com
   Subject:    How to upgrade RAM on my MSI Creator Z17 HX Studio?
   Body:       Hi, what type of RAM does it take?...

🧠 Generating embedding...
   ✅ 1536 dimensions

🔍 Searching knowledge sources...
   Email Q&A hits: 1  (min_score=2.0)
     1. [reranker=2.8770] MSI Creator Z17 HX Studio - RAM Upgrade Question
   Manual hits:   0  (min_score=2.5)

✍️  Generating AI reply...

────────────────────────────────────────────────────────────
GENERATED REPLY (plain text preview):
────────────────────────────────────────────────────────────
Dear Customer,
The MSI Creator Z17 HX Studio supports up to 64GB of DDR5 RAM
across 2 SO-DIMM slots [Based on previous support case]...
────────────────────────────────────────────────────────────

💾 Create this as a draft reply in the mailbox?
   This will:
   1. Call Graph API: POST createReply on message AAMkADJiZmJj...
   2. Prepend the '⚠️ AI-SUGGESTED REPLY — Please review before sending' banner
   3. Set the draft body to the AI-generated HTML reply
   4. The draft will appear in: Outlook → Drafts folder

   Type 'yes' to create the draft: yes

📤 Creating draft reply via Graph API...
   ✅ Draft created successfully!
   Draft ID: AAMkADJiZmJjM2E4LTU5MDEtNGE2OS...

🔍 Verifying draft in Drafts folder...
   ✅ Draft verified!
      Subject:  Re: How to upgrade RAM on my MSI Creator Z17 HX Studio?
      Is Draft: True
      To:       user@example.com
      Banner:   ✅ Present
      Citations: ⚠️  No References section        ◄── Expected when only Q&A was used

📂 Current drafts in mailbox:
   1. Re: How to upgrade RAM on my MSI Creator Z17 HX Studio?

======================================================================
🎉 DONE!
======================================================================

📌 Next steps:
   1. Open Outlook (https://outlook.office.com)
   2. Navigate to the shared mailbox: admin@MngEnvMCAP016522.onmicrosoft.com
   3. Go to the Drafts folder
   4. Open the draft reply
   5. You should see the yellow '⚠️ AI-SUGGESTED REPLY' banner at the top
   6. Review the AI-generated reply and citations
   7. Edit if needed, then click Send
```

### 5.5 Verifying in Outlook

1. Open https://outlook.office.com
2. Sign in as `admin@MngEnvMCAP016522.onmicrosoft.com`
3. Navigate to the **Drafts** folder
4. Open the draft reply — you should see:

```
┌─────────────────────────────────────────────────────────┐
│ ⚠️ AI-SUGGESTED REPLY — Please review before sending    │
│ (yellow background, left border)                         │
├─────────────────────────────────────────────────────────┤
│                                                          │
│ Dear Customer,                                           │
│                                                          │
│ The MSI Creator Z17 HX Studio supports up to 64GB of    │
│ DDR5 RAM across 2 SO-DIMM slots [Based on previous      │
│ support case]. You'll need DDR5-4800MHz SO-DIMM          │
│ modules [Based on previous support case].                │
│                                                          │
│ You can upgrade the RAM yourself — MSI considers RAM     │
│ and storage upgrades as user-serviceable parts [Based    │
│ on previous support case].                               │
│ ...                                                      │
│                                                          │
│ (If manual chunks were used:)                            │
│ ─────────────────────────────────────────────            │
│ References:                                              │
│ • MSI Creator Z17 HX Studio — Section (page 42),       │
│   page 42 (MSI_Creator_Z17_HX_Studio.pdf)              │
└─────────────────────────────────────────────────────────┘
```

5. The **To** field is pre-populated with the original sender
6. The email thread/conversation is preserved
7. **Review** → Edit if needed → Click **Send**

### Important: Errors you might encounter

| Error | Cause | Fix |
|---|---|---|
| `CreateReplyRequestBuilder.post() missing 1 required positional argument: 'body'` | msgraph-sdk v1.x requires a `CreateReplyPostRequestBody` | Ensure `graph_client.py` uses `CreateReplyPostRequestBody(message=Message())` |
| `No unread inbound emails` | All emails are read or were sent from the mailbox itself | Send a new test email from a different account |
| `❌ Failed to create draft: 403` | App permissions not consented or Application Access Policy blocking | Run `az ad app permission admin-consent --id <app-id>` |

---

## 6. Test 3 — Feedback Loop

### 6.1 What It Tests

The feedback loop (`functions/feedback_loop.py`) runs hourly in production.
It scans the **SentItems** folder for replies that contain the AI banner
(`⚠️ AI-SUGGESTED REPLY`), extracts the Q&A pair, and indexes it back
into `email-qa-index` — continuously enriching the knowledge base.

```
Sent Items folder
        │
        ├─► Filter: contains AI banner?
        │     │
        │     ├── NO → skip
        │     └── YES ↓
        │
        ├─► Extract question (from subject, strip "Re:")
        ├─► Extract answer (from body, strip banner)
        ├─► Generate embedding
        │
        ├─► Semantic dedup check (similarity ≥ 0.92?)
        │     │
        │     ├── YES → skip (already covered)
        │     └── NO ↓
        │
        └─► Upload to email-qa-index (deterministic ID from message Graph ID)
```

### 6.2 Triggering the Feedback Loop

**Prerequisite:** You must have completed Test 2 and **sent** the draft reply
from Outlook. The sent reply will be in the SentItems folder with the AI banner.

Since the feedback loop is a timer trigger, you can't call it directly via HTTP.
Instead, test it by running the function locally:

```bash
# Option A: Start the full Function App locally
func start

# The feedback_loop timer trigger runs every hour.
# To test immediately, temporarily set run_on_startup=True in feedback_loop.py:
```

In `functions/feedback_loop.py`, temporarily change:

```python
# Change this:
run_on_startup=False,

# To this (for testing only):
run_on_startup=True,
```

Then:

```bash
func start
```

The feedback loop will run immediately on startup and process any sent
AI-drafted replies.

**Option B:** Create a quick test script:

```bash
python3 -c "
import asyncio, sys
from pathlib import Path
sys.path.insert(0, str(Path('.').resolve()))
from functions.feedback_loop import _process_sent_items
asyncio.run(_process_sent_items())
"
```

### 6.3 Verifying the Index Was Updated

After the feedback loop runs, verify the new Q&A pair was indexed:

```bash
python3 -c "
import asyncio, sys
from pathlib import Path
sys.path.insert(0, str(Path('.').resolve()))
from shared.openai_client import generate_embedding
from shared.search_client import search_email_qa

query = 'How to upgrade RAM on MSI Creator Z17'
vec = generate_embedding(query)
results = asyncio.run(search_email_qa(query, vec, top_k=3))
for i, r in enumerate(results):
    doc_id = r.get('id', '?')
    subject = r.get('subject', 'N/A')
    is_feedback = doc_id.startswith('feedback') or 'feedback' in doc_id
    # Feedback loop docs have IDs derived from sha256('feedback-{msg.id}')
    print(f'{i+1}. [{\"FEEDBACK\" if is_feedback else \"SEED\"}] {subject}')
    print(f'   Answer: {r.get(\"answerText\", \"\")[:100]}...')
"
```

Expected: You should see both the original seeded Q&A **and** the newly
indexed feedback loop entry (if the question was semantically different
enough from existing entries).

If the sent reply's question is too similar to an existing Q&A (cosine
similarity ≥ 0.92), the feedback loop will skip it:

```
INFO Feedback loop: semantic duplicate (sim=0.9534),
     skipping 'How to upgrade RAM...' — similar to existing
     'MSI Creator Z17 HX Studio - RAM Upgrade Question'
```

This is expected and correct — the knowledge base already covers this topic.

---

## 7. Semantic Reranker Tuning Guide

### 7.1 How Scores Work

Azure AI Search semantic reranker re-scores results using a transformer
model **after** the initial hybrid search (keyword + vector). The reranker
score is on a **0 to 4 scale** and is independent of the raw hybrid search
score.

```
Query → Hybrid Search (keyword + vector) → Top-K candidates
                                                │
                                                ▼
                                    Semantic Reranker
                                    (transformer model)
                                                │
                                                ▼
                                    Re-scored results (0–4)
                                                │
                                                ▼
                                    min_score filter
                                    (drop results below threshold)
```

### 7.2 Separate Thresholds per Index

| Setting | Index | Default | Rationale |
|---|---|---|---|
| `SEARCH_MIN_RERANKER_SCORE_EMAIL` | `email-qa-index` | `2.0` | Q&A documents are well-structured; scores spread widely |
| `SEARCH_MIN_RERANKER_SCORE_MANUALS` | `product-manuals-index` | `2.5` | Manual chunks include TOC/index pages that score ~2.0–2.1 even when irrelevant |

### 7.3 Tuning Process

**Step 1:** Run `test_rag_pipeline.py` and note the reranker scores for all
5 test cases.

**Step 2:** Create a score matrix:

| Test | Query Topic | Q&A Hit | Q&A Score | Manual Hit | Manual Score | Relevant? |
|---|---|---|---|---|---|---|
| 1 | RAM upgrade | RAM Upgrade Q&A | 2.877 | Section (page 42) | 2.61 | ✅ / ✅ |
| 2 | Battery 80% | Battery Q&A | 3.039 | Section (page 48) | 2.87 | ✅ / ✅ |
| 3 | Port specs | Dual monitors Q&A | 2.21 | Section (page 12) | 2.73 | ⚠️ / ✅ |
| 4 | Overheating | Thermal Q&A | 2.65 | Section (page 35) | 2.55 | ✅ / ✅ |
| 5 | Linux install | BIOS Q&A | 1.89 | TOC (page 3) | 2.07 | ❌ / ❌ |

**Step 3:** Set thresholds to maximize the gap between relevant and irrelevant:

- **Email Q&A threshold:** Find the lowest score of a **relevant** Q&A hit
  and the highest score of an **irrelevant** Q&A hit. Set threshold in between.
  Example: relevant=2.21, irrelevant=1.89 → threshold=**2.0**

- **Manuals threshold:** Same approach.
  Example: relevant=2.55, irrelevant=2.07 → threshold=**2.5**

**Step 4:** Update `local.settings.json` and re-run tests:

```json
{
  "SEARCH_MIN_RERANKER_SCORE_EMAIL": "2.0",
  "SEARCH_MIN_RERANKER_SCORE_MANUALS": "2.5"
}
```

> **Important:** After changing `local.settings.json`, you must restart
> the Python process. The `Config` dataclass is frozen and reads env vars
> once at import time.

---

## 8. Citations and References in LLM Output

The citation system is configured in `shared/openai_client.py`:

### Data flow for citations

```
search_product_manuals()
    select=["chunk", "title", "chunk_id", "page_numbers", "source_file"]
        │
        ▼
build_rag_prompt()
    Formats each manual result as:
        ### Document #1
        **Title:** MSI Creator Z17 HX Studio — Section (page 48)
        **Source file:** MSI_Creator_Z17_HX_Studio.pdf
        **Page(s):** 48
        **Content:** <chunk text>
        │
        ▼
SYSTEM_PROMPT instructs GPT to:
    1. Cite inline: [Source: <title>, page <page_numbers>]
    2. Cite Q&A inline: [Based on previous support case]
    3. Never merge citations
    4. Add References section at end (manual sources only)
```

### Verifying citations in test output

When running `test_rag_pipeline.py` or `test_draft_reply.py`, look for:

| What to Check | Where to Look | Expected |
|---|---|---|
| Inline manual citations | Body of AI reply | `[Source: MSI Creator Z17 HX Studio — Section (page 48), page 48]` |
| Inline Q&A citations | Body of AI reply | `[Based on previous support case]` |
| References section | End of AI reply | `References:` + bullet list of manual sources |
| No citations when no context | Test 5 (edge case) | No `[Source: ...]` or `References:` section |
| Citations not merged | Body of AI reply | Never `"manual and past Q&A"` — always separate |

### When citations may be missing

| Scenario | Expected Behavior |
|---|---|
| Only Q&A results, no manual results | Inline `[Based on previous support case]` only; **no** References section |
| Only manual results, no Q&A results | Inline `[Source: ...]` + References section at end |
| Both Q&A and manual results | Both citation types + References section |
| No results at all (edge case) | No citations; LLM states it lacks information |

---

## 9. Troubleshooting

### Common Issues

| Symptom | Cause | Fix |
|---|---|---|
| `Email Q&A hits: 5` on every test (no filtering) | `min_score` not being applied | Check `search_client.py` — `hybrid_search()` must have the `min_score` parameter and filtering logic |
| All manual hits are TOC pages | Threshold too low | Raise `SEARCH_MIN_RERANKER_SCORE_MANUALS` to `2.5` or higher |
| LLM doesn't include citations | `SYSTEM_PROMPT` not strict enough | Ensure rules 2, 3, 4, 10 are explicit about citation format |
| LLM merges citations into vague references | `SYSTEM_PROMPT` missing rule 10 | Add: "Do NOT merge or summarize multiple citations" |
| `CreateReplyRequestBuilder.post() missing argument` | msgraph-sdk v1.x API change | Use `CreateReplyPostRequestBody(message=Message())` |
| Draft created but body is empty | `update_draft_body()` failing silently | Check Graph API permissions: `Mail.ReadWrite` required |
| Feedback loop skips all sent items | No AI banner found in sent emails | Ensure you sent a draft created by the system (with the yellow banner) |
| Feedback loop indexes duplicates | Dedup threshold too low | Check `DEDUP_SIMILARITY_THRESHOLD` (default 0.92) |

### Enabling Debug Logging

For detailed search score logging:

```bash
# See all filtered-out results with their scores
python3 -c "import logging; logging.basicConfig(level=logging.DEBUG)" && python3 scripts/test_rag_pipeline.py
```

Or at the top of any script:

```python
logging.basicConfig(level=logging.DEBUG, format="%(asctime)s %(levelname)s %(message)s")
```

This will show debug output from `hybrid_search()`:

```
DEBUG Search hit: index=email-qa-index, reranker=1.8934, raw=12.45, title/subject='BIOS Update Procedure...'
DEBUG Filtered out (score=1.8934 < min_score=2.0000): 'BIOS Update Procedure...'
```

### Checking Index Contents

```bash
# Count documents in each index
python3 -c "
import sys
from pathlib import Path
sys.path.insert(0, str(Path('.').resolve()))
from shared.search_client import _get_search_client
from shared.config import cfg

for idx in [cfg.search_email_index, cfg.search_manuals_index]:
    client = _get_search_client(idx)
    results = client.search(search_text='*', top=0, include_total_count=True)
    print(f'{idx}: {results.get_count()} documents')
"
```

### Clearing and Re-seeding

```bash
# Delete and recreate the email Q&A index
python3 -c "
import sys
from pathlib import Path
sys.path.insert(0, str(Path('.').resolve()))
from shared.search_client import _get_index_client
from shared.config import cfg

client = _get_index_client()
client.delete_index(cfg.search_email_index)
print(f'Deleted {cfg.search_email_index}')
"

# Re-seed
python3 scripts/seed_mock_qa.py
```

---

## 10. Full Test Sequence (Checklist)

Run through this sequence for a complete end-to-end validation:

### Phase 1: Setup

- [ ] `pip install -r requirements.txt`
- [ ] Verify `local.settings.json` has all required settings
- [ ] `python3 scripts/validate_env.py` — all 4 checks pass

### Phase 2: Data Seeding

- [ ] `python3 scripts/seed_mock_qa.py` — 7 Q&A pairs uploaded
- [ ] Place PDF(s) in `test_data/manuals/`
- [ ] `python3 scripts/ingest_pdf_manuals.py` — chunks uploaded
- [ ] Re-run `python3 scripts/validate_env.py` — indexes show document counts

### Phase 3: RAG Pipeline (No Outlook)

- [ ] `python3 scripts/test_rag_pipeline.py`
- [ ] **Test 1** (RAM): Q&A hit with score > 2.0, reply cites `[Based on previous support case]`
- [ ] **Test 2** (Battery): Q&A hit + manual hit, reply has both citation types
- [ ] **Test 3** (Ports): Manual hits with scores > 2.5, reply has `[Source: ...]` citations
- [ ] **Test 4** (Overheating + monitors): Both source types used
- [ ] **Test 5** (Linux): 0 Q&A hits, 0 manual hits, LLM says "insufficient information"
- [ ] Reranker scores displayed next to each result
- [ ] Thresholds displayed in header: `Min reranker score (email): 2.0`, `(manuals): 2.5`

### Phase 4: Draft Reply (Requires Outlook)

- [ ] Send a test email from a **different** email account to the shared mailbox
- [ ] Wait ~30 seconds for delivery
- [ ] `python3 scripts/test_draft_reply.py`
- [ ] Unread email detected and displayed
- [ ] RAG pipeline runs with score logging
- [ ] AI reply preview shown in terminal
- [ ] Type `yes` to create draft
- [ ] Draft created successfully (no `CreateReplyRequestBuilder` error)
- [ ] Draft verified: `Is Draft: True`, `Banner: ✅ Present`
- [ ] Open Outlook → Drafts → verify yellow banner visible
- [ ] Verify `To:` field has the original sender's address
- [ ] Verify email thread/conversation is preserved
- [ ] **Review** the reply → **Edit** if needed → **Click Send**

### Phase 5: Feedback Loop

- [ ] After sending the draft from Outlook, wait a moment
- [ ] Run the feedback loop manually:
  ```bash
  python3 -c "
  import asyncio, sys
  from pathlib import Path
  sys.path.insert(0, str(Path('.').resolve()))
  from functions.feedback_loop import _process_sent_items
  asyncio.run(_process_sent_items())
  "
  ```
- [ ] Check logs: either "indexed 1 new Q&A pair" or "semantic duplicate — skipped"
- [ ] Verify index count increased (if not a duplicate):
  ```bash
  python3 scripts/validate_env.py
  ```
- [ ] Re-run `python3 scripts/test_rag_pipeline.py` — Test 1 should now show **2** Q&A hits
  (the original seeded one + the feedback loop one) if the question was different enough

### Phase 6: Threshold Tuning (Optional)

- [ ] Review all reranker scores from Phase 3
- [ ] Adjust `SEARCH_MIN_RERANKER_SCORE_EMAIL` and `SEARCH_MIN_RERANKER_SCORE_MANUALS`
      in `local.settings.json` if needed
- [ ] Re-run `python3 scripts/test_rag_pipeline.py` to verify new thresholds
- [ ] Confirm Test 5 (edge case) still returns 0 hits for both indexes

---

## File Reference

| File | Purpose |
|---|---|
| `scripts/validate_env.py` | Validates all Azure service connections |
| `scripts/seed_mock_qa.py` | Seeds 7 mock Q&A pairs into `email-qa-index` |
| `scripts/ingest_pdf_manuals.py` | Ingests PDFs into `product-manuals-index` |
| `scripts/test_rag_pipeline.py` | Tests RAG pipeline without Outlook (5 test cases) |
| `scripts/test_draft_reply.py` | Tests full draft reply flow with Outlook |
| `shared/config.py` | Loads all settings from env vars / `local.settings.json` |
| `shared/openai_client.py` | Embedding generation + RAG reply with citation prompt |
| `shared/search_client.py` | Hybrid search with reranker filtering + dedup |
| `shared/graph_client.py` | Graph API: read email, create draft, update body |
| `functions/process_email.py` | Webhook handler: full RAG pipeline + draft creation |
| `functions/feedback_loop.py` | Timer: index sent AI-drafted replies back to search |
| `functions/manage_subscription.py` | Timer: create/renew Graph webhook subscription |
| `local.settings.json` | All environment variables for local development |