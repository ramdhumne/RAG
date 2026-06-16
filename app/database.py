"""SQLite + SQLAlchemy. Stores users and document metadata only.
The actual vectors live in ChromaDB; the original files live on disk.
All queries go through the ORM, so they are parameterised (no SQL injection)."""

import datetime as dt

from sqlalchemy import (
    Boolean, Column, DateTime, ForeignKey, Integer, String, create_engine,
)
from sqlalchemy.orm import DeclarativeBase, relationship, sessionmaker

from .config import get_settings

settings = get_settings()

engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(254), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=lambda: dt.datetime.now(dt.timezone.utc))

    documents = relationship("Document", back_populates="owner", cascade="all, delete-orphan")


class Document(Base):
    __tablename__ = "documents"

    id = Column(Integer, primary_key=True, index=True)
    # The Chroma collection name and the public handle for this doc.
    doc_uid = Column(String(36), unique=True, index=True, nullable=False)
    filename = Column(String(255), nullable=False)
    file_type = Column(String(32), nullable=False)
    n_chunks = Column(Integer, default=0)
    status = Column(String(32), default="processing")  # processing | ready | failed
    error = Column(String(512), default="")
    created_at = Column(DateTime, default=lambda: dt.datetime.now(dt.timezone.utc))

    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    owner = relationship("User", back_populates="documents")


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    id = Column(Integer, primary_key=True, index=True)
    token = Column(String(64), unique=True, index=True, nullable=False)
    email = Column(String(254), nullable=False, index=True)
    expires_at = Column(DateTime, nullable=False)
    used = Column(Boolean, default=False)


def init_db() -> None:
    Base.metadata.create_all(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
