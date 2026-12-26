import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import EMBEDDING_DIMENSIONS, Chunk, Document, DocumentStatus
from tests.conftest import OWNER

pytestmark = pytest.mark.usefixtures("login")


def make_document(sha256: str = "a" * 64) -> Document:
    return Document(user_id=OWNER, filename="guide.pdf", sha256=sha256, size_bytes=10)


def make_chunk(document: Document, position: int, hot: int = 0) -> Chunk:
    embedding = [0.0] * EMBEDDING_DIMENSIONS
    embedding[hot] = 1.0
    return Chunk(
        document_id=document.id,
        position=position,
        text=f"passage {position}",
        headings=["Setup", "Install"],
        page_start=1,
        page_end=2,
        embedding=embedding,
        embedding_model="test-model",
    )


def test_new_document_starts_queued(session: Session) -> None:
    document = make_document()
    session.add(document)
    session.flush()
    session.refresh(document)
    assert document.status is DocumentStatus.QUEUED
    assert document.created_at.tzinfo is not None


def test_deleting_a_document_deletes_only_its_chunks(session: Session) -> None:
    doomed, kept = make_document("a" * 64), make_document("b" * 64)
    session.add_all([doomed, kept])
    session.flush()
    session.add_all([make_chunk(doomed, 0), make_chunk(doomed, 1), make_chunk(kept, 0)])
    session.flush()

    session.execute(delete(Document).where(Document.id == doomed.id))

    assert session.scalars(select(Chunk.document_id)).all() == [kept.id]


def test_one_person_cannot_have_the_same_file_twice(session: Session) -> None:
    session.add_all([make_document(), make_document()])
    with pytest.raises(IntegrityError, match="uq_documents_user_id_sha256"):
        session.flush()


def test_chunk_position_is_unique_within_a_document(session: Session) -> None:
    document = make_document()
    session.add(document)
    session.flush()
    session.add_all([make_chunk(document, 0), make_chunk(document, 0)])
    with pytest.raises(IntegrityError, match="uq_chunks_document_id_position"):
        session.flush()


def test_unknown_status_is_rejected(session: Session) -> None:
    document = make_document()
    session.add(document)
    session.flush()
    with pytest.raises(IntegrityError, match="ck_documents_status"):
        session.connection().exec_driver_sql("UPDATE documents SET status = 'lost'")


def test_closest_chunk_is_found_by_vector(session: Session) -> None:
    document = make_document()
    session.add(document)
    session.flush()
    session.add_all([make_chunk(document, i, hot=i) for i in range(3)])
    session.flush()
    query = [0.0] * EMBEDDING_DIMENSIONS
    query[1], query[2] = 1.0, 0.5

    nearest = session.scalars(
        select(Chunk.position).order_by(Chunk.embedding.cosine_distance(query))
    ).all()

    assert nearest == [1, 2, 0]
    assert session.scalar(select(func.count()).select_from(Chunk)) == 3
