from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    ARRAY,
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    Numeric,
    Text,
    UniqueConstraint,
    Uuid,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import INET, JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

EMBEDDING_DIMENSIONS = 1024


class Base(DeclarativeBase):
    # Predictable constraint names, so later migrations can refer to them.
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {str: Text, datetime: DateTime(timezone=True)}  # noqa: RUF012


class User(Base):
    """A person who can log in, with a password, with Google, or with either."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('admin', 'member')", name="role"),
        # Sam and sam are the same person.
        Index("uq_users_username_lower", text("lower(username)"), unique=True),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.uuidv7())
    # What they log in with, next to their password. People who only use Google have none.
    username: Mapped[str | None]
    # Only for contact, never to tell who someone is, so two accounts may have the same one.
    email: Mapped[str]
    name: Mapped[str]
    role: Mapped[str] = mapped_column(server_default="member")
    # Empty until they show that the address is theirs. Passwords are only reset by email after.
    email_verified_at: Mapped[datetime | None]
    # Once set, they can't log in.
    disabled_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class PasswordCredential(Base):
    """Someone's password. People who only use Google have none."""

    __tablename__ = "password_credentials"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    # Argon2id. The text includes its salt and settings.
    password_hash: Mapped[str]
    changed_at: Mapped[datetime] = mapped_column(server_default=func.now())


class OAuthAccount(Base):
    """An account elsewhere that someone logs in with."""

    __tablename__ = "oauth_accounts"
    __table_args__ = (
        CheckConstraint("provider IN ('google')", name="provider"),
        UniqueConstraint("user_id", "provider"),
    )

    # Together the key, so one Google account can never open two people's accounts.
    provider: Mapped[str] = mapped_column(primary_key=True)
    # The provider's permanent ID for them. Unlike an email address, it never changes.
    provider_account_id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class LoginSession(Base):
    """A browser that is logged in."""

    __tablename__ = "sessions"
    __table_args__ = (CheckConstraint("octet_length(token_hash) = 32", name="token_hash"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.uuidv7())
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # SHA-256 of the code in the browser's cookie. The code itself is never stored, so a copy
    # of the database can't be used to log in.
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    ip_address: Mapped[str | None] = mapped_column(INET)
    user_agent: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_used_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(index=True)


class AuthToken(Base):
    """A link sent by email that works once."""

    __tablename__ = "auth_tokens"
    __table_args__ = (
        CheckConstraint("purpose IN ('verify_email', 'reset_password')", name="purpose"),
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.uuidv7())
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str]
    # SHA-256 of the code in the link, which is never stored either.
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(index=True)
    used_at: Mapped[datetime | None]


class RateLimit(Base):
    """How often something was tried since it was first tried (see app/rate_limits.py)."""

    __tablename__ = "rate_limits"

    # A hash of what is limited, and for whom.
    key: Mapped[bytes] = mapped_column(LargeBinary, primary_key=True)
    count: Mapped[int]
    ends_at: Mapped[datetime] = mapped_column(index=True)


class DocumentStatus(StrEnum):
    QUEUED = "queued"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        # The same file uploaded twice by one person is a duplicate.
        UniqueConstraint("user_id", "sha256"),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        CheckConstraint("kind IN ('pdf', 'docx', 'md', 'txt')", name="kind"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.uuidv7())
    # Someone who still has documents can't be deleted, because the app has to delete the
    # files too.
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    filename: Mapped[str]
    # Fingerprint of the file's contents, which is also its name on disk. People who uploaded
    # the same file share the one there.
    sha256: Mapped[str]
    size_bytes: Mapped[int]
    # How the file is read, and its extension on disk: pdf, docx, md or txt.
    kind: Mapped[str] = mapped_column(server_default="pdf")
    status: Mapped[DocumentStatus] = mapped_column(
        Enum(
            DocumentStatus,
            name="status",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=lambda statuses: [s.value for s in statuses],
        ),
        server_default=DocumentStatus.QUEUED.value,
    )
    error: Mapped[str | None]
    page_count: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class Chunk(Base):
    """A searchable passage of a document."""

    __tablename__ = "chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "position"),
        CheckConstraint("page_end >= page_start", name="page_order"),
        Index("ix_chunks_words", "words", postgresql_using="gin"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.uuidv7())
    document_id: Mapped[UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    position: Mapped[int]
    text: Mapped[str]
    # Section titles above this passage, outermost first.
    headings: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    # Empty for formats without pages, such as Markdown.
    page_start: Mapped[int | None]
    page_end: Mapped[int | None]
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    # Vectors from different models can't be compared, so record which one made this.
    embedding_model: Mapped[str]
    # The words in the headings and text, for keyword search. Postgres fills this in itself
    # (see migration 0004). Deferred: only Postgres needs it, so it isn't loaded.
    words: Mapped[str] = mapped_column(
        TSVECTOR, Computed("passage_words(headings, text)", persisted=True), deferred=True
    )


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.uuidv7())
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str]
    # The documents it was last limited to. Empty means all. Some may be deleted by now.
    document_ids: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid), server_default="{}")
    pinned: Mapped[bool] = mapped_column(server_default=false())
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # When something was last asked, so the list can show recent conversations first.
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Message(Base):
    """A question and its answer."""

    __tablename__ = "messages"

    # Ids are made in time order, so sorting by id gives the order of the conversation.
    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.uuidv7())
    conversation_id: Mapped[UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    question: Mapped[str]
    # Empty until the answer is finished, and for good if it was stopped or failed.
    answer: Mapped[str | None]
    # False when the documents didn't contain an answer.
    found: Mapped[bool | None]
    answer_model: Mapped[str | None]
    prompt_version: Mapped[str | None]
    # Your verdict on the answer: thumbs up or down, and why. Empty until you give one.
    helpful: Mapped[bool | None]
    feedback_note: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class MessageCitation(Base):
    """A source of an answer. Holds its own copy of what was cited, because the passages of
    a document are replaced when it is indexed again."""

    __tablename__ = "message_citations"

    message_id: Mapped[UUID] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True
    )
    number: Mapped[int] = mapped_column(primary_key=True)  # as shown in the answer, like [2]
    # Empty once the document is deleted. The answer still says which file it came from.
    document_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), index=True
    )
    filename: Mapped[str]
    page_start: Mapped[int | None]
    page_end: Mapped[int | None]
    # Section titles above the passage. These and the text are emptied when the document is deleted.
    headings: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    text: Mapped[str]


class QueryTrace(Base):
    """How an answer was made. What each part holds is described in app/tracing.py."""

    __tablename__ = "query_traces"
    __table_args__ = (
        CheckConstraint("outcome IN ('answered', 'failed', 'stopped')", name="outcome"),
    )

    message_id: Mapped[UUID] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True
    )
    outcome: Mapped[str]
    error: Mapped[str | None]
    question: Mapped[str | None]
    document_ids: Mapped[list[UUID] | None] = mapped_column(ARRAY(Uuid))
    candidates: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    removed_citations: Mapped[list[int]] = mapped_column(ARRAY(Integer))
    rerank_error: Mapped[str | None]
    timings_ms: Mapped[dict[str, int]] = mapped_column(JSONB)
    tokens: Mapped[dict[str, int]] = mapped_column(JSONB)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric)
    versions: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Spending(Base):
    """What one paid call used (see app/budget.py)."""

    __tablename__ = "spending"

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=func.uuidv7())
    day: Mapped[date] = mapped_column(index=True)  # in UTC
    # Who it was for. Empty for tools run by hand, and once that person is deleted.
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    model: Mapped[str]
    tokens: Mapped[int] = mapped_column(BigInteger)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric)
