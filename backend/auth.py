import hashlib
import re
import secrets
import sqlite3
import time
import unicodedata
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/auth", tags=["Аккаунт"])
COOKIE = "vkr_session"
SESSION_SECONDS = 7 * 24 * 60 * 60
ATTEMPT_SECONDS = 60
ATTEMPT_LIMIT = 10
USERNAME_PATTERN = re.compile(r"[a-zA-Zа-яА-ЯёЁ0-9._-]{3,32}")
TOKEN_PATTERN = re.compile(r"[a-zA-Z0-9_-]{43}")


class Credentials(BaseModel):
    username: Annotated[str, Field(strict=True, max_length=64)]
    password: Annotated[str, Field(strict=True, min_length=1, max_length=128)]


def username_parts(username):
    name = unicodedata.normalize("NFKC", username.strip())
    return name, name.casefold()


def password_digest(password, salt):
    return hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=2**15, r=8, p=3,
        maxmem=64 * 1024**2, dklen=32,
    )


def session_digest(token):
    if token and TOKEN_PATTERN.fullmatch(token):
        return hashlib.sha256(token.encode("ascii")).digest()
    return None


class AccountStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL,
                    username_key TEXT NOT NULL UNIQUE,
                    salt BLOB NOT NULL,
                    password_hash BLOB NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash BLOB PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    expires_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS sessions_expiration ON sessions(expires_at);
                CREATE TABLE IF NOT EXISTS auth_attempts (
                    client TEXT PRIMARY KEY,
                    window_start INTEGER NOT NULL,
                    attempts INTEGER NOT NULL
                );
            """)

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            yield db

    def allow_attempt(self, client):
        now = int(time.time())
        with self.connect() as db:
            db.execute("DELETE FROM auth_attempts WHERE window_start <= ?", (now - ATTEMPT_SECONDS,))
            db.execute("""
                INSERT INTO auth_attempts (client, window_start, attempts) VALUES (?, ?, 1)
                ON CONFLICT(client) DO UPDATE SET attempts = attempts + 1
                WHERE attempts < ?
            """, (client, now, ATTEMPT_LIMIT))
            return db.execute("SELECT changes()").fetchone()[0] == 1

    def register(self, username, password, previous_token):
        name, key = username_parts(username)
        if not USERNAME_PATTERN.fullmatch(name):
            raise HTTPException(422, "Логин должен содержать от 3 до 32 букв, цифр или знаков . _ -")
        if len(password) < 15:
            raise HTTPException(422, "Пароль должен содержать не меньше 15 символов.")
        salt = secrets.token_bytes(16)
        digest = password_digest(password, salt)
        with self.connect() as db:
            row = db.execute("""
                INSERT INTO users (username, username_key, salt, password_hash) VALUES (?, ?, ?, ?)
                ON CONFLICT(username_key) DO NOTHING
            """, (name, key, salt, digest))
            if not row.rowcount:
                raise HTTPException(409, "Этот логин уже занят.")
            return {"username": name}, self.create_session(db, row.lastrowid, previous_token)

    def login(self, username, password, previous_token):
        _, key = username_parts(username)
        with self.connect() as db:
            row = db.execute(
                "SELECT id, username, salt, password_hash FROM users WHERE username_key = ?", (key,)
            ).fetchone()
            salt = row["salt"] if row else bytes(16)
            expected = row["password_hash"] if row else bytes(32)
            if not secrets.compare_digest(password_digest(password, salt), expected) or row is None:
                raise HTTPException(401, "Неверный логин или пароль.")
            return {"username": row["username"]}, self.create_session(db, row["id"], previous_token)

    def create_session(self, db, user_id, previous_token):
        token = secrets.token_urlsafe(32)
        now = int(time.time())
        db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        db.execute("DELETE FROM sessions WHERE token_hash = ?", (session_digest(previous_token),))
        db.execute("INSERT INTO sessions VALUES (?, ?, ?)", (session_digest(token), user_id, now + SESSION_SECONDS))
        return token

    def current_user(self, token):
        digest = session_digest(token)
        if digest is None:
            return None
        with self.connect() as db:
            row = db.execute("""
                SELECT users.username FROM sessions JOIN users ON sessions.user_id = users.id
                WHERE sessions.token_hash = ? AND sessions.expires_at > ?
            """, (digest, int(time.time()))).fetchone()
        return dict(row) if row else None

    def logout(self, token):
        digest = session_digest(token)
        if digest is not None:
            with self.connect() as db:
                db.execute("DELETE FROM sessions WHERE token_hash = ?", (digest,))


def check_origin(request):
    origin = request.headers.get("origin")
    if request.headers.get("sec-fetch-site") == "cross-site" or (
        origin is not None and origin != f"{request.url.scheme}://{request.url.netloc}"
    ):
        raise HTTPException(403, "Этот запрос должен быть отправлен со страницы сайта.")


def auth_attempt(request):
    check_origin(request)
    store = request.app.state.accounts
    client = request.client.host if request.client else "local"
    if not store.allow_attempt(client):
        raise HTTPException(429, "Слишком много попыток. Попробуйте чуть позже.",
                            headers={"Retry-After": str(ATTEMPT_SECONDS)})
    return store


def sign_in(response, request, user, token):
    response.headers["Cache-Control"] = "no-store"
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True,
                        secure=request.url.scheme == "https", samesite="lax", path="/api/auth")
    return {"user": user}


@router.get("/me")
def me(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return {"user": request.app.state.accounts.current_user(request.cookies.get(COOKIE))}


@router.post("/register", status_code=201)
def register(credentials: Credentials, request: Request, response: Response):
    store = auth_attempt(request)
    user, token = store.register(credentials.username, credentials.password, request.cookies.get(COOKIE))
    return sign_in(response, request, user, token)


@router.post("/login")
def login(credentials: Credentials, request: Request, response: Response):
    store = auth_attempt(request)
    user, token = store.login(credentials.username, credentials.password, request.cookies.get(COOKIE))
    return sign_in(response, request, user, token)


@router.post("/logout")
def logout(request: Request, response: Response):
    check_origin(request)
    request.app.state.accounts.logout(request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/api/auth", httponly=True,
                           secure=request.url.scheme == "https", samesite="lax")
    response.headers["Cache-Control"] = "no-store"
    return {"user": None}
