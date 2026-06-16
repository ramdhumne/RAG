"""Ingestion layer. Turns ANY supported file into a list of `Segment`s.

A Segment is a piece of text plus metadata (page number, row, sheet, json
path, etc.) so that retrieved context can always be cited back to its origin.

Supported:
  unstructured : .pdf .txt .md
  structured   : .csv .xlsx .xls
  semi/struct. : .json
  documents    : .docx
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Segment:
    text: str
    meta: dict[str, Any] = field(default_factory=dict)


SUPPORTED_EXTENSIONS = {
    ".pdf", ".txt", ".md", ".csv", ".xlsx", ".xls", ".json", ".docx",
}


def detect_type(filename: str) -> str:
    return os.path.splitext(filename)[1].lower()


# --------------------------------------------------------------------------- #
# Individual loaders
# --------------------------------------------------------------------------- #
def _load_pdf(path: str) -> list[Segment]:
    import fitz  # PyMuPDF

    segs: list[Segment] = []
    with fitz.open(path) as doc:
        for page_no, page in enumerate(doc, start=1):
            text = page.get_text("text").strip()
            if text:
                segs.append(Segment(text=text, meta={"page": page_no}))
    return segs


def _load_text(path: str) -> list[Segment]:
    with open(path, "r", encoding="utf-8", errors="ignore") as fh:
        return [Segment(text=fh.read())]


def _load_docx(path: str) -> list[Segment]:
    import docx

    document = docx.Document(path)
    parts: list[str] = [p.text for p in document.paragraphs if p.text.strip()]
    # Include tables as pipe-delimited rows.
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return [Segment(text="\n".join(parts))]


def _load_csv(path: str) -> list[Segment]:
    import pandas as pd

    df = pd.read_csv(path)
    return _dataframe_to_segments(df, sheet=None)


def _load_excel(path: str) -> list[Segment]:
    import pandas as pd

    segs: list[Segment] = []
    xls = pd.ExcelFile(path)
    for sheet in xls.sheet_names:
        df = xls.parse(sheet)
        segs.extend(_dataframe_to_segments(df, sheet=sheet))
    return segs


def _dataframe_to_segments(df, sheet: str | None) -> list[Segment]:
    """Each row becomes one segment, rendered as `col: value` lines so the
    column context travels with the value. This keeps tabular meaning intact
    for the embedder instead of dumping raw comma-separated numbers."""
    segs: list[Segment] = []
    columns = [str(c) for c in df.columns]
    for idx, row in df.iterrows():
        lines = [f"{col}: {row[orig]}" for col, orig in zip(columns, df.columns)]
        meta: dict[str, Any] = {"row": int(idx) + 1}
        if sheet is not None:
            meta["sheet"] = sheet
        segs.append(Segment(text="\n".join(lines), meta=meta))
    return segs


def _load_json(path: str) -> list[Segment]:
    """Flatten a JSON document. A top-level list becomes one segment per item;
    anything else is pretty-printed into a single segment."""
    with open(path, "r", encoding="utf-8", errors="ignore") as fh:
        data = json.load(fh)

    if isinstance(data, list):
        return [
            Segment(text=json.dumps(item, ensure_ascii=False, indent=2),
                    meta={"index": i})
            for i, item in enumerate(data)
        ]
    return [Segment(text=json.dumps(data, ensure_ascii=False, indent=2))]


_LOADERS = {
    ".pdf": _load_pdf,
    ".txt": _load_text,
    ".md": _load_text,
    ".docx": _load_docx,
    ".csv": _load_csv,
    ".xlsx": _load_excel,
    ".xls": _load_excel,
    ".json": _load_json,
}


def load_file(path: str, ext: str) -> list[Segment]:
    """Dispatch to the right loader. Raises ValueError for unsupported types."""
    loader = _LOADERS.get(ext.lower())
    if loader is None:
        raise ValueError(f"Unsupported file type: {ext}")
    segments = loader(path)
    # Drop empty segments.
    return [s for s in segments if s.text and s.text.strip()]
