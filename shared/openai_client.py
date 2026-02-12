"""
Azure OpenAI helpers – embedding generation and RAG reply generation.
"""

from __future__ import annotations

import logging
from typing import Any

from openai import AzureOpenAI

from shared.config import cfg

logger = logging.getLogger(__name__)

_oai = AzureOpenAI(
    azure_endpoint=cfg.openai_endpoint,
    api_key=cfg.openai_api_key,
    api_version="2025-03-01-preview",
)


# ---------------------------------------------------------------------------
# Embeddings
# ---------------------------------------------------------------------------


def generate_embedding(text: str) -> list[float]:
    """Generate a 1536-dim embedding for the given text."""
    text = text.strip().replace("\n", " ")
    if not text:
        return [0.0] * 1536

    response = _oai.embeddings.create(
        input=[text],
        model=cfg.openai_embedding_deployment,
    )
    return response.data[0].embedding


# ---------------------------------------------------------------------------
# Reply generation
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """\
You are an expert support agent. Your job is to draft a professional, accurate,
and helpful email reply to the customer's question using the reference material
provided below.

Rules:
1. Use the past Q&A examples and product documentation to formulate your answer.
2. When you use information from the product documentation, you MUST cite the
   source inline using EXACTLY this format: [Source: <title>, page <page_numbers>].
   Example: "The laptop supports up to 64GB of DDR5 RAM [Source: MSI Creator Z17 HX Studio — Chapter 5: Maintenance, page 42]."
   You MUST use the exact title and page numbers provided in the document metadata.
   Do NOT paraphrase or shorten the source title.
3. When you use information from past Q&A, cite it inline as:
   [Based on previous support case].
   Do NOT combine this with product documentation citations.
4. Every factual claim in your reply MUST have exactly one inline citation.
   If a sentence uses info from both a past Q&A AND a manual, add both citations
   separately. Example:
   "The battery limit is controlled by MSI Center [Based on previous support case],
   which offers three charging modes [Source: MSI Creator Z17 HX Studio — Section (page 48), page 48]."
5. If the reference material does NOT contain enough information to answer
   confidently, say so honestly and suggest the reviewer verify.
6. Keep the tone professional, courteous, and concise.
7. Format the reply as HTML suitable for an Outlook email (use <p>, <ul>, <b>).
8. At the END of the reply, include a "References" section listing ALL product
   documentation sources you cited. Format as an HTML list with the document
   title, page number(s), and source file name from the metadata. Example:
   <hr>
   <p><b>References:</b></p>
   <ul>
     <li>MSI Creator Z17 HX Studio — Chapter 5: Maintenance, page 42 (Manual-MSI_Creator_Z17_HX_Studio.pdf)</li>
   </ul>
   If no product documentation was used, omit the References section entirely.
   Do NOT list past Q&A cases in the References section.
9. Do NOT invent facts. Do NOT hallucinate product specs.
10. Do NOT merge or summarize multiple citations into a single vague reference
    like "manual and past Q&A". Always cite each source separately and precisely.
"""


def build_rag_prompt(
    incoming_subject: str,
    incoming_body: str,
    email_qa_results: list[dict[str, Any]],
    manual_results: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Build the chat messages array for the GPT call."""

    # -- Past Q&A context --
    qa_context_parts: list[str] = []
    for i, doc in enumerate(email_qa_results, 1):
        qa_context_parts.append(
            f"### Past Q&A #{i}\n"
            f"**Question:** {doc.get('questionText', 'N/A')}\n"
            f"**Expert Answer:** {doc.get('answerText', 'N/A')}\n"
        )
    qa_context = "\n".join(qa_context_parts) if qa_context_parts else "_No similar past Q&A found._"

    # -- Manual context (with citation metadata) --
    manual_context_parts: list[str] = []
    for i, doc in enumerate(manual_results, 1):
        title = doc.get("title", "Untitled")
        chunk = doc.get("chunk", doc.get("content", "N/A"))
        page_numbers = doc.get("page_numbers", "N/A")
        source_file = doc.get("source_file", "N/A")
        manual_context_parts.append(
            f"### Document #{i}\n"
            f"**Title:** {title}\n"
            f"**Source file:** {source_file}\n"
            f"**Page(s):** {page_numbers}\n"
            f"**Content:**\n{chunk}\n"
        )
    manual_context = "\n".join(manual_context_parts) if manual_context_parts else "_No relevant documentation found._"

    user_message = (
        f"## Past similar Q&A from expert colleagues:\n{qa_context}\n\n"
        f"## Relevant product documentation:\n{manual_context}\n\n"
        f"## Customer's email:\n"
        f"**Subject:** {incoming_subject}\n"
        f"**Body:**\n{incoming_body}\n\n"
        f"Draft a reply (remember to include inline citations for any product documentation used, "
        f"and a References section at the end):"
    )

    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_message},
    ]


def generate_reply(
    incoming_subject: str,
    incoming_body: str,
    email_qa_results: list[dict[str, Any]],
    manual_results: list[dict[str, Any]],
    temperature: float = 0.3,
    max_tokens: int = 1500,
) -> str:
    """
    Run the full RAG generation: build prompt → call GPT → return HTML reply.
    """
    messages = build_rag_prompt(
        incoming_subject, incoming_body, email_qa_results, manual_results,
    )

    response = _oai.chat.completions.create(
        model=cfg.openai_chat_deployment,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
    )

    reply_text = response.choices[0].message.content
    logger.info(
        "Generated reply – tokens: prompt=%d, completion=%d",
        response.usage.prompt_tokens,
        response.usage.completion_tokens,
    )
    return reply_text
