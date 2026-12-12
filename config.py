import os
from pathlib import Path
from typing import List
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def resolve_project_path(env_var: str, default: str) -> Path:
    """Resolve a path from an env var, anchoring relative paths to BASE_DIR."""
    raw = os.getenv(env_var, default).strip() or default
    path = Path(raw)
    return path if path.is_absolute() else (BASE_DIR / path).resolve()


# Models
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")
CHAT_MODEL = os.getenv("CHAT_MODEL", "gpt-4o-mini")
VISION_MODEL = os.getenv("VISION_MODEL", "gpt-4o-mini")

# Vector Storage & Assets
CHROMA_PERSIST_DIR = resolve_project_path("CHROMA_PERSIST_DIR", "./chroma_db")
CHROMA_COLLECTION = os.getenv("CHROMA_COLLECTION", "student_materials")
ASSETS_DIR = resolve_project_path("ASSETS_DIR", "./extracted_assets")
UPLOAD_TMP_DIR = resolve_project_path("UPLOAD_TMP_DIR", "./temp_uploads")

# Auth Storage & Security
USERS_DB_PATH = resolve_project_path("USERS_DB_PATH", "./users.db")
AUTH_SECRET_FILE = resolve_project_path("AUTH_SECRET_FILE", "./.auth_secret")
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "").strip().lower() in {"1", "true", "yes"}

# RAG & Lifecycle Defaults
DEFAULT_RETENTION_DAYS = int(os.getenv("DEFAULT_RETENTION_DAYS", "5"))
DEFAULT_CHUNK_SIZE = int(os.getenv("DEFAULT_CHUNK_SIZE", "1000"))
DEFAULT_CHUNK_OVERLAP = int(os.getenv("DEFAULT_CHUNK_OVERLAP", "150"))
DEFAULT_RETRIEVAL_K = int(os.getenv("DEFAULT_RETRIEVAL_K", "4"))

# CORS
CORS_ORIGINS: List[str] = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "").split(",")
    if origin.strip()
]
