import uuid
from datetime import date, datetime

from sqlalchemy import JSON, Text, Integer, CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from pgvector.sqlalchemy import Vector


class Base(DeclarativeBase):
    pass


class Repository(Base):
    __tablename__ = "repositories"
    __table_args__ = (UniqueConstraint("owner", "name", name="uq_repository_owner_name"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    # The ingestion service will normalize GitHub names before insertion.
    owner: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Snapshot(Base):
    __tablename__ = "snapshots"
    __table_args__ = (
        UniqueConstraint("repository_id", "commit_sha", name="uq_snapshot_repository_commit"),
        CheckConstraint("status IN ('pending', 'indexing', 'ready', 'failed')", name="ck_snapshot_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    repository_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("repositories.id"), index=True)
    commit_sha: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), server_default="pending")
    error: Mapped[str | None] = mapped_column(String(2000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SourceFile(Base):
    __tablename__ = "source_files"
    __table_args__ = (UniqueConstraint("snapshot_id", "path", name="uq_source_snapshot_path"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("snapshots.id"), index=True)
    path: Mapped[str] = mapped_column(String(500))
    content: Mapped[str] = mapped_column(Text)
    functions: Mapped[list] = mapped_column(JSON)
    imports: Mapped[list] = mapped_column(JSON)


class CodeChunk(Base):
    __tablename__ = 'code_chunks'
    __table_args__ = (
        UniqueConstraint('file_id', 'start_line', 'end_line', name='uq_chunk_file_range'),
        CheckConstraint('start_line >= 1 AND end_line >= start_line', name='ck_chunk_lines'),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('source_files.id', ondelete='CASCADE'), index=True)
    start_line: Mapped[int] = mapped_column(Integer)
    end_line: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20))
    name: Mapped[str | None] = mapped_column(String(500))
    content: Mapped[str] = mapped_column(Text)
    chunker_version: Mapped[str] = mapped_column(String(20), server_default='v1')


class ChunkEmbedding(Base):
    __tablename__ = 'chunk_embeddings'

    chunk_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey('code_chunks.id', ondelete='CASCADE'), primary_key=True,
    )
    profile: Mapped[str] = mapped_column(String(100), primary_key=True)
    vector: Mapped[list] = mapped_column(Vector(768).with_variant(JSON, 'sqlite'))


class ChatSession(Base):
    __tablename__ = 'chat_sessions'
    __table_args__ = (
        UniqueConstraint('id', 'snapshot_id', name='uq_chat_session_snapshot'),
        CheckConstraint(
            '(user_id IS NULL AND owner_key_hash IS NOT NULL AND length(owner_key_hash) = 64) OR '
            '(user_id IS NOT NULL AND owner_key_hash IS NULL)', name='ck_chat_owner_identity'),
        Index('ix_chat_sessions_user_updated', 'user_id', 'updated_at', 'id'),
        Index('ix_chat_sessions_owner_updated', 'owner_key_hash', 'updated_at', 'id'),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('snapshots.id', ondelete='CASCADE'), index=True)
    # Store a digest of the browser credential, never its raw secret.
    owner_key_hash: Mapped[str | None] = mapped_column(String(64))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey('user_accounts.id', ondelete='RESTRICT'))
    title: Mapped[str] = mapped_column(String(120), server_default='New chat')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class InvestigationReport(Base):
    __tablename__ = 'investigation_reports'
    __table_args__ = (
        CheckConstraint("status IN ('answered', 'insufficient_evidence', 'limit_reached')",
                        name='ck_investigation_report_status'),
        ForeignKeyConstraint(['chat_session_id', 'snapshot_id'], ['chat_sessions.id', 'chat_sessions.snapshot_id'],
                             name='fk_investigation_chat_snapshot', ondelete='CASCADE'),
        Index('ix_investigation_reports_chat_created', 'chat_session_id', 'created_at', 'id'),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('snapshots.id', ondelete='CASCADE'), index=True)
    # Legacy reports have no browser owner and remain unassigned.
    chat_session_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    question: Mapped[str] = mapped_column(String(2000))
    status: Mapped[str] = mapped_column(String(30))
    result: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PublicQuota(Base):
    __tablename__ = 'public_quotas'
    __table_args__ = (CheckConstraint('count >= 1', name='ck_public_quota_count'),)

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    action: Mapped[str] = mapped_column(String(20), primary_key=True)
    scope: Mapped[str] = mapped_column(String(64), primary_key=True)
    count: Mapped[int] = mapped_column(Integer)


class UserAccount(Base):
    __tablename__ = 'user_accounts'

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    # Google sub is stable; the email/profile may change. Never link by email.
    google_subject: Mapped[str] = mapped_column(String(255), unique=True)
    email: Mapped[str] = mapped_column(String(320))
    display_name: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuthSession(Base):
    __tablename__ = 'auth_sessions'

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey('user_accounts.id', ondelete='CASCADE'), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
