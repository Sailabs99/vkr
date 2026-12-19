import hashlib
import re
import secrets
import sqlite3
import time
import unicodedata
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field

router = APIRouter(prefix="/api/auth", tags=["Аккаунт"])
COOKIE = "vkr_session"
SESSION_SECONDS = 7 * 24 * 60 * 60
ATTEMPT_SECONDS = 60
ATTEMPT_LIMIT = 10
USERNAME_PATTERN = re.compile(r"[a-zA-Zа-яА-ЯёЁ0-9._-]{3,32}")
TOKEN_PATTERN = re.compile(r"[a-zA-Z0-9_-]{43}")
HASHER = PasswordHasher()
DUMMY = HASHER.hash(secrets.token_urlsafe(32))
Password = Annotated[str, Field(strict=True, min_length=1, max_length=128)]


class Credentials(BaseModel):
    username: Annotated[str, Field(strict=True, max_length=254)]
    password: Password


class Registration(Credentials):
    email: EmailStr
    confirmation: Password


class ProfileEdit(BaseModel):
    username: str
    password: Password
    new_password: Password | None = None
    confirmation: Password | None = None


def check_name(name: str):
    if not 2 <= len(name) <= 48 or not name.isprintable() or not any(c.isalpha() for c in name):
        raise HTTPException(422, "Имя должно содержать буквы и от 2 до 48 символов.")


def new_hash(password: str):
    if len(password) < 15:
        raise HTTPException(422, "Пароль должен содержать не меньше 15 символов.")
    salt = secrets.token_bytes(16)
    return salt, HASHER.hash(password, salt=salt).encode()


def verify_password(row, password):
    digest = row["password_hash"] if row else DUMMY.encode()
    if digest.startswith(b"$argon2id$"):
        try:
            return HASHER.verify(digest, password) and row is not None
        except VerifyMismatchError:
            return False
    return secrets.compare_digest(password_digest(password, row["salt"]), digest)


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
                CREATE TABLE IF NOT EXISTS favorites (
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    district_id TEXT NOT NULL, PRIMARY KEY(user_id, district_id)
                );
                CREATE TABLE IF NOT EXISTS scenarios (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    name TEXT NOT NULL, settings TEXT NOT NULL, districts TEXT NOT NULL,
                    version TEXT NOT NULL, created INTEGER NOT NULL, updated INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS dialogs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    title TEXT NOT NULL, updated INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS turns (
                    id INTEGER PRIMARY KEY, dialog_id INTEGER NOT NULL REFERENCES dialogs(id) ON DELETE CASCADE,
                    question TEXT NOT NULL, answer TEXT NOT NULL
                );
            """)
            db.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(users)")}
            if "email" not in columns:
                db.execute("ALTER TABLE users ADD COLUMN email TEXT")
            if "created" not in columns:
                db.execute("ALTER TABLE users ADD COLUMN created INTEGER")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_email ON users(email)")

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

    def register(self, username, password, previous_token, email=None):
        name, key = username_parts(username)
        if email:
            check_name(name)
            email = key = username_parts(email)[1]
        elif not USERNAME_PATTERN.fullmatch(name):
            raise HTTPException(422, "Логин должен содержать от 3 до 32 букв, цифр или знаков . _ -")
        salt, digest = new_hash(password)
        with self.connect() as db:
            row = db.execute("""
                INSERT INTO users (username, username_key, salt, password_hash, email, created)
                VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING
            """, (name, key, salt, digest, email, int(time.time())))
            if not row.rowcount:
                raise HTTPException(409, "Этот email или логин уже занят.")
            return self.profile(db, row.lastrowid), self.create_session(db, row.lastrowid, previous_token)

    @staticmethod
    def profile(db, user_id):
        return dict(db.execute("SELECT id, username, email, created, username_key AS login FROM users WHERE id=?",
                               (user_id,)).fetchone())

    def login(self, username, password, previous_token):
        _, key = username_parts(username)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT id, username, salt, password_hash FROM users WHERE username_key = ?", (key,)
            ).fetchone()
            if not verify_password(row, password):
                raise HTTPException(401, "Неверный логин или пароль.")
            if not row["password_hash"].startswith(b"$argon2id$"):
                db.execute("UPDATE users SET salt=?, password_hash=? WHERE id=?", (*new_hash(password), row["id"]))
            return self.profile(db, row["id"]), self.create_session(db, row["id"], previous_token)

    def edit(self, token, edit: ProfileEdit):
        name = username_parts(edit.username)[0]
        check_name(name)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT users.* FROM users JOIN sessions ON sessions.user_id=users.id
                WHERE token_hash=? AND expires_at>?""", (session_digest(token), int(time.time()))).fetchone()
            if not row:
                raise HTTPException(401, "Войдите в аккаунт.")
            if not verify_password(row, edit.password):
                raise HTTPException(403, "Неверный текущий пароль.")
            if edit.new_password is not None:
                if edit.new_password != edit.confirmation:
                    raise HTTPException(422, "Пароли не совпадают.")
                db.execute("UPDATE users SET salt=?, password_hash=? WHERE id=?",
                           (*new_hash(edit.new_password), row["id"]))
                db.execute("DELETE FROM sessions WHERE user_id=?", (row["id"],))
                token = self.create_session(db, row["id"], None)
            db.execute("UPDATE users SET username=? WHERE id=?", (name, row["id"]))
            return self.profile(db, row["id"]), token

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
                SELECT users.id, username, email, created, username_key AS login
                FROM sessions JOIN users ON sessions.user_id = users.id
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
    if request.method != "GET" and request.headers.get("x-vkr-request") != "1":
        raise HTTPException(403, "Обновите страницу и повторите запрос.")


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
def register(credentials: Registration, request: Request, response: Response):
    store = auth_attempt(request)
    if credentials.password != credentials.confirmation:
        raise HTTPException(422, "Пароли не совпадают.")
    user, token = store.register(credentials.username, credentials.password, request.cookies.get(COOKIE),
                                 credentials.email)
    return sign_in(response, request, user, token)


@router.patch("/profile")
def edit_profile(edit: ProfileEdit, request: Request, response: Response):
    store = auth_attempt(request)
    user, token = store.edit(request.cookies.get(COOKIE), edit)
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
