# CampusRAG

CampusRAG is a FastAPI application with a browser-based study workspace for a multimodal course tutor. It supports student accounts, indexes educational documents (PDF, DOCX, PPTX, TXT), extracts and summarizes diagrams using vision LLMs, chunks narrative text selectively, persists vectors in Chroma with TTL lifecycle management, and provides student- and course-scoped AI tutoring.

---

## Project Structure

```text
student_rag/
├── main.py              # FastAPI backend, API endpoints, and static frontend serving
├── config.py            # Environment configuration and project-relative path resolution
├── auth.py              # SQLite user accounts and HMAC-signed session cookies
├── ingestion.py         # Multimodal extraction (Unstructured hi_res + Tesseract + Vision LLM)
├── chunking.py          # Splits narrative text while preserving tables and image summaries
├── storage.py           # TTL document lifecycle, pruning, asset cleanup, and Chroma indexing
├── retrieval.py         # Student- and course-scoped similarity search & AI tutor generation
├── vectordb.py          # Persistent Chroma vector store & OpenAI embeddings setup
├── frontend/            # Browser-based auth & study workspace
├── eval_deepeval.py     # DeepEval evaluation runner (uses eval_cases.json)
├── eval_cases.json      # Benchmark queries and expected answers
├── deepeval_report.json # Saved DeepEval evaluation results
├── test_auth.py         # Unit tests for authentication & session tokens
├── Dockerfile           # Container image definition
├── requirements.txt     # Runtime Python dependencies
├── requirements-dev.txt # Runtime + DeepEval evaluation dependencies
└── .env                 # API credentials and runtime settings (gitignored)
```

---

## Running Locally

### 1. Install Dependencies
```bash
pip install -r requirements.txt
```
For running evaluations (`eval_deepeval.py`), install dev dependencies as well:
```bash
pip install -r requirements-dev.txt
```

### 2. Configure `.env`
Set `OPENAI_API_KEY` (and optional overrides) in `.env`:
```ini
OPENAI_API_KEY=sk-...
EMBEDDING_MODEL=text-embedding-3-small
CHAT_MODEL=gpt-4o-mini
VISION_MODEL=gpt-4o-mini
CHROMA_PERSIST_DIR=./chroma_db
CHROMA_COLLECTION=student_materials
ASSETS_DIR=./extracted_assets
UPLOAD_TMP_DIR=./temp_uploads
DEFAULT_RETENTION_DAYS=5
DEFAULT_CHUNK_SIZE=1000
DEFAULT_CHUNK_OVERLAP=150
DEFAULT_RETRIEVAL_K=4
```
For HTTPS production deployments, set `AUTH_SECRET`, `COOKIE_SECURE=true`, and mount persistent storage for `USERS_DB_PATH`, `CHROMA_PERSIST_DIR`, and `ASSETS_DIR`.

### 3. Start FastAPI Server
```bash
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```
Open **http://localhost:8000** for the study workspace, or **http://localhost:8000/docs** for Swagger UI.

### 4. Run with Docker
```bash
docker build -t campus-rag .
docker run -p 10000:10000 --env-file .env campus-rag
```

---

## Endpoints Overview

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/auth/register` | Register a student account and set session cookie. |
| `POST` | `/auth/login` | Authenticate student and set session cookie. |
| `POST` | `/auth/logout` | Clear session cookie. |
| `GET` | `/auth/me` | Return current authenticated student. |
| `POST` | `/ingest` | Upload file (`file`, `course_id`, `retention_days`) to extract, chunk, and index. |
| `POST` | `/query` | Scoped query (`course_id`, `query`, `k`). Returns tutor answer, citations, and diagram URLs. |
| `GET` | `/courses` | List distinct course IDs indexed for the authenticated student. |
| `GET` | `/documents/{course_id}` | Return vector count and indexed source files for a course. |
| `DELETE` | `/documents/{course_id}` | Delete all vectors and extracted assets for a course. |
| `POST` | `/documents/prune` | Manually trigger TTL cleanup of expired vectors and assets. |
| `GET` | `/assets/{user_folder}/{filename}` | Serve authenticated user's extracted diagram image. |
| `GET` | `/debug/vectordb` | Inspect authenticated student's indexed vectors (optional `course_id`). |
| `GET` | `/health` | Healthcheck and vector store count. |

---

## Tests & Evaluation

```bash
python -m unittest test_auth.py -v
python eval_deepeval.py
```

### Evaluation Results (DeepEval)

Results from [deepeval_report.json](deepeval_report.json) on the sample case in [eval_cases.json](eval_cases.json) (Course: `ML`, Query: `"what is bagging"`, `k=6`, Judge model: `gpt-4o-mini`):

| Metric | Score | Status | Notes |
|---|---|---|---|
| Answer Relevancy | `1.00` | PASS | Directly addressed the question without irrelevant statements. |
| Faithfulness | `0.93` | PASS | Supported by retrieved context with one minor wording difference on bootstrap sample size. |
| Contextual Precision | `1.00` | PASS | All retrieved chunks contributed relevant information. |
| Contextual Recall | `1.00` | PASS | Expected answer fully covered by the retrieved context. |
