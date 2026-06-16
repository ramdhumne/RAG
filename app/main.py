"""RAGpipe — end-to-end Retrieval-Augmented Generation web app.

Run:  uvicorn app.main:app --reload
"""

# Apply patches for compatibility issues
from . import patches as _patches

import datetime as dt
import os
import secrets
import uuid

from fastapi import (
    Depends, FastAPI, File, Form, HTTPException, Request, UploadFile, status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import OAuth2PasswordRequestForm
from fastapi.staticfiles import StaticFiles
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from sqlalchemy.orm import Session

from .auth import (
    authenticate_user, create_access_token, get_current_user, hash_password,
)
from .config import get_settings
from .database import Document, PasswordResetToken, User, get_db, init_db
from .schemas import (
    DocumentOut, ForgotPasswordRequest, QueryRequest, QueryResponse,
    ResetPasswordRequest, Token, UserCreate,
)
from .security import sanitize_filename, validate_extension, validate_magic
from .services import ingestion, chunking, rag, vectorstore

settings = get_settings()
limiter = Limiter(key_func=get_remote_address)

app = FastAPI(title="RAGpipe", version="1.0.0")
app.state.limiter = limiter

os.makedirs(settings.upload_dir, exist_ok=True)
os.makedirs(os.path.dirname(settings.database_url.replace("sqlite:///", "")) or ".", exist_ok=True)


@app.on_event("startup")
def _startup() -> None:
    init_db()


# --------------------------------------------------------------------------- #
# Middleware & error handlers
# --------------------------------------------------------------------------- #
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RateLimitExceeded)
def _rate_limit_handler(request: Request, exc: RateLimitExceeded):
    return JSONResponse(status_code=429, content={"detail": "Rate limit exceeded. Slow down."})


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; "
        "script-src 'self' 'unsafe-inline'; connect-src 'self'"
    )
    return response


# --------------------------------------------------------------------------- #
# Auth routes
# --------------------------------------------------------------------------- #
@app.post("/api/auth/register", response_model=Token)
@limiter.limit("5/minute")
def register(request: Request, payload: UserCreate, db: Session = Depends(get_db)):
    if db.query(User).filter(User.email == payload.email).first():
        raise HTTPException(status_code=400, detail="Email already registered")
    user = User(email=payload.email, hashed_password=hash_password(payload.password))
    db.add(user)
    db.commit()
    return Token(access_token=create_access_token(user.email))


@app.post("/api/auth/login", response_model=Token)
@limiter.limit("10/minute")
def login(request: Request, form: OAuth2PasswordRequestForm = Depends(),
          db: Session = Depends(get_db)):
    user = authenticate_user(db, form.username, form.password)
    if not user:
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    return Token(access_token=create_access_token(user.email))


@app.post("/api/auth/forgot-password")
@limiter.limit("5/minute")
def forgot_password(request: Request, payload: ForgotPasswordRequest,
                    db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email).first()
    # Always return 200 — don't reveal whether the email exists.
    if not user:
        return {"message": "If that email is registered, a reset token has been generated."}

    # Expire any existing unused tokens for this email.
    db.query(PasswordResetToken).filter(
        PasswordResetToken.email == payload.email,
        PasswordResetToken.used == False,
    ).delete()

    token = secrets.token_urlsafe(32)
    expires_at = dt.datetime.utcnow() + dt.timedelta(hours=1)
    db.add(PasswordResetToken(token=token, email=payload.email, expires_at=expires_at))
    db.commit()

    # In production, email the token to the user.
    # For this deployment, it is returned in the response so the user can copy it.
    return {"message": "Reset token generated.", "reset_token": token}


@app.post("/api/auth/reset-password")
@limiter.limit("5/minute")
def reset_password(request: Request, payload: ResetPasswordRequest,
                   db: Session = Depends(get_db)):
    now = dt.datetime.utcnow()
    reset = db.query(PasswordResetToken).filter(
        PasswordResetToken.token == payload.token,
        PasswordResetToken.used == False,
        PasswordResetToken.expires_at > now,
    ).first()
    if not reset:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")

    user = db.query(User).filter(User.email == reset.email).first()
    if not user:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")

    user.hashed_password = hash_password(payload.password)
    reset.used = True
    db.commit()
    return {"message": "Password reset successfully. You can now sign in."}


# --------------------------------------------------------------------------- #
# Document routes
# --------------------------------------------------------------------------- #
@app.post("/api/documents", response_model=DocumentOut)
@limiter.limit("20/minute")
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    safe_name = sanitize_filename(file.filename or "upload")
    try:
        ext = validate_extension(safe_name)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Stream to disk while enforcing the size cap.
    doc_uid = str(uuid.uuid4())
    dest = os.path.join(settings.upload_dir, f"{doc_uid}{ext}")
    size = 0
    head = b""
    with open(dest, "wb") as out:
        while chunk := await file.read(1024 * 1024):
            if not head:
                head = chunk[:8]
            size += len(chunk)
            if size > settings.max_upload_bytes:
                out.close()
                os.remove(dest)
                raise HTTPException(
                    status_code=413,
                    detail=f"File exceeds {settings.max_upload_mb} MB limit",
                )
            out.write(chunk)

    try:
        validate_magic(ext, head)
    except ValueError as e:
        os.remove(dest)
        raise HTTPException(status_code=400, detail=str(e))

    doc = Document(
        doc_uid=doc_uid, filename=safe_name, file_type=ext,
        status="processing", owner_id=user.id,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    # Synchronous ingestion keeps the project easy to run. For very large
    # corpora this is where you would hand off to a background worker.
    try:
        segments = ingestion.load_file(dest, ext)
        if not segments:
            raise ValueError("No extractable text found in file")
        chunks = chunking.chunk_segments(segments, settings.chunk_size, settings.chunk_overlap)
        n = vectorstore.index_document(doc_uid, chunks)
        doc.n_chunks = n
        doc.status = "ready"
    except Exception as e:  # noqa: BLE001
        doc.status = "failed"
        doc.error = str(e)[:500]
    db.commit()
    db.refresh(doc)
    return doc


@app.get("/api/documents", response_model=list[DocumentOut])
def list_documents(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    docs = db.query(Document).filter(Document.owner_id == user.id) \
        .order_by(Document.created_at.desc()).all()
    return docs


@app.delete("/api/documents/{doc_uid}")
def delete_document(doc_uid: str, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    doc = db.query(Document).filter(
        Document.doc_uid == doc_uid, Document.owner_id == user.id,
    ).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    vectorstore.delete_document(doc_uid)
    path = os.path.join(settings.upload_dir, f"{doc_uid}{doc.file_type}")
    if os.path.exists(path):
        os.remove(path)
    db.delete(doc)
    db.commit()
    return {"deleted": doc_uid}


@app.post("/api/query", response_model=QueryResponse)
@limiter.limit("30/minute")
def query(request: Request, payload: QueryRequest,
          user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # Ownership check — a user can only query their own documents.
    doc = db.query(Document).filter(
        Document.doc_uid == payload.doc_uid, Document.owner_id == user.id,
    ).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    if doc.status != "ready":
        raise HTTPException(status_code=409, detail=f"Document is '{doc.status}', not ready")

    try:
        result = rag.answer(payload.doc_uid, payload.question, payload.top_k)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"LLM error: {e}")
    return result


@app.get("/api/health")
def health():
    return {"status": "ok", "provider": settings.llm_provider, "model": settings.llm_model}


# --------------------------------------------------------------------------- #
# Frontend (served last so /api routes take precedence)
# --------------------------------------------------------------------------- #
_static_dir = os.path.join(os.path.dirname(__file__), "..", "static")


@app.get("/")
def index():
    return FileResponse(os.path.join(_static_dir, "index.html"))


app.mount("/", StaticFiles(directory=_static_dir), name="static")
