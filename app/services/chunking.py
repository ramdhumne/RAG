"""Splits Segments into overlapping chunks small enough to embed well while
keeping the source metadata attached to every chunk."""

from __future__ import annotations

from .ingestion import Segment


def _split_text(text: str, size: int, overlap: int) -> list[str]:
    text = text.strip()
    if len(text) <= size:
        return [text]

    chunks: list[str] = []
    start = 0
    n = len(text)
    while start < n:
        end = min(start + size, n)
        # Try to break on a paragraph/sentence boundary near the end.
        if end < n:
            window = text[start:end]
            for sep in ("\n\n", "\n", ". ", " "):
                pos = window.rfind(sep)
                if pos > size * 0.5:  # only break if reasonably far in
                    end = start + pos + len(sep)
                    break
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= n:
            break
        start = max(end - overlap, start + 1)
    return chunks


def chunk_segments(
    segments: list[Segment], chunk_size: int, overlap: int
) -> list[Segment]:
    """Return a flat list of chunk Segments, each carrying its parent metadata
    plus a `chunk` index."""
    out: list[Segment] = []
    for seg in segments:
        pieces = _split_text(seg.text, chunk_size, overlap)
        for i, piece in enumerate(pieces):
            meta = dict(seg.meta)
            meta["chunk"] = i
            out.append(Segment(text=piece, meta=meta))
    return out
