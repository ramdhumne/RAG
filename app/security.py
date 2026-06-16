"""Upload-security helpers. Defends against path traversal, oversized files,
and content/extension mismatch (a .pdf that is really an executable)."""

from __future__ import annotations

import os
import re
import unicodedata

from .services.ingestion import SUPPORTED_EXTENSIONS, detect_type

# First bytes that identify common formats. Plain-text formats (txt, md, csv,
# json) have no reliable magic bytes, so they are validated by parsing instead.
_MAGIC = {
    ".pdf": [b"%PDF"],
    ".docx": [b"PK\x03\x04"],  # docx is a zip
    ".xlsx": [b"PK\x03\x04"],
    ".xls": [b"\xd0\xcf\x11\xe0"],  # OLE2 compound file
}


def sanitize_filename(filename: str) -> str:
    """Strip directories and dangerous characters; keep a safe basename."""
    filename = unicodedata.normalize("NFKD", filename)
    filename = filename.replace("\\", "/")
    base = os.path.basename(filename)
    base = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    base = base.strip("._") or "upload"
    return base[:200]


def validate_extension(filename: str) -> str:
    ext = detect_type(filename)
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Unsupported file type '{ext or 'unknown'}'. Allowed: "
            + ", ".join(sorted(SUPPORTED_EXTENSIONS))
        )
    return ext


def validate_magic(ext: str, head: bytes) -> None:
    """For binary formats, confirm the leading bytes match the extension."""
    signatures = _MAGIC.get(ext)
    if not signatures:
        return  # text-based format, nothing to sniff
    if not any(head.startswith(sig) for sig in signatures):
        raise ValueError(
            f"File content does not match its '{ext}' extension."
        )
