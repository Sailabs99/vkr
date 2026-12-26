import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from .auth import AccountStore, COOKIE, password_digest
from .data import GROUPS, REQUIREMENTS
from .main import app


class PersonalTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / "accounts.sqlite3"
        self.enterContext(patch.dict(os.environ, VKR_ACCOUNTS_DB=str(self.path),
                                    VKR_DATA_DB=str(self.path.with_name("analytics.sqlite3"))))
        self.client = self.enterContext(TestClient(app, headers={"X-VKR-Request": "1"}))
        self.registration = dict(username="Анна", email="anna@example.org",
                                 password="длинный тестовый пароль", confirmation="длинный тестовый пароль")
        self.settings = {"weights": dict.fromkeys(GROUPS, 50), "max_price": 400000, "required": []}
        self.base = "/api/auth/"
        self.scenario = dict(name="Мой выбор", settings=self.settings, districts=["msk-001", "msk-002"])

    def register(self, **overrides):
        result = self.client.post(self.base + "register", json={**self.registration, **overrides})
        self.assertEqual(result.status_code, 201, result.text)
        return result.json()["user"]

    def test_registration_profile_csrf_and_sessions(self):
        c, b = self.client, self.base
        self.assertEqual(c.post(b+"register", json={**self.registration, "confirmation": "x"}).status_code, 422)
        self.assertEqual(c.post(b+"register", json={**self.registration, "email": "oops"}).status_code, 422)
        user = self.register()
        self.assertTrue(user["created"])
        self.assertEqual(c.post(b+"register", json={**self.registration, "email": "ANNA@example.org"}).status_code, 409)
        self.assertEqual(c.post(b+"logout", headers={"Origin": "https://example.org"}).status_code, 403)
        self.assertEqual(c.post(b+"logout", headers={"X-VKR-Request": ""}).status_code, 403)
        old = c.cookies[COOKIE]
        edit = dict(username="Анна Петрова", password="wrong", new_password="новый тестовый пароль",
                    confirmation="новый тестовый пароль")
        self.assertEqual(c.patch(b+"profile", json=edit).status_code, 403)
        edit["password"] = self.registration["password"]
        self.assertEqual(c.patch(b+"profile", json=edit).json()["user"]["username"], edit["username"])
        self.assertIsNone(app.state.accounts.current_user(old))
        c.post(b+"logout")
        self.assertEqual(c.get(b+"library").status_code, 401)
        login = {"username": user["email"], "password": edit["password"]}
        self.assertEqual(c.post(b+"login", json=login).status_code, 401)
        login["password"] = edit["new_password"]
        self.assertEqual(c.post(b+"login", json=login).status_code, 200)

    def test_requirements_api(self):
        c = self.client
        data = c.get("/api/data").json()
        self.assertEqual(data["requirements"], list(REQUIREMENTS))
        for label in REQUIREMENTS:
            response = c.post("/api/ranking", json=dict(self.settings, max_price=None, required=[label]))
            self.assertEqual(response.status_code, 200)
            rows = response.json()
            self.assertEqual(sum(r["status"] == "eligible" for r in rows), data["report"]["confirmed"][label])
            for row in rows:
                if row["status"] != "eligible":
                    self.assertEqual(row["status"], "missing")
                    self.assertIn(label, row["reasons"][0])
        self.assertEqual(c.post("/api/ranking", json=dict(self.settings, required=["Неизвестно"])).status_code, 422)

    def test_storage_and_isolation(self):
        self.settings["required"] = list(REQUIREMENTS[:2])
        c, b = self.client, self.base
        first = self.register()
        for _ in range(2):
            self.assertEqual(c.put(b+"favorites/msk-001").status_code, 200)
        self.assertEqual(c.put(b+"favorites/invalid").status_code, 422)
        self.assertEqual(c.post(b+"scenarios", json={**self.scenario, "districts": ["msk-001"]}).status_code, 422)
        sid = c.post(b+"scenarios", json=self.scenario).json()["id"]
        path = b + f"scenarios/{sid}"
        c.put(path, json={**self.scenario, "name": "Переименовано"})
        turn = {"message": "Для семьи", "settings": self.settings}
        did = c.post(b+"chat", json=turn).json()["dialog_id"]
        dialogue = b + f"dialogs/{did}"
        app.state.accounts = AccountStore(self.path)
        saved = c.get(b+"library").json()
        self.assertEqual(saved["favorites"], ["msk-001"])
        self.assertEqual(saved["scenarios"][0]["settings"], self.settings)
        self.assertEqual(saved["scenarios"][0]["name"], "Переименовано")
        self.assertEqual(len(c.get(dialogue).json()), 1)
        self.register(email="other@example.org")
        self.assertEqual(c.get(b+"library").json(), {"favorites": [], "scenarios": [], "dialogs": []})
        self.assertEqual(c.put(path, json=self.scenario).status_code, 404)
        self.assertEqual(c.delete(path).status_code, 404)
        self.assertEqual(c.get(dialogue).status_code, 404)
        self.assertEqual(c.post(b+"chat", json={**turn, "dialog_id": did}).status_code, 404)
        self.assertEqual(c.delete(dialogue).status_code, 404)
        c.delete(b+"favorites/msk-001")
        c.post(b+"login", json={"username": first["login"], "password": self.registration["password"]})
        self.assertEqual(c.get(b+"library").json(), saved)
        for target in [dialogue, path, b+"favorites/msk-001"]:
            self.assertEqual(c.delete(target).status_code, 200)
        self.assertFalse(any(c.get(b+"library").json().values()))

    def test_scenario_round_trip(self):
        c, b = self.client, self.base
        self.register()
        item = {**self.scenario, "districts": []}
        sid = c.post(b+"scenarios", json=item).json()["id"]
        path = b + f"scenarios/{sid}"
        item["settings"] = {**self.settings, "max_price": 1}
        self.assertEqual(c.put(path, json=item).status_code, 200)
        saved = c.get(b+"library").json()["scenarios"][0]
        self.assertEqual(saved["districts"], [])
        self.assertEqual(saved["settings"], item["settings"])
        rows = c.post("/api/ranking", json=saved["settings"]).json()
        self.assertFalse(any(row["rank"] for row in rows))
        invalid = {**item, "settings": {**self.settings, "weights": dict.fromkeys(GROUPS, 0)}}
        self.assertEqual(c.put(path, json=invalid).status_code, 422)
        self.assertEqual(c.get(b+"library").json()["scenarios"][0], saved)

    def test_demo_does_not_change_ranking(self):
        c, b = self.client, self.base
        before = c.post("/api/ranking", json=self.settings).json()
        def ask(message):
            result = c.post(b+"chat", json={"message": message, "settings": self.settings}).json()
            self.assertIsNone(result["dialog_id"])
            return result["answer"]
        self.assertEqual(ask("Лимит 350 000 ₽ за м²")["changes"], {"max_price": 350000})
        self.assertEqual(ask("убери лимит")["changes"], {"max_price": None})
        self.assertEqual(ask("непонятный запрос")["status"], "clarify")
        self.assertEqual(ask("увеличь важность транспорта")["changes"], {"weights": {"Транспорт": 70}})
        self.assertEqual(ask("Транспорт до 80, лимит 450 тысяч")["changes"],
                         {"max_price": 450000, "weights": {"Транспорт": 80}})
        for prompt in ("Для семьи", "Работаю из дома", "Молодой специалист"):
            self.assertEqual(set(ask(prompt)["changes"]["weights"]), set(GROUPS))
        self.assertEqual(before, c.post("/api/ranking", json=self.settings).json())

    def test_upgrade_legacy_account(self):
        old = self.path.with_name("old.sqlite3")
        with sqlite3.connect(old) as db:
            db.execute("CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT, username_key TEXT UNIQUE, salt BLOB, password_hash BLOB)")
            salt = os.urandom(16)
            password = self.registration["password"]
            db.execute("INSERT INTO users VALUES (1,'Legacy','legacy',?,?)", (salt, password_digest(password, salt)))
        db.close()
        store = AccountStore(old)
        user, token = store.login("Legacy", password, None)
        self.assertIsNone(user["created"])
        self.assertEqual(store.current_user(token), user)
        with store.connect() as db:
            self.assertTrue(db.execute("SELECT password_hash FROM users").fetchone()[0].startswith(b"$argon2id$"))
