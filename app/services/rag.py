"""RAG orchestration.

answer() ties the pieces together:
  1. retrieve the top_k chunks that belong to the SELECTED document
  2. assemble them into a context block (with source labels)
  3. inject that block into the LLM's context window via the prompt
  4. instruct the model to answer ONLY from that context and to cite sources

This is what makes the retrieved information "stay in the context window" for
the specific document being queried."""

from __future__ import annotations

from ..config import get_settings
from . import llm, vectorstore

_settings = get_settings()

SYSTEM_PROMPT = (
    "You are a retrieval-augmented assistant. Answer the user's question using "
    "ONLY the information in the provided context. The context is drawn from a "
    "single document the user uploaded. If the answer is not contained in the "
    "context, say you could not find it in the document. Cite the sources you "
    "used by their [S#] labels."
)


def _format_source_label(meta: dict) -> str:
    if "page" in meta:
        return f"page {meta['page']}"
    if "sheet" in meta and "row" in meta:
        return f"sheet {meta['sheet']}, row {meta['row']}"
    if "row" in meta:
        return f"row {meta['row']}"
    if "index" in meta:
        return f"item {meta['index']}"
    return "section"


def build_context(hits: list[dict]) -> tuple[str, list[dict]]:
    """Return (context_string, sources). Sources carry the label + score so the
    UI can show exactly what was placed in the context window."""
    blocks: list[str] = []
    sources: list[dict] = []
    for i, hit in enumerate(hits, start=1):
        label = _format_source_label(hit["meta"])
        blocks.append(f"[S{i}] (source: {label})\n{hit['text']}")
        sources.append({
            "id": f"S{i}",
            "label": label,
            "score": hit["score"],
            "preview": hit["text"][:280],
        })
    return "\n\n---\n\n".join(blocks), sources


def answer(doc_uid: str, question: str, top_k: int | None = None) -> dict:
    top_k = top_k or _settings.top_k
    hits = vectorstore.query_document(doc_uid, question, top_k)

    if not hits:
        return {
            "answer": "No indexed content was found for this document, so I "
                      "cannot answer from it.",
            "sources": [],
            "context_used": "",
        }

    context, sources = build_context(hits)
    user_prompt = (
        f"Context from the document:\n\n{context}\n\n"
        f"Question: {question}\n\n"
        f"Answer using only the context above and cite [S#] labels."
    )
    completion = llm.generate(SYSTEM_PROMPT, user_prompt)
    return {"answer": completion, "sources": sources, "context_used": context}
