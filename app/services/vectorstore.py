"""Persistent vector store backed by ChromaDB.

Design choice that satisfies the "retrieve from THAT specific document"
requirement: every uploaded document gets its OWN Chroma collection, named
after its `doc_uid`. A query against a document only ever searches that
document's collection, so context injected into the LLM is guaranteed to
come from the file the user selected — never bleeding across documents."""

from __future__ import annotations

import threading

import chromadb

from ..config import get_settings
from .embeddings import embed_query, embed_texts
from .ingestion import Segment

_settings = get_settings()
_client = None
_lock = threading.Lock()


def _client_instance():
    global _client
    if _client is None:
        with _lock:
            if _client is None:
                _client = chromadb.PersistentClient(path=_settings.chroma_dir)
    return _client


def _collection_name(doc_uid: str) -> str:
    return f"doc_{doc_uid.replace('-', '')}"


def index_document(doc_uid: str, chunks: list[Segment]) -> int:
    """Embed and store every chunk for a document. Returns the chunk count."""
    client = _client_instance()
    name = _collection_name(doc_uid)
    # Fresh collection so re-indexing never leaves stale vectors behind.
    try:
        client.delete_collection(name)
    except Exception:
        pass
    collection = client.create_collection(name, metadata={"doc_uid": doc_uid})

    texts = [c.text for c in chunks]
    embeddings = embed_texts(texts)
    ids = [f"{doc_uid}-{i}" for i in range(len(chunks))]
    metadatas = [{**c.meta, "doc_uid": doc_uid} for c in chunks]

    # Chroma recommends batching large inserts.
    BATCH = 256
    for start in range(0, len(chunks), BATCH):
        end = start + BATCH
        collection.add(
            ids=ids[start:end],
            documents=texts[start:end],
            embeddings=embeddings[start:end],
            metadatas=metadatas[start:end],
        )
    return len(chunks)


def query_document(doc_uid: str, query: str, top_k: int) -> list[dict]:
    """Return the top_k most relevant chunks for `query` from ONE document."""
    client = _client_instance()
    name = _collection_name(doc_uid)
    try:
        collection = client.get_collection(name)
    except Exception:
        return []

    q_emb = embed_query(query)
    res = collection.query(
        query_embeddings=[q_emb],
        n_results=top_k,
        include=["documents", "metadatas", "distances"],
    )
    hits: list[dict] = []
    docs = res.get("documents", [[]])[0]
    metas = res.get("metadatas", [[]])[0]
    dists = res.get("distances", [[]])[0]
    for text, meta, dist in zip(docs, metas, dists):
        hits.append({
            "text": text,
            "meta": meta,
            "score": round(1.0 - float(dist), 4),  # cosine sim from distance
        })
    return hits


def delete_document(doc_uid: str) -> None:
    client = _client_instance()
    try:
        client.delete_collection(_collection_name(doc_uid))
    except Exception:
        pass
