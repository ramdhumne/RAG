# RAGpipe — End-to-End Retrieval-Augmented Generation Pipeline

Upload **any** document — PDF, Word, Excel, CSV, JSON, Markdown or plain text —
and ask questions about it. RAGpipe parses the file, splits it into chunks,
embeds them into a vector store, and at query time retrieves only the relevant
passages and injects them into the language model's **context window**, scoped
strictly to the document you selected. Every answer cites the exact page / row /
section it came from.

A secure FastAPI web app with authentication, per-user document isolation,
upload hardening, and rate limiting.

---

## Why "the data stays in the context window"

Each uploaded document gets its **own isolated vector collection**. When you ask
a question, RAGpipe:

1. embeds your question,
2. retrieves the top-`k` most similar chunks **from that document only**,
3. assembles them into a labelled context block, and
4. places that block directly inside the LLM prompt with the instruction
   *"answer only from this context."*

So the model never answers from general knowledge or from a different file — the
retrieved passages from *your* document are what occupy its context window.

---

## Supported data types

| Category        | Formats                        | How it is handled                                   |
|-----------------|--------------------------------|-----------------------------------------------------|
| Unstructured    | `.pdf` `.txt` `.md`            | text per page (PDF keeps page numbers)              |
| Documents       | `.docx`                        | paragraphs + tables                                 |
| Structured      | `.csv` `.xlsx` `.xls`          | one segment per row as `column: value` (keeps meaning) |
| Semi-structured | `.json`                        | one segment per list item, or pretty-printed object |

PDFs of any length are supported — pages are extracted individually, chunked,
and indexed.

---

## Architecture

```
                upload                          query
  Browser  ─────────────►  FastAPI  ─────────────►  FastAPI
  (SPA)                       │                         │
                              ▼                         ▼
                     ┌──────────────┐          ┌─────────────────┐
                     │  Ingestion   │          │   Retrieval     │
                     │ pdf/docx/csv │          │ embed question  │
                     │ xlsx/json/txt│          │ top-k from THIS │
                     └──────┬───────┘          │ document only   │
                            ▼                  └────────┬────────┘
                     ┌──────────────┐                   ▼
                     │   Chunking   │          ┌─────────────────┐
                     │  (overlap)   │          │  Build context  │
                     └──────┬───────┘          │  + LLM generate │
                            ▼                  └────────┬────────┘
                     ┌──────────────┐                   ▼
                     │  Embeddings  │            grounded answer
                     │ MiniLM (local)│           + cited sources
                     └──────┬───────┘
                            ▼
                  ┌────────────────────┐
                  │  ChromaDB          │
                  │  1 collection /doc │◄──── retrieval reads here
                  └────────────────────┘
```

Components: **FastAPI** (API + auth), **sentence-transformers** (local
embeddings), **ChromaDB** (persistent vector store), pluggable **LLM provider**
(Ollama / OpenAI / Anthropic), **SQLite** (users + document metadata),
vanilla-JS single-page frontend.

---

## Quick start

```bash
# 1. clone / unzip, then:
cd ragpipe
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 2. configure
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"   # paste into SECRET_KEY

# 3. (default provider) run a local model with Ollama — free, offline
#    https://ollama.com
ollama pull deepseek-coder:6.7b
ollama serve            # if not already running

# 4. launch
uvicorn app.main:app --reload
```

Open **http://localhost:8000**, create an account, upload a document, and start
asking.

The first run downloads the MiniLM embedding model (~90 MB) once.

---

## Switching the LLM provider

Edit `.env`:

```ini
# Local (default, free)
LLM_PROVIDER=ollama
LLM_MODEL=deepseek-coder:6.7b

# OpenAI
LLM_PROVIDER=openai
LLM_MODEL=gpt-4o-mini
OPENAI_API_KEY=sk-...

# Anthropic
LLM_PROVIDER=anthropic
LLM_MODEL=claude-3-5-haiku-20241022
ANTHROPIC_API_KEY=sk-ant-...
```

The retrieval pipeline is identical for every provider; only the final
generation call changes.

---

## API reference

| Method | Path                       | Auth | Purpose                              |
|--------|----------------------------|------|--------------------------------------|
| POST   | `/api/auth/register`       | —    | Create account, returns JWT          |
| POST   | `/api/auth/login`          | —    | Log in, returns JWT                  |
| POST   | `/api/documents`           | ✓    | Upload + index a file                |
| GET    | `/api/documents`           | ✓    | List your documents                  |
| DELETE | `/api/documents/{uid}`     | ✓    | Delete a document + its vectors      |
| POST   | `/api/query`               | ✓    | Ask a question scoped to one document|
| GET    | `/api/health`              | —    | Provider/model status                |

Interactive docs at **http://localhost:8000/docs**.

---

## Security model

- **JWT bearer auth**, bcrypt-hashed passwords (`passlib`).
- **Per-user isolation** — every document and query is checked against the
  owner; you can never read or query another user's data.
- **Upload hardening** — filename sanitisation (path-traversal safe),
  extension allowlist, magic-byte content sniffing, streamed size cap.
- **Rate limiting** (`slowapi`) on auth, upload and query endpoints.
- **Security headers** — `X-Content-Type-Options`, `X-Frame-Options`, CSP,
  `Referrer-Policy`.
- **Restricted CORS**, configured via env.
- **No raw SQL** — all DB access is through the SQLAlchemy ORM.
- **Secrets via environment**, never hard-coded; `.env` is git-ignored.

### Hardening before public deployment
- Set a strong `SECRET_KEY` and lock down `CORS_ORIGINS`.
- Terminate TLS (run behind nginx/Caddy or a managed load balancer).
- Move ingestion to a background worker (Celery/RQ) for large corpora.
- Swap SQLite → Postgres and add per-user storage quotas.

---

## Project layout

```
ragpipe/
├── app/
│   ├── main.py            # FastAPI app, routes, middleware
│   ├── config.py          # env-driven settings
│   ├── database.py        # SQLAlchemy models (User, Document)
│   ├── auth.py            # JWT + password hashing
│   ├── security.py        # upload validation / sanitisation
│   ├── schemas.py         # Pydantic request/response models
│   └── services/
│       ├── ingestion.py   # parsers for every file type
│       ├── chunking.py    # overlap chunker
│       ├── embeddings.py  # sentence-transformers wrapper
│       ├── vectorstore.py # ChromaDB, one collection per document
│       ├── llm.py         # ollama / openai / anthropic client
│       └── rag.py         # retrieve → build context → generate
├── static/                # single-page frontend (html/css/js)
├── requirements.txt
├── .env.example
└── README.md
```

---

## License

MIT — use it freely in your portfolio.
