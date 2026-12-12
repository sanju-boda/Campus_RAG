import time
from pathlib import Path
from typing import List, Optional
from langchain_chroma import Chroma
from langchain_core.documents import Document

from config import ASSETS_DIR, DEFAULT_RETENTION_DAYS
from vectordb import get_vector_store


def _cleanup_image_files(metadatas: List[dict]) -> int:
    """Remove extracted diagram files referenced by deleted vector records."""
    assets_root = ASSETS_DIR.resolve()
    removed = 0
    seen_paths = set()
    for meta in metadatas or []:
        if not meta:
            continue
        raw_path = meta.get("image_path")
        if not raw_path or raw_path in seen_paths:
            continue
        seen_paths.add(raw_path)
        try:
            target = Path(raw_path).resolve()
            if target.is_relative_to(assets_root) and target.is_file():
                target.unlink()
                removed += 1
        except OSError:
            pass
    return removed


def prune_expired_documents(vectorstore: Optional[Chroma] = None) -> int:
    """
    Deletes all vector documents whose expiration timestamp is older
    than the current Unix time, along with their extracted image assets.
    """
    if vectorstore is None:
        vectorstore = get_vector_store()

    collection = vectorstore._collection
    current_ts = int(time.time())

    expired_records = collection.get(
        where={"expires_at": {"$lt": current_ts}},
        include=["metadatas"],
    )
    ids = expired_records.get("ids") or []
    count = len(ids)

    if count > 0:
        _cleanup_image_files(expired_records.get("metadatas") or [])
        collection.delete(where={"expires_at": {"$lt": current_ts}})
        print(f"TTL cleanup: Evicted {count} expired document vectors.")
    else:
        print("TTL cleanup: No expired documents found.")

    return count


def index_documents(
    docs: List[Document],
    retention_days: int = DEFAULT_RETENTION_DAYS,
    user_id: Optional[int] = None,
    vectorstore: Optional[Chroma] = None,
) -> int:
    """
    Runs TTL cleanup, attaches expiration timestamps and user ownership
    to documents, and upserts them into the Chroma vector store.
    Returns the expires_at Unix timestamp.
    """
    if vectorstore is None:
        vectorstore = get_vector_store()

    if not docs:
        print("No documents to index")
        return 0

    prune_expired_documents(vectorstore)

    created_at = int(time.time())
    expires_at = created_at + (retention_days * 24 * 60 * 60)

    for doc in docs:
        doc.metadata["created_at"] = created_at
        doc.metadata["expires_at"] = expires_at
        if user_id is not None:
            doc.metadata["user_id"] = int(user_id)

    vectorstore.add_documents(docs)
    print(f"Successfully indexed {len(docs)} documents into Chroma (Expires in {retention_days} days)")
    return expires_at


def _course_user_filter(course_id: str, user_id: Optional[int] = None) -> dict:
    if user_id is None:
        return {"course_id": course_id}
    return {"$and": [{"course_id": course_id}, {"user_id": int(user_id)}]}


def get_all_courses(user_id: Optional[int] = None) -> List[str]:
    collection = get_vector_store()._collection
    kwargs = {"include": ["metadatas"]}
    if user_id is not None:
        kwargs["where"] = {"user_id": int(user_id)}
    result = collection.get(**kwargs)
    metadatas = result["metadatas"] or []
    courses = {
        metadata["course_id"]
        for metadata in metadatas
        if metadata and metadata.get("course_id")
    }
    return sorted(courses)


def get_course_stats(course_id: str, user_id: Optional[int] = None) -> dict:
    collection = get_vector_store()._collection
    result = collection.get(
        where=_course_user_filter(course_id, user_id),
        include=["metadatas"],
    )
    metadatas = result["metadatas"] or []
    sources = {
        metadata["source"]
        for metadata in metadatas
        if metadata and metadata.get("source")
    }
    return {
        "course_id": course_id,
        "total_vectors": len(result["ids"]),
        "sources": sorted(sources),
    }


def delete_course_documents(course_id: str, user_id: Optional[int] = None) -> int:
    collection = get_vector_store()._collection
    result = collection.get(
        where=_course_user_filter(course_id, user_id),
        include=["metadatas"],
    )
    ids = result.get("ids") or []
    if ids:
        _cleanup_image_files(result.get("metadatas") or [])
        collection.delete(ids=ids)
    return len(ids)
