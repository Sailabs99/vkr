import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from .auth import ATTEMPT_LIMIT, ATTEMPT_SECONDS, SESSION_SECONDS, AccountStore


class AccountStoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "accounts.sqlite3"
        self.store = AccountStore(self.path)
        self.password = "тестовая длинная фраза 2026"

    def test_registration_login_session_and_logout(self):
        user, token = self.store.register("Тестовый", self.password, None)
        self.assertEqual(user, {"username": "Тестовый"})
        self.assertEqual(AccountStore(self.path).current_user(token), user)
        self.assertIsNone(self.store.current_user("unknown"))

        with self.store.connect() as db:
            row = db.execute("SELECT salt, password_hash FROM users").fetchone()
            self.assertEqual(len(row["salt"]), 16)
            self.assertNotEqual(row["password_hash"], self.password.encode())
            session = db.execute("SELECT token_hash FROM sessions").fetchone()[0]
            self.assertNotEqual(session, token.encode())

        _, renewed_token = self.store.login("тестовый", self.password, token)
        self.assertNotEqual(renewed_token, token)
        self.assertIsNone(self.store.current_user(token))
        self.store.logout(renewed_token)
        self.assertIsNone(self.store.current_user(renewed_token))

    def test_invalid_credentials_and_duplicate_name(self):
        for username, password, status in (
            ("?", self.password, 422),
            ("example", "short", 422),
        ):
            with self.assertRaises(HTTPException) as error:
                self.store.register(username, password, None)
            self.assertEqual(error.exception.status_code, status)
        self.store.register("Example", self.password, None)
        with self.assertRaises(HTTPException) as duplicate:
            self.store.register("example", self.password, None)
        self.assertEqual(duplicate.exception.status_code, 409)
        for username in ("Example", "Missing"):
            with self.assertRaises(HTTPException) as wrong:
                self.store.login(username, "wrong", None)
            self.assertEqual(wrong.exception.status_code, 401)
            self.assertEqual(wrong.exception.detail, "Неверный логин или пароль.")

    def test_expired_session(self):
        with patch("backend.auth.time.time", return_value=1000):
            user, token = self.store.register("Example", self.password, None)
        with patch("backend.auth.time.time", return_value=1000 + SESSION_SECONDS - 1):
            self.assertEqual(self.store.current_user(token), user)
        with patch("backend.auth.time.time", return_value=1000 + SESSION_SECONDS):
            self.assertIsNone(self.store.current_user(token))

    def test_attempt_limit_ends_after_window(self):
        with patch("backend.auth.time.time", return_value=1000):
            self.assertTrue(all(self.store.allow_attempt("first") for _ in range(ATTEMPT_LIMIT)))
            self.assertFalse(self.store.allow_attempt("first"))
            self.assertTrue(self.store.allow_attempt("second"))
        with patch("backend.auth.time.time", return_value=1000 + ATTEMPT_SECONDS):
            self.assertTrue(self.store.allow_attempt("first"))
