# AI-Assisted Email Automation – Shared Mailbox Reply Engine

> **POC** — Turn a shared mailbox into an AI knowledge engine that learns from past Q&A and product manuals, then suggests high-quality draft replies for human review.

## Architecture

```
Shared Mailbox (Exchange Online)
        │  Graph webhook notification
        ▼
Azure Function  ──── process_email
        │
        ├─► Azure OpenAI  (text-embedding-3-small)  → embed question
        │
        ├─► Azure AI Search: email-qa-index          → similar past Q&A
        ├─► Azure AI Search: product-manuals-index   → relevant docs
        │
        ├─► Azure OpenAI  (GPT-4.1)                 → generate reply
        │
        └─► Microsoft Graph API                      → create draft reply
                                                        in shared mailbox
        Human opens Outlook → reviews draft → edits → sends
```

## Project Structure

```
├── function_app.py                 # Azure Functions entry point (v2 model)
├── host.json                       # Function host config
├── requirements.txt                # Python dependencies
├── local.settings.json             # Local dev settings (gitignored)
│
├── functions/
│   ├── process_email.py            # HTTP trigger – Graph webhook → RAG → draft
│   ├── manage_subscription.py      # Timer trigger – create/renew Graph subscription
│   └── feedback_loop.py            # Timer trigger – index sent replies back to Search
│
├── shared/
│   ├── config.py                   # Env-var configuration dataclass
│   ├── graph_client.py             # Microsoft Graph SDK wrapper
│   ├── search_client.py            # Azure AI Search hybrid-search + indexing
│   └── openai_client.py            # Azure OpenAI embeddings + RAG generation
│
├── scripts/
│   └── index_email_history.py      # One-time bulk indexer for past email Q&A
│
└── infra/
    └── main.bicep                  # Bicep IaC for all Azure resources
```

## Prerequisites

| Requirement | Details |
|---|---|
| **Python** | 3.11+ |
| **Azure CLI** | `az` logged in with Subscription Owner / Contributor |
| **Azure Functions Core Tools** | v4 (`func --version`) |
| **Microsoft 365** | Exchange Online with a shared mailbox |
| **Azure OpenAI** | Access granted (GPT-4.1 + text-embedding-3-small deployed) |
| **Azure AI Search** | S1 tier (for semantic ranking) |

## Setup – Step by Step

### 1. Deploy Azure Infrastructure

```bash
# Create a resource group
az group create -n rg-email-automation -l eastus2

# Deploy all resources via Bicep
az deployment group create \
  -g rg-email-automation \
  -f infra/main.bicep \
  -p location=eastus2
```

### 2. Register Entra ID App for Graph API

```bash
# Create app registration
az ad app create --display-name "Email-Automation-POC" \
  --required-resource-accesses '[{
    "resourceAppId": "00000003-0000-0000-c000-000000000000",
    "resourceAccess": [
      {"id": "810c84a8-4a9e-49e6-bf7d-12d183f40d01", "type": "Role"},
      {"id": "e2a3a72e-5f79-4c64-b1b1-878b674786c9", "type": "Role"},
      {"id": "b633e1c5-b582-4048-a93e-9f11b44c7e96", "type": "Role"}
    ]
  }]'

# Grant admin consent
az ad app permission admin-consent --id <app-id>

# Create a client secret
az ad app credential reset --id <app-id> --display-name "email-auto-secret"
```

> **Important:** Create an Application Access Policy to restrict the app to ONLY the shared mailbox:
>
> ```powershell
> # In Exchange Online PowerShell
> New-ApplicationAccessPolicy `
>   -AppId "<app-client-id>" `
>   -PolicyScopeGroupId "shared-mailbox@yourdomain.com" `
>   -AccessRight RestrictAccess `
>   -Description "Restrict to shared mailbox only"
> ```

### 3. Configure Local Settings

Copy env values into `local.settings.json`:

| Setting | Where to Get It |
|---|---|
| `AZURE_TENANT_ID` | Azure portal → Entra ID → Overview |
| `AZURE_CLIENT_ID` | App registration → Application (client) ID |
| `AZURE_CLIENT_SECRET` | From `az ad app credential reset` output |
| `SHARED_MAILBOX_ADDRESS` | e.g. `support@yourdomain.com` |
| `SHARED_MAILBOX_USER_ID` | `az ad user show --id support@yourdomain.com --query id -o tsv` |
| `AZURE_OPENAI_ENDPOINT` | Bicep output or Azure portal |
| `AZURE_OPENAI_API_KEY` | Azure portal → OpenAI resource → Keys |
| `AZURE_SEARCH_ENDPOINT` | Bicep output |
| `AZURE_SEARCH_API_KEY` | Azure portal → Search resource → Keys |

### 4. Create Python Virtual Environment

```bash
python -m venv .venv
.venv\Scripts\activate      # Windows
pip install -r requirements.txt
```

### 5. Bulk-Index Past Email History

```bash
python scripts/index_email_history.py --months 12 --batch-size 100
```

This reads all Inbox + SentItems, pairs Q&A by conversation thread, generates embeddings, and uploads to the `email-qa-index` in Azure AI Search.

### 6. Run Locally

```bash
func start
```

The `manage_subscription` timer runs on startup and registers the Graph webhook pointing to your local tunnel (use [ngrok](https://ngrok.com) or [VS Code port forwarding](https://code.visualstudio.com/docs/editor/port-forwarding) for local testing).

### 7. Deploy to Azure

```bash
func azure functionapp publish func-email-<suffix>
```

After deployment, the `manage_subscription` function auto-runs and registers the Graph webhook pointing to the live Function URL.

## How It Works

1. **New email arrives** in the shared mailbox Inbox
2. **Graph webhook** sends a notification to the `process_email` Azure Function
3. **Function reads** the full email via Microsoft Graph API
4. **Embeds** the question using `text-embedding-3-small`
5. **Searches two indexes** in parallel:
   - `email-qa-index` — past expert Q&A (tribal knowledge)
   - `product-manuals-index` — PDF documentation (official knowledge)
6. **Generates** a reply using GPT-4.1 with both knowledge sources as context
7. **Creates a draft reply** in the shared mailbox with an `⚠️ AI-SUGGESTED` banner
8. **Human opens Outlook**, reviews the draft, edits if needed, and clicks Send
9. **Feedback loop** (hourly) detects sent AI-drafted replies and adds them back to the Q&A index

## Deduplication Strategy

Two independent ingestion paths write to the `email-qa-index`:

| Path | File | When it runs |
|---|---|---|
| **Bulk indexer** | `scripts/index_email_history.py` | One-time (or periodic) manual run |
| **Feedback loop** | `functions/feedback_loop.py` | Every hour (timer trigger) |

Both paths share the same two-layer deduplication strategy to prevent the index from accumulating redundant Q&A pairs.

### Layer 1 — Deterministic Document IDs (Idempotency)

Every Q&A document uploaded to Azure AI Search gets a deterministic `id` derived from stable input data, not a random UUID. Since Azure AI Search's `upload_documents` operation is an **upsert** (a document with the same `id` is fully replaced, not duplicated), re-running either ingestion path produces the same result.

#### Multi-Round Thread Handling

A single email thread (`conversationId`) can contain multiple Q&A rounds:

```
Thread conv-ABC
├── Customer Q1: "How do I connect a monitor?"       ← round 0
├── Agent A1:    "Use the HDMI 2.1 port…"
├── Customer Q2: "What refresh rate at 4K?"           ← round 1
├── Agent A2:    "4K@120Hz via HDMI 2.1…"
├── Customer Q3: "Can I daisy-chain two monitors?"    ← round 2
└── Agent A3:    "No, TB4 doesn't support…"
```

Each round is a distinct piece of knowledge. The ID scheme ensures every round gets its own document **without** any round overwriting another:

| Ingestion path | ID derivation | Example |
|---|---|---|
| **Bulk indexer** (`pair_qa()`) | `sha256("{conversationId}:round:{q_idx}")[:32]` | `sha256("conv-ABC:round:0")`, `sha256("conv-ABC:round:1")`, … |
| **Feedback loop** (`_process_sent_items()`) | `sha256("feedback-{msg.id}")[:32]` | `sha256("feedback-AAMkAGI2…")` |

**Bulk indexer pairing logic:** Inbound questions and outbound answers within a thread are sorted chronologically, then paired by finding the first unused answer that comes *after* each question. This handles interleaved timestamps and ensures stable, reproducible pairing across runs.

**Feedback loop:** Uses the Graph message ID of the individual sent reply (unique per message), so multiple AI-drafted replies within the same thread each get their own document.

### Layer 2 — Semantic Similarity Check (Cross-Thread Dedup)

Layer 1 prevents the *same* Q&A round from being indexed twice, but it cannot catch *different* email threads that ask semantically the same question. For example:

- Thread A: *"How do I connect an external monitor to the MSI Creator Z17?"*
- Thread B: *"What's the procedure for hooking up an external display to the MSI Creator Z17 HX Studio?"*

These have different `conversationId` values and therefore different document IDs, but they represent the same knowledge. Indexing both wastes space and can dilute search relevance.

Before uploading each Q&A pair, both ingestion paths call [`find_similar_qa()`](shared/search_client.py) which:

1. Takes the 1536-dim embedding of the candidate question (already generated for the `questionVector` field).
2. Runs a **pure vector search** (no keyword component) against the existing `email-qa-index` with `k=1`.
3. Converts the HNSW `@search.score` to cosine similarity using the formula: `similarity = 2 - (1 / score)` (valid for Azure AI Search's default cosine metric where `score = 1 / (2 - similarity)`).
4. If the similarity to the nearest existing question ≥ the configurable threshold (`DEDUP_SIMILARITY_THRESHOLD`, default **0.92**), the candidate is **skipped**.
5. The `exclude_id` parameter prevents a document from matching itself when re-indexing.

### End-to-End Deduplication Flow

```
New Q&A candidate
(from bulk indexer or feedback loop)
        │
        ▼
┌───────────────────────────────────────────────────────┐
│  LAYER 1: Deterministic Document ID                   │
│                                                       │
│  Bulk indexer:                                        │
│    id = sha256("convId:round:qIdx")[:32]              │
│    → Each Q&A round in a thread gets a unique,        │
│      stable ID. Re-running produces identical IDs.    │
│                                                       │
│  Feedback loop:                                       │
│    id = sha256("feedback-msgGraphId")[:32]             │
│    → Each sent AI reply gets its own stable ID.       │
│                                                       │
│  Effect: Azure AI Search upserts on same ID →         │
│          re-running never creates duplicates.          │
└───────────────────────┬───────────────────────────────┘
                        │
                        ▼
┌───────────────────────────────────────────────────────┐
│  Generate embedding                                   │
│  generate_embedding(questionText) → 1536-dim vector   │
│  (via Azure OpenAI text-embedding-3-small)            │
└───────────────────────┬───────────────────────────────┘
                        │
                        ▼
┌───────────────────────────────────────────────────────┐
│  LAYER 2: Semantic Similarity Check                   │
│                                                       │
│  find_similar_qa(question_vector, exclude_id)         │
│     │                                                 │
│     ├─► Pure vector search against email-qa-index     │
│     │   (HNSW, k=1, cosine metric)                    │
│     │                                                 │
│     ├─► Convert @search.score → cosine similarity     │
│     │   sim = 2 - (1 / score)                         │
│     │                                                 │
│     ├─► sim ≥ 0.92?                                   │
│     │     │                                           │
│     │     ├── YES → SKIP                              │
│     │     │   Log: "Semantic duplicate (sim=0.9534):  │
│     │     │   SKIPPING 'Monitor setup' — similar to   │
│     │     │   existing 'External display connection'"  │
│     │     │                                           │
│     │     └── NO → PROCEED TO UPLOAD                  │
│     │                                                 │
│     └─► exclude_id ensures a doc doesn't match itself │
└───────────────────────┬───────────────────────────────┘
                        │
                        ▼ (only if not skipped)
┌───────────────────────────────────────────────────────┐
│  Upload to Azure AI Search                            │
│  upload_email_qa_docs([doc])                          │
│     │                                                 │
│     ├─► Verifies doc has an "id" field                │
│     │   (falls back to sha256(conversationId) if      │
│     │    missing; warns on random UUID as last resort) │
│     │                                                 │
│     └─► client.upload_documents() → upsert            │
└───────────────────────────────────────────────────────┘
```

### What Each Layer Catches

| Scenario | Layer 1 (Deterministic ID) | Layer 2 (Semantic Similarity) |
|---|---|---|
| Re-running `index_email_history.py` on the same mailbox | ✅ Same IDs → upsert, no duplicates | ✅ Would also catch, but Layer 1 handles it first |
| Feedback loop processing the same sent message every hour | ✅ Same `msg.id` → same doc ID → upsert | ✅ Would also catch |
| Two different customers ask the same question in separate threads | ❌ Different `conversationId` → different doc IDs | ✅ Embedding similarity ≥ 0.92 → skipped |
| Multi-round thread (Q1/A1, Q2/A2, Q3/A3) | ✅ Each round gets `round:0`, `round:1`, `round:2` → 3 distinct docs | N/A (rounds are intentionally separate if semantically distinct) |
| Follow-up in a thread that rephrases the original question | ✅ Gets its own round ID | ✅ If semantically identical to round 0 → skipped |

### Configuration

The similarity threshold is configurable via environment variable:

| Setting | Default | Description |
|---|---|---|
| `DEDUP_SIMILARITY_THRESHOLD` | `0.92` | Cosine similarity threshold (0.0–1.0). Pairs with a nearest-neighbour similarity ≥ this value are considered duplicates and skipped. |

**Tuning guidance:**
- `0.95+` — Very strict; only near-identical phrasings are caught. Low risk of false positives.
- `0.92` (default) — Good balance for `text-embedding-3-small`. Catches rephrasings like *"connect a monitor"* vs. *"hook up an external display"*.
- `0.88–0.90` — More aggressive; may catch questions that are related but not truly duplicates. Test with your data before lowering.

### Files Involved

| File | Role in deduplication |
|---|---|
| [`shared/config.py`](shared/config.py) | `dedup_similarity_threshold` setting (default 0.92) |
| [`shared/search_client.py`](shared/search_client.py) | `find_similar_qa()` — pure vector search + score-to-similarity conversion; `upload_email_qa_docs()` — deterministic ID fallback |
| [`shared/openai_client.py`](shared/openai_client.py) | `generate_embedding()` — produces the 1536-dim vectors used for similarity comparison |
| [`scripts/index_email_history.py`](scripts/index_email_history.py) | `pair_qa()` — multi-round chronological pairing with per-round IDs; `embed_and_upload()` — calls `find_similar_qa()` before each upload |
| [`functions/feedback_loop.py`](functions/feedback_loop.py) | `_process_sent_items()` — per-message deterministic ID + `find_similar_qa()` check before indexing |

## Adjusting for Your Environment

### Product Manuals Index Schema

The `search_product_manuals()` function in [shared/search_client.py](shared/search_client.py) assumes these field names:

- `contentVector` — vector field
- `chunk` — text chunk content
- `title` — document title
- `manuals-semantic` — semantic configuration name

Update these to match your existing index schema.

### System Prompt

Edit the `SYSTEM_PROMPT` in [shared/openai_client.py](shared/openai_client.py) to match your company's tone, products, and reply formatting standards.

## Cost Estimate (POC, low volume)

| Service | ~Monthly |
|---|---|
| Azure OpenAI (GPT-4.1 + embeddings) | $50–150 |
| Azure AI Search (S1) | ~$250 |
| Azure Functions (Consumption) | <$5 |
| Key Vault + Storage + App Insights | <$10 |
| **Total** | **~$315–415** |

## Security Checklist

- [ ] Application Access Policy restricts Graph to shared mailbox only
- [ ] Managed Identity used for Azure service-to-service auth
- [ ] API keys stored in Key Vault (not in app settings for production)
- [ ] No PII logged to Application Insights
- [ ] HTTPS-only on Function App
- [ ] Function auth level set to `function` (requires function key)
