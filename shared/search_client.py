"""
Azure AI Search client – handles dual-index hybrid + semantic search
and document upload for the email Q&A index.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from typing import Any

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

logger = logging.getLogger(__name__)

_credential = AzureKeyCredential(cfg.search_api_key)


# ---------------------------------------------------------------------------
# Index management
# ---------------------------------------------------------------------------


def _get_index_client() -> SearchIndexClient:
    return SearchIndexClient(endpoint=cfg.search_endpoint, credential=_credential)


def _get_search_client(index_name: str) -> SearchClient:
    return SearchClient(
        endpoint=cfg.search_endpoint,
        index_name=index_name,
        credential=_credential,
    )


EMAIL_QA_INDEX_FIELDS = [
    SimpleField(name="id", type=SearchFieldDataType.String, key=True, filterable=True),
    SearchableField(name="questionText", type=SearchFieldDataType.String),
    SearchableField(name="answerText", type=SearchFieldDataType.String),
    SearchField(
        name="questionVector",
        type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
        searchable=True,
        vector_search_dimensions=1536,
        vector_search_profile_name="default-vector-profile",
    ),
    SimpleField(name="subject", type=SearchFieldDataType.String, filterable=True, searchable=True),
    SimpleField(name="fromAddress", type=SearchFieldDataType.String, filterable=True),
    SimpleField(name="date", type=SearchFieldDataType.DateTimeOffset, filterable=True, sortable=True),
    SimpleField(name="conversationId", type=SearchFieldDataType.String, filterable=True),
]


def ensure_email_qa_index() -> None:
    """Create the email Q&A index if it doesn't already exist."""
    client = _get_index_client()

    vector_search = VectorSearch(
        algorithms=[HnswAlgorithmConfiguration(name="default-hnsw")],
        profiles=[
            VectorSearchProfile(
                name="default-vector-profile",
                algorithm_configuration_name="default-hnsw",
            )
        ],
    )

    semantic_config = SemanticConfiguration(
        name="email-qa-semantic",
        prioritized_fields=SemanticPrioritizedFields(
            content_fields=[SemanticField(field_name="questionText")],
            keywords_fields=[SemanticField(field_name="subject")],
        ),
    )

    index = SearchIndex(
        name=cfg.search_email_index,
        fields=EMAIL_QA_INDEX_FIELDS,
        vector_search=vector_search,
        semantic_search=SemanticSearch(configurations=[semantic_config]),
    )

    client.create_or_update_index(index)
    logger.info("Email Q&A index '%s' ensured.", cfg.search_email_index)


# ---------------------------------------------------------------------------
# Search helpers
# ---------------------------------------------------------------------------


async def hybrid_search(
    index_name: str,
    query_text: str,
    query_vector: list[float],
    vector_field: str = "questionVector",
    top_k: int | None = None,
    semantic_config: str | None = None,
    select: list[str] | None = None,
    min_score: float | None = None,
) -> list[dict[str, Any]]:
    """
    Execute a hybrid (keyword + vector) search with optional semantic ranking.
    Works against any index.
    """
    if top_k is None:
        top_k = cfg.search_top_k

    client = _get_search_client(index_name)

    vector_query = VectorizedQuery(
        vector=query_vector,
        k_nearest_neighbors=top_k,
        fields=vector_field,
    )

    kwargs: dict[str, Any] = {
        "search_text": query_text,
        "vector_queries": [vector_query],
        "top": top_k,
    }

    if semantic_config:
        kwargs["query_type"] = "semantic"
        kwargs["semantic_configuration_name"] = semantic_config

    if select:
        kwargs["select"] = select

    results = client.search(**kwargs)
    docs: list[dict[str, Any]] = []
    for r in results:
        doc = dict(r)
        # Use reranker score if semantic ranking is active, otherwise raw score
        reranker_score = doc.get("@search.reranker_score")
        raw_score = doc.get("@search.score", 0.0)
        score = reranker_score if reranker_score is not None else raw_score

        logger.debug(
            "Search hit: index=%s, reranker=%.4f, raw=%.4f, title/subject='%s'",
            index_name,
            reranker_score or 0.0,
            raw_score,
            doc.get("subject", doc.get("title", "?")),
        )

        if min_score is not None and score < min_score:
            logger.debug(
                "Filtered out (score=%.4f < min_score=%.4f): '%s'",
                score, min_score,
                doc.get("subject", doc.get("title", "?")),
            )
            continue

        # Preserve scores for diagnostics in test scripts
        doc["_search_score"] = raw_score
        doc["_reranker_score"] = reranker_score
        doc.pop("@search.score", None)
        doc.pop("@search.reranker_score", None)
        docs.append(doc)
    return docs


async def search_email_qa(
    query_text: str,
    query_vector: list[float],
    top_k: int | None = None,
) -> list[dict[str, Any]]:
    """Search the email Q&A index for similar past questions."""
    return await hybrid_search(
        index_name=cfg.search_email_index,
        query_text=query_text,
        query_vector=query_vector,
        vector_field="questionVector",
        top_k=top_k,
        semantic_config="email-qa-semantic",
        select=["id", "questionText", "answerText", "subject", "fromAddress", "date"],
        min_score=cfg.search_min_reranker_score_email,
    )


async def search_product_manuals(
    query_text: str,
    query_vector: list[float],
    top_k: int | None = None,
) -> list[dict[str, Any]]:
    """
    Search the product-manuals index.
    """
    return await hybrid_search(
        index_name=cfg.search_manuals_index,
        query_text=query_text,
        query_vector=query_vector,
        vector_field="contentVector",
        top_k=top_k,
        semantic_config="manuals-semantic",
        select=["chunk", "title", "chunk_id", "page_numbers", "source_file"],
        min_score=cfg.search_min_reranker_score_manuals,
    )


# ---------------------------------------------------------------------------
# Semantic deduplication
# ---------------------------------------------------------------------------


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two vectors."""
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(x * x for x in b) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def find_similar_qa(
    question_vector: list[float],
    exclude_id: str | None = None,
    threshold: float | None = None,
) -> dict[str, Any] | None:
    """
    Search the email Q&A index for the single most similar existing question.

    Uses a pure vector query (no keyword component) so that similarity is
    based entirely on semantic meaning, not surface-level word overlap.

    Returns the best match document dict with an added ``similarity`` key,
    or None if the index is empty or all matches fall below the threshold.

    Parameters
    ----------
    question_vector:
        The 1536-dim embedding of the candidate question text.
    exclude_id:
        If provided, skip this document ID (useful when the candidate
        is already in the index and you want to find *other* duplicates).
    threshold:
        Cosine similarity threshold above which a document is considered
        a duplicate.  Defaults to ``cfg.dedup_similarity_threshold``.
    """
    if threshold is None:
        threshold = cfg.dedup_similarity_threshold

    client = _get_search_client(cfg.search_email_index)

    vector_query = VectorizedQuery(
        vector=question_vector,
        k_nearest_neighbors=1,
        fields="questionVector",
    )

    # Pure vector search — no search_text, no semantic reranker.
    # This gives us the raw cosine-distance nearest neighbour from HNSW.
    results = client.search(
        search_text=None,
        vector_queries=[vector_query],
        top=1,
        select=["id", "questionText", "answerText", "subject", "conversationId"],
    )

    for doc in results:
        if exclude_id and doc.get("id") == exclude_id:
            continue

        # Azure AI Search HNSW returns @search.score which is the cosine
        # similarity (for the default cosine metric).  But to be safe and
        # explicit we recompute it from the stored vector vs. the query
        # vector would require fetching the stored vector.  Since the index
        # does NOT project questionVector in select (it's large), we rely on
        # the @search.score directly.
        #
        # For HNSW with cosine metric:  @search.score = 1 / (1 + cosine_distance)
        # where cosine_distance = 1 - cosine_similarity
        # So: cosine_similarity = (1 / score) - 1  →  nah, let's invert properly.
        #     score = 1 / (1 + d)  where d = 1 - sim
        #     score = 1 / (2 - sim)
        #     sim = 2 - 1/score
        raw_score = doc.get("@search.score", 0.0)
        if raw_score > 0:
            similarity = 2.0 - (1.0 / raw_score)
        else:
            similarity = 0.0

        # Clamp to [0, 1] to handle floating point edge cases
        similarity = max(0.0, min(1.0, similarity))

        if similarity >= threshold:
            result = dict(doc)
            result["similarity"] = similarity
            logger.debug(
                "Duplicate candidate found: similarity=%.4f, subject='%s'",
                similarity, doc.get("subject", ""),
            )
            return result

    return None


# ---------------------------------------------------------------------------
# Document upload (for email Q&A index)
# ---------------------------------------------------------------------------


def upload_email_qa_docs(documents: list[dict[str, Any]]) -> int:
    """
    Upload / merge Q&A documents into the email Q&A index.
    Each doc must have: id, questionText, answerText, questionVector,
    subject, fromAddress, date, conversationId.
    Returns the count of successfully indexed documents.
    """
    client = _get_search_client(cfg.search_email_index)
    # Ensure every doc has a deterministic ID based on conversationId
    for doc in documents:
        if "id" not in doc or not doc["id"]:
            conv_id = doc.get("conversationId", "")
            if conv_id:
                doc["id"] = hashlib.sha256(conv_id.encode("utf-8")).hexdigest()[:32]
            else:
                doc["id"] = str(uuid.uuid4())
                logger.warning(
                    "Document has no id or conversationId — assigned random UUID %s. "
                    "Re-running ingestion will create a duplicate.",
                    doc["id"],
                )

    result = client.upload_documents(documents=documents)
    succeeded = sum(1 for r in result if r.succeeded)
    logger.info("Uploaded %d/%d documents to '%s'.", succeeded, len(documents), cfg.search_email_index)
    return succeeded
