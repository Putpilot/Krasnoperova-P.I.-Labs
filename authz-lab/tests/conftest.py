"""
Общие фикстуры. Тесты работают с API «снаружи» по HTTP, поэтому один и тот же набор
проверяет и Python-, и Go-версию сервера. Адрес задаётся переменной BASE_URL.
"""
import os

import pytest
import requests

BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:8000")
PASSWORD = "password123"

# Персоны из исходных данных. Acme: tenant 1, Globex: tenant 2.
PERSONAS = {
    "alice": "alice@acme.test",     # id 1, owner,   Acme
    "bob": "bob@acme.test",         # id 2, manager, Acme
    "carol": "carol@acme.test",     # id 3, member,  Acme (участник проекта 1)
    "dave": "dave@acme.test",       # id 4, guest,   Acme (участник проекта 1)
    "erin": "erin@globex.test",     # id 5, owner,   Globex
    "frank": "frank@globex.test",   # id 6, manager, Globex
    "grace": "grace@globex.test",   # id 7, member,  Globex (участница проекта 3)
    "heidi": "heidi@globex.test",   # id 8, guest,   Globex (участница проекта 3)
}


class Client:
    """HTTP-клиент с токеном конкретного пользователя (или анонимный)."""

    def __init__(self, email=None):
        self.token = None
        if email:
            r = requests.post(
                f"{BASE_URL}/login",
                json={"email": email, "password": PASSWORD},
                timeout=5,
            )
            r.raise_for_status()
            self.token = r.json()["token"]

    def request(self, method, path, **kwargs):
        headers = kwargs.pop("headers", {})
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return requests.request(method, BASE_URL + path, headers=headers, timeout=5, **kwargs)

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post(self, path, json=None, **kw):
        return self.request("POST", path, json=json, **kw)

    def patch(self, path, json=None, **kw):
        return self.request("PATCH", path, json=json, **kw)

    def put(self, path, json=None, **kw):
        return self.request("PUT", path, json=json, **kw)

    def delete(self, path, **kw):
        return self.request("DELETE", path, **kw)


@pytest.fixture(autouse=True)
def reset_data():
    """Перед каждым тестом возвращаем данные к исходным."""
    requests.post(f"{BASE_URL}/_reset", timeout=5).raise_for_status()


@pytest.fixture(name="anon")
def _anon():
    return Client()


def _make_persona_fixture(email):
    def _fixture():
        return Client(email)

    return _fixture


for _name, _email in PERSONAS.items():
    globals()[f"fixture_{_name}"] = pytest.fixture(name=_name)(_make_persona_fixture(_email))
