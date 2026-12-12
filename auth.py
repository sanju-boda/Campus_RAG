import base64
import binascii
import contextlib
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Iterator, Optional

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field

from config import AUTH_SECRET_FILE, COOKIE_SECURE, USERS_DB_PATH as DEFAULT_USERS_DB_PATH

USERS_DB_PATH = DEFAULT_USERS_DB_PATH
SECRET_FILE_PATH = AUTH_SECRET_FILE
COOKIE_NAME = "student_rag_session"
SESSION_TTL = 7 * 24 * 3600


class AuthRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=40)
    password: str = Field(..., min_length=6, max_length=128)
    confirm_password: Optional[str] = Field(default=None, max_length=128)


def _secret() -> bytes:
    if env := os.getenv("AUTH_SECRET"):
        return env.encode()
    if SECRET_FILE_PATH.exists():
        return SECRET_FILE_PATH.read_text().strip().encode()
    val = secrets.token_urlsafe(32)
    SECRET_FILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    SECRET_FILE_PATH.write_text(val)
    return val.encode()


@contextlib.contextmanager
def _db() -> Iterator[sqlite3.Connection]:
    Path(USERS_DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(USERS_DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_auth_db() -> None:
    with _db() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, created_at INTEGER NOT NULL)"
        )


def _hash_pw(pw: str, salt: Optional[bytes] = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(pw.encode(), salt=salt, n=16384, r=8, p=1)
    return f"{base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def _verify_pw(pw: str, encoded_hash: str) -> bool:
    try:
        salt_part, digest_part = encoded_hash.split("$", 1)
        salt = base64.b64decode(salt_part, validate=True)
        expected = base64.b64decode(digest_part, validate=True)
        actual = hashlib.scrypt(pw.encode(), salt=salt, n=16384, r=8, p=1)
        return hmac.compare_digest(actual, expected)
    except (binascii.Error, ValueError, TypeError):
        return False


def register_user(username: str, password: str) -> dict:
    init_auth_db()
    name = username.strip()
    if not 3 <= len(name) <= 40 or len(password) < 6:
        raise ValueError("Username (3-40 chars) and password (min 6 chars) required.")
    try:
        with _db() as conn:
            cur = conn.execute(
                "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
                (name, _hash_pw(password), int(time.time())),
            )
            return {"id": int(cur.lastrowid), "username": name}
    except sqlite3.IntegrityError as exc:
        raise ValueError("Username already exists.") from exc


def authenticate_user(username: str, password: str) -> Optional[dict]:
    init_auth_db()
    with _db() as conn:
        row = conn.execute("SELECT id, username, password_hash FROM users WHERE username = ?", (username.strip(),)).fetchone()
    if not row:
        return None
    if not _verify_pw(password, row["password_hash"]):
        return None
    return {"id": int(row["id"]), "username": row["username"]}


def get_user_by_id(user_id: int) -> Optional[dict]:
    init_auth_db()
    with _db() as conn:
        row = conn.execute("SELECT id, username FROM users WHERE id = ?", (int(user_id),)).fetchone()
    return {"id": int(row["id"]), "username": row["username"]} if row else None


def create_session_token(user_id: int, username: str) -> str:
    body = base64.urlsafe_b64encode(json.dumps({"uid": int(user_id), "username": username, "exp": int(time.time()) + SESSION_TTL}).encode()).decode()
    sig = base64.urlsafe_b64encode(hmac.new(_secret(), body.encode(), hashlib.sha256).digest()).decode()
    return f"{body}.{sig}"


def verify_session_token(token: str) -> Optional[dict]:
    try:
        body, sig = token.split(".", 1)
        expected = base64.urlsafe_b64encode(hmac.new(_secret(), body.encode(), hashlib.sha256).digest()).decode()
        if not hmac.compare_digest(expected, sig):
            return None
        data = json.loads(base64.urlsafe_b64decode(body).decode())
        if int(data["exp"]) < int(time.time()):
            return None
        user = get_user_by_id(int(data["uid"]))
        if not user or user["username"] != str(data["username"]):
            return None
        return user
    except Exception:
        return None


def get_current_user(session_token: Optional[str] = Cookie(default=None, alias=COOKIE_NAME)) -> dict:
    user = verify_session_token(session_token) if session_token else None
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    return user


auth_router = APIRouter(prefix="/auth", tags=["Auth"])


def _set_cookie(response: Response, user: dict) -> dict:
    response.set_cookie(
        COOKIE_NAME,
        create_session_token(user["id"], user["username"]),
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
        max_age=SESSION_TTL,
        path="/",
    )
    return user


@auth_router.post("/register", status_code=status.HTTP_201_CREATED)
def register(payload: AuthRequest, response: Response):
    try:
        if payload.confirm_password is not None and payload.password != payload.confirm_password:
            raise ValueError("Passwords do not match.")
        return _set_cookie(response, register_user(payload.username, payload.password))
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err))


@auth_router.post("/login")
def login(payload: AuthRequest, response: Response):
    user = authenticate_user(payload.username, payload.password)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password.")
    return _set_cookie(response, user)


@auth_router.post("/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE_NAME, path="/", secure=COOKIE_SECURE, samesite="lax")
    return {"status": "success"}


@auth_router.get("/me")
def me(current_user: dict = Depends(get_current_user)):
    return current_user
