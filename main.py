from contextlib import asynccontextmanager
import logging
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import List, Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from auth import auth_router, get_current_user, init_auth_db
from chunking import chunk_documents
from config import (
    ASSETS_DIR,
    CORS_ORIGINS,
    DEFAULT_RETENTION_DAYS,
    DEFAULT_RETRIEVAL_K,
    UPLOAD_TMP_DIR,
)
from ingestion import extract_multimodal_elements
from retrieval import query_student_materials
from storage import (
    _course_user_filter,
    delete_course_documents,
    get_all_courses,
    get_course_stats,
    index_documents,
    prune_expired_documents,
)
from vectordb import get_vector_store

logger = logging.getLogger(__name__)

FRONTEND_DIR = Path(__file__).resolve().parent / "frontend"
ASSETS_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_TMP_DIR.mkdir(parents=True, exist_ok=True)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize auth DB and clean up expired vectors when the server starts."""
    init_auth_db()
    try:
        evicted = prune_expired_documents()
        print(f"[Startup] Cleaned {evicted} expired document vectors.")
    except Exception as exc:
        print(f"[Startup] Vector store initialized: {exc}")
    yield


# -----------------------------------------------------------------------------
# FastAPI App Initialization
# -----------------------------------------------------------------------------
app = FastAPI(
    title="CampusRAG API",
    version="1.0.0",
    description="FastAPI backend providing scoped course queries, diagram extraction, and TTL vector lifecycle.",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=bool(CORS_ORIGINS),
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/frontend", StaticFiles(directory=FRONTEND_DIR), name="frontend")
app.include_router(auth_router)


# -----------------------------------------------------------------------------
# Pydantic Schemas
# -----------------------------------------------------------------------------
class Citation(BaseModel):
    source: str
    page_number: int
    element_type: str


class QueryRequest(BaseModel):
    query: str = Field(..., min_length=1, example="What are the phases of mitosis?")
    course_id: str = Field(..., min_length=1, example="BIO101")
    k: Optional[int] = Field(default=DEFAULT_RETRIEVAL_K, ge=1, le=20)


class QueryResponse(BaseModel):
    query: str
    course_id: str
    answer: str
    referenced_images: List[str]
    citations: List[Citation]


class IngestResponse(BaseModel):
    status: str
    filename: str
    course_id: str
    total_elements_extracted: int
    chunks_indexed: int
    retention_days: int
    expires_at: Optional[int] = None
    message: str


class CourseStatsResponse(BaseModel):
    course_id: str
    total_vectors: int
    sources: List[str]


class PruneResponse(BaseModel):
    status: str
    evicted_count: int
    message: str


class HealthResponse(BaseModel):
    status: str
    version: str
    openai_key_configured: bool
    total_vectors: int


@app.get("/", include_in_schema=False)
def root():
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/assets/{user_folder}/{filename}", tags=["Assets"])
def get_user_asset(user_folder: str, filename: str, current_user: dict = Depends(get_current_user)):
    expected = f"user_{current_user['id']}"
    if user_folder != expected:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")
    base_dir = (ASSETS_DIR / expected).resolve()
    target = (base_dir / filename).resolve()
    if target.parent != base_dir or not target.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found.")
    return FileResponse(target)


# -----------------------------------------------------------------------------
# API Endpoints
# -----------------------------------------------------------------------------
@app.get("/health", response_model=HealthResponse, tags=["Health"])
def health_check():
    """Returns system status and vector store health."""
    total_vectors = 0
    try:
        store = get_vector_store()
        total_vectors = store._collection.count()
    except Exception as err:
        print(f"Healthcheck warning: {err}")

    return HealthResponse(
        status="healthy",
        version="1.0.0",
        openai_key_configured=bool(os.getenv("OPENAI_API_KEY")),
        total_vectors=total_vectors,
    )


@app.get("/debug/vectordb", tags=["Debug"])
def debug_vectordb(course_id: Optional[str] = None, current_user: dict = Depends(get_current_user)):
    """Return raw vector store contents for the logged-in student, optionally filtered by course_id."""
    store = get_vector_store()
    where = (
        _course_user_filter(course_id, current_user["id"])
        if course_id
        else {"user_id": int(current_user["id"])}
    )
    raw = store._collection.get(where=where, include=["documents", "metadatas"])
    ids = raw.get("ids") or []
    docs = raw.get("documents") or []
    metas = raw.get("metadatas") or []
    return [
        {
            "vector_id": ids[i] if i < len(ids) else None,
            "content": doc,
            "metadata": metas[i] if i < len(metas) else {},
        }
        for i, doc in enumerate(docs)
    ]


@app.post("/ingest", response_model=IngestResponse, status_code=status.HTTP_201_CREATED, tags=["Ingestion"])
def ingest_document(
    file: UploadFile = File(..., description="Document (PDF, DOCX, PPTX, TXT)"),
    course_id: str = Form(..., description="Course identifier (e.g. CS101)"),
    retention_days: int = Form(default=DEFAULT_RETENTION_DAYS, ge=1, le=3650, description="Days before documents expire (TTL)"),
    current_user: dict = Depends(get_current_user),
):
    """
    Uploads a document, extracts text, tables, and visual figures (with vision LLM summary),
    chunks narrative text, and indexes into Chroma with an expiration timestamp for the student.
    """
    clean_filename = Path(file.filename or "").name.strip()
    if not clean_filename or clean_filename in {".", ".."}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file has no valid filename.")

    clean_course_id = course_id.strip()
    if not clean_course_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Course ID cannot be empty.")

    temp_path = UPLOAD_TMP_DIR / f"{uuid.uuid4()}_{clean_filename}"
    user_assets_dir = ASSETS_DIR / f"user_{current_user['id']}"

    try:
        with open(temp_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        # 1. Extract multimodal elements using the clean original filename as source
        raw_elements = extract_multimodal_elements(
            file_path=str(temp_path),
            course_id=clean_course_id,
            output_dir=str(user_assets_dir),
            source_name=clean_filename,
        )

        # 2. Chunk text passages while keeping tables & image summaries intact
        chunked_docs = chunk_documents(raw_elements)
        if not chunked_docs:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="No extractable text, tables, or diagrams were found in the uploaded file.",
            )

        # 3. Index with TTL retention and student ownership in Chroma
        expires_at = index_documents(
            chunked_docs,
            retention_days=retention_days,
            user_id=current_user["id"],
        )
        if not expires_at:
            expires_at = int(time.time()) + (retention_days * 24 * 60 * 60)

        return IngestResponse(
            status="success",
            filename=clean_filename,
            course_id=clean_course_id,
            total_elements_extracted=len(raw_elements),
            chunks_indexed=len(chunked_docs),
            retention_days=retention_days,
            expires_at=expires_at,
            message=f"Indexed {len(chunked_docs)} chunks for course '{clean_course_id}'. Documents expire in {retention_days} days.",
        )

    except HTTPException:
        raise
    except Exception:
        logger.exception("Failed to process document '%s' for user %s", clean_filename, current_user["id"])
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to process document. Check server logs for details.",
        )
    finally:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass


@app.post("/query", response_model=QueryResponse, tags=["Query & Tutor"])
def query_course(request: QueryRequest, current_user: dict = Depends(get_current_user)):
    """
    Queries the AI tutor with course- and student-scoped vector retrieval.
    Returns the answer, citations, and diagram URLs.
    """
    try:
        answer, images, citations = query_student_materials(
            query=request.query,
            course_id=request.course_id,
            k=request.k or DEFAULT_RETRIEVAL_K,
            user_id=current_user["id"],
        )
        return QueryResponse(
            query=request.query,
            course_id=request.course_id,
            answer=answer,
            referenced_images=images,
            citations=citations,
        )
    except HTTPException:
        raise
    except Exception:
        logger.exception("Query failed for user %s", current_user["id"])
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Query failed. Check server logs for details.",
        )


@app.get("/courses", tags=["Document Management"])
def list_courses(current_user: dict = Depends(get_current_user)):
    """Lists all distinct course IDs indexed for the authenticated student."""
    try:
        return {"courses": get_all_courses(user_id=current_user["id"])}
    except Exception:
        logger.exception("Failed to list courses for user %s", current_user["id"])
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to list courses.",
        )


@app.get("/documents/{course_id}", response_model=CourseStatsResponse, tags=["Document Management"])
def get_course_info(course_id: str, current_user: dict = Depends(get_current_user)):
    """Retrieves document count and source filenames indexed for the student's course."""
    try:
        stats = get_course_stats(course_id=course_id, user_id=current_user["id"])
        return CourseStatsResponse(**stats)
    except Exception:
        logger.exception("Failed to get course stats for user %s", current_user["id"])
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get course stats.",
        )


@app.delete("/documents/{course_id}", tags=["Document Management"])
def delete_course(course_id: str, current_user: dict = Depends(get_current_user)):
    """Deletes all indexed vectors belonging to the student's course."""
    try:
        deleted = delete_course_documents(course_id=course_id, user_id=current_user["id"])
        return {
            "status": "success",
            "course_id": course_id,
            "deleted_vectors": deleted,
            "message": f"Deleted {deleted} vectors for course '{course_id}'.",
        }
    except Exception:
        logger.exception("Failed to delete course documents for user %s", current_user["id"])
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete course documents.",
        )


@app.post("/documents/prune", response_model=PruneResponse, tags=["Document Management"])
def prune_expired(current_user: dict = Depends(get_current_user)):
    """Manually triggers TTL cleanup of expired vectors."""
    try:
        evicted = prune_expired_documents()
        return PruneResponse(
            status="success",
            evicted_count=evicted,
            message=f"TTL pruning complete. Evicted {evicted} expired vectors.",
        )
    except Exception:
        logger.exception("TTL pruning failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Pruning failed.",
        )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
