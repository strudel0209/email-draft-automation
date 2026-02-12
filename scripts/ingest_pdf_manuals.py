# filepath: /workspaces/ABB-Email Automation/scripts/ingest_pdf_manuals.py
"""
Ingest PDF product manuals into the product-manuals-index.

Creates an index with EXACTLY the field names expected by
shared.search_client.search_product_manuals():
  - contentVector  (vector field)
  - chunk          (text chunk content)
  - title          (document/section title)
  - chunk_id       (key field)

Semantic config name: "manuals-semantic" (as referenced in search_product_manuals)

Uses existing shared modules for config, embeddings.

Usage:
    python scripts/ingest_pdf_manuals.py

Place PDFs in:  test_data/manuals/
"""

from __future__ import annotations

import hashlib
import logging
import re
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from azure.core.credentials import AzureKeyCredential
from azure.search.documents import SearchClient
from azure.search.documents.indexes import SearchIndexClient
from azure.search.documents.indexes.models import (
    HnswAlgorithmConfiguration,
    SearchableField,
    SearchField,
    SearchFieldDataType,
    SearchIndex,
    SemanticConfiguration,
    SemanticField,
    SemanticPrioritizedFields,
    SemanticSearch,
    SimpleField,
    VectorSearch,
    VectorSearchProfile,
)
from azure.search.documents.models import VectorizedQuery

from shared.config import cfg
from shared.openai_client import generate_embedding

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

# Chunking parameters
CHUNK_SIZE = 1500       # characters per chunk
CHUNK_OVERLAP = 200     # overlap between chunks
MIN_CHUNK_SIZE = 100    # skip tiny fragments

MANUALS_DIR = Path(__file__).resolve().parent.parent / "test_data" / "manuals"


# ---------------------------------------------------------------------------
# Index creation — matches the fields search_product_manuals() expects
# ---------------------------------------------------------------------------


def ensure_manuals_index() -> None:
    """
    Create the product-manuals-index with fields that EXACTLY match
    what shared.search_client.search_product_manuals() queries:
      select=["chunk", "title", "chunk_id"]
      vector_field="contentVector"
      semantic_config="manuals-semantic"
    """
    client = SearchIndexClient(
        endpoint=cfg.search_endpoint,
        credential=AzureKeyCredential(cfg.search_api_key),
    )

    fields = [
        SimpleField(
            name="chunk_id",
            type=SearchFieldDataType.String,
            key=True,
            filterable=True,
        ),
        SearchableField(
            name="title",
            type=SearchFieldDataType.String,
            filterable=True,
        ),
        SearchableField(
            name="chunk",
            type=SearchFieldDataType.String,
            analyzer_name="en.microsoft",
        ),
        SimpleField(
            name="product_name",
            type=SearchFieldDataType.String,
            filterable=True,
            facetable=True,
        ),
        SimpleField(
            name="page_numbers",
            type=SearchFieldDataType.String,
            filterable=True,
        ),
        SimpleField(
            name="source_file",
            type=SearchFieldDataType.String,
            filterable=True,
        ),
        SearchField(
            name="contentVector",
            type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
            searchable=True,
            vector_search_dimensions=1536,
            vector_search_profile_name="manuals-vector-profile",
        ),
    ]

    vector_search = VectorSearch(
        algorithms=[HnswAlgorithmConfiguration(name="manuals-hnsw")],
        profiles=[
            VectorSearchProfile(
                name="manuals-vector-profile",
                algorithm_configuration_name="manuals-hnsw",
            )
        ],
    )

    # Semantic config name MUST be "manuals-semantic" — that's what
    # search_product_manuals() passes as semantic_config
    semantic_config = SemanticConfiguration(
        name="manuals-semantic",
        prioritized_fields=SemanticPrioritizedFields(
            title_field=SemanticField(field_name="title"),
            content_fields=[SemanticField(field_name="chunk")],
        ),
    )

    index = SearchIndex(
        name=cfg.search_manuals_index,
        fields=fields,
        vector_search=vector_search,
        semantic_search=SemanticSearch(configurations=[semantic_config]),
    )

    client.create_or_update_index(index)
    logger.info("Manuals index '%s' created/updated.", cfg.search_manuals_index)


# ---------------------------------------------------------------------------
# PDF text extraction
# ---------------------------------------------------------------------------


def extract_pages(pdf_path: Path) -> list[dict[str, Any]]:
    """Extract text page by page from a PDF."""
    try:
        import fitz  # PyMuPDF

        doc = fitz.open(str(pdf_path))
        pages = []
        for page_num in range(len(doc)):
            text = doc.load_page(page_num).get_text("text").strip()
            if text:
                pages.append({"page": page_num + 1, "text": text})
        doc.close()
        return pages
    except ImportError:
        from pypdf import PdfReader

        reader = PdfReader(str(pdf_path))
        pages = []
        for i, page in enumerate(reader.pages):
            text = (page.extract_text() or "").strip()
            if text:
                pages.append({"page": i + 1, "text": text})
        return pages


# ---------------------------------------------------------------------------
# Chunking
# ---------------------------------------------------------------------------


def detect_section(text: str) -> str:
    """Try to detect a section/chapter heading from the first few lines."""
    for line in text.strip().split("\n")[:5]:
        line = line.strip()
        if re.match(r"^(Chapter|Section|Part)\s+\d+", line, re.IGNORECASE):
            return line
        if re.match(r"^\d+(\.\d+)*\s+\w", line):
            return line
        if line.isupper() and 3 < len(line) < 80:
            return line
    return ""


def chunk_pdf(pages: list[dict[str, Any]], product_name: str) -> list[dict[str, Any]]:
    """Split pages into overlapping chunks."""
    # Concatenate all pages, tracking page boundaries
    full_text = ""
    page_offsets: list[tuple[int, int]] = []  # (char_offset, page_number)
    for p in pages:
        page_offsets.append((len(full_text), p["page"]))
        full_text += p["text"] + "\n\n"

    chunks: list[dict[str, Any]] = []
    start = 0
    idx = 0

    while start < len(full_text):
        end = start + CHUNK_SIZE

        if end >= len(full_text):
            chunk_text = full_text[start:].strip()
            if len(chunk_text) >= MIN_CHUNK_SIZE:
                chunks.append(_build_chunk(chunk_text, idx, start, len(full_text), page_offsets, product_name))
            break

        # Find a good break point
        bp = full_text.rfind("\n\n", start, end)
        if bp <= start:
            bp = full_text.rfind(". ", start, end)
            if bp <= start:
                bp = full_text.rfind(" ", start, end)
                if bp <= start:
                    bp = end
            else:
                bp += 1  # include the period

        chunk_text = full_text[start:bp].strip()
        if len(chunk_text) >= MIN_CHUNK_SIZE:
            chunks.append(_build_chunk(chunk_text, idx, start, bp, page_offsets, product_name))
            idx += 1

        start = max(bp - CHUNK_OVERLAP, start + 1)

    return chunks


def _build_chunk(
    text: str, idx: int, start: int, end: int,
    page_offsets: list[tuple[int, int]], product_name: str,
) -> dict[str, Any]:
    """Build a chunk dict with page metadata."""
    # Find pages this chunk spans
    chunk_pages: list[int] = []
    for offset, page_num in page_offsets:
        if start <= offset < end:
            chunk_pages.append(page_num)
    if not chunk_pages:
        for offset, page_num in reversed(page_offsets):
            if offset <= start:
                chunk_pages = [page_num]
                break

    page_str = (
        f"{min(chunk_pages)}-{max(chunk_pages)}" if len(chunk_pages) > 1
        else str(chunk_pages[0]) if chunk_pages else "?"
    )

    section = detect_section(text) or f"Section (page {page_str})"

    return {
        "chunk_index": idx,
        "page_numbers": page_str,
        "section": section,
        "text": text,
        "title": f"{product_name} — {section}",
    }


# ---------------------------------------------------------------------------
# Upload
# ---------------------------------------------------------------------------


def upload_chunks(documents: list[dict[str, Any]]) -> int:
    """Upload documents to the manuals index."""
    client = SearchClient(
        endpoint=cfg.search_endpoint,
        index_name=cfg.search_manuals_index,
        credential=AzureKeyCredential(cfg.search_api_key),
    )
    result = client.upload_documents(documents=documents)
    succeeded = sum(1 for r in result if r.succeeded)
    failed = sum(1 for r in result if not r.succeeded)
    if failed:
        for r in result:
            if not r.succeeded:
                logger.error("  Failed doc %s: %s", r.key, r.error_message)
    logger.info("Uploaded %d/%d chunks to '%s'.", succeeded, len(documents), cfg.search_manuals_index)
    return succeeded


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def process_pdf(pdf_path: Path, product_name: str) -> list[dict[str, Any]]:
    """Extract, chunk, embed one PDF and return ready-to-upload docs."""
    logger.info("📄 Processing: %s (%s)", pdf_path.name, product_name)

    pages = extract_pages(pdf_path)
    logger.info("   Extracted %d pages", len(pages))

    chunks = chunk_pdf(pages, product_name)
    logger.info("   Created %d chunks", len(chunks))

    # Generate a stable manual_id from the filename
    manual_id = hashlib.md5(pdf_path.name.encode()).hexdigest()[:12]

    docs: list[dict[str, Any]] = []
    for chunk in chunks:
        # chunk_id is the key field — must be unique
        chunk_id = hashlib.md5(
            f"{manual_id}_{chunk['chunk_index']}".encode()
        ).hexdigest()

        # Embed the chunk content (with product context for better retrieval)
        embed_text = f"Product: {product_name}\n{chunk['title']}\n\n{chunk['text']}"
        logger.info("   Embedding chunk %d/%d ...", chunk["chunk_index"] + 1, len(chunks))
        vector = generate_embedding(embed_text)

        docs.append({
            "chunk_id": chunk_id,
            "title": chunk["title"],
            "chunk": chunk["text"],
            "product_name": product_name,
            "page_numbers": chunk["page_numbers"],
            "source_file": pdf_path.name,
            "contentVector": vector,
        })

        time.sleep(0.3)  # rate limiting

    return docs


def main() -> None:
    print("=" * 60)
    print(f"PDF MANUAL INGESTION → '{cfg.search_manuals_index}'")
    print("=" * 60)

    # Define manuals to ingest
    # Map filename patterns to product names
    manual_map: list[dict[str, str]] = [
        {"glob": "*Creator*Z17*HX*Studio*", "product": "MSI Creator Z17 HX Studio"},
        {"glob": "*Prestige*16*Studio*", "product": "MSI Prestige 16 Studio"},
        # catch-all for any other PDF
        {"glob": "*.pdf", "product": "Unknown Product"},
    ]

    # Discover PDFs
    if not MANUALS_DIR.exists():
        MANUALS_DIR.mkdir(parents=True)
        print(f"\n❌ No manuals directory found. Created: {MANUALS_DIR}")
        print("   Place your PDF files there and re-run.")
        sys.exit(1)

    pdfs = list(MANUALS_DIR.glob("*.pdf"))
    if not pdfs:
        print(f"\n❌ No PDF files found in {MANUALS_DIR}")
        print("   Place your MSI Creator Z17 HX Studio manual PDF there.")
        sys.exit(1)

    # Match each PDF to a product name
    pdf_products: list[tuple[Path, str]] = []
    for pdf in pdfs:
        matched = False
        for m in manual_map:
            if pdf.match(m["glob"]) and m["glob"] != "*.pdf":
                pdf_products.append((pdf, m["product"]))
                matched = True
                break
        if not matched:
            # Use filename (without extension) as product name
            product = pdf.stem.replace("-", " ").replace("_", " ")
            pdf_products.append((pdf, product))

    print(f"\n📚 Found {len(pdf_products)} PDF(s):")
    for pdf, product in pdf_products:
        print(f"   - {pdf.name} → '{product}'")

    # Ensure index
    print(f"\n📋 Ensuring index '{cfg.search_manuals_index}' exists...")
    ensure_manuals_index()
    time.sleep(2)

    # Process & upload
    all_docs: list[dict[str, Any]] = []
    for pdf, product in pdf_products:
        docs = process_pdf(pdf, product)
        all_docs.extend(docs)

    print(f"\n📤 Uploading {len(all_docs)} total chunks...")
    uploaded = upload_chunks(all_docs)

    # Verification
    print("\n" + "=" * 60)
    print("VERIFICATION")
    print("=" * 60)

    time.sleep(3)  # wait for indexing

    import asyncio
    from shared.search_client import search_product_manuals

    test_queries = [
        "maximum RAM supported",
        "available ports and connectivity",
        "BIOS update procedure",
        "thermal and cooling",
        "battery specs",
    ]

    for q in test_queries:
        print(f"\n🔍 '{q}'")
        vec = generate_embedding(q)
        results = asyncio.run(search_product_manuals(q, vec, top_k=2))
        for j, r in enumerate(results):
            title = r.get("title", "N/A")
            text_preview = r.get("chunk", "")[:80].replace("\n", " ")
            print(f"   {j+1}. {title}")
            print(f"      {text_preview}...")

    print(f"\n🎉 Done. Uploaded {uploaded} chunks from {len(pdf_products)} PDF(s).")


if __name__ == "__main__":
    main()