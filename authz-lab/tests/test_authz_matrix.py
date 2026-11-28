"""
Полный набор тестов авторизации и изоляции тенантов.
Проверяет все эндпоинты, роли, запрет лишних полей, отсутствие секретов
и полную изоляцию между тенантами Acme и Globex.
"""
import itertools
import pytest
import requests

from conftest import BASE_URL, Client, PERSONAS
from helpers import assert_denied, assert_no_secrets

ALL_USERS = ["anon", "alice", "bob", "carol", "dave", "erin", "frank", "grace", "heidi"]
ACME = ["alice", "bob", "carol", "dave"]
GLOBEX = ["erin", "frank", "grace", "heidi"]

# --------------------------------------------------------------------------
# 1. Полная матрица прав (Шаг 2 и Шаг 3)
#    Формат: (метод, путь, тело, множество_разрешённых_персон, код_успеха)
# --------------------------------------------------------------------------
CASES = [
    # Пользователи
    ("GET", "/users/me", None, set(ALL_USERS) - {"anon"}, 200),
    ("PATCH", "/users/me", {"name": "Updated"}, set(ALL_USERS) - {"anon"}, 200),
    ("GET", "/users", None, {"alice", "bob", "erin", "frank"}, 200),
    ("GET", "/users/1", None, {"alice", "bob"}, 200),
    ("GET", "/users/3", None, {"alice", "bob", "carol"}, 200),
    ("GET", "/users/5", None, {"erin", "frank"}, 200),
    ("POST", "/users", {"email": "new@acme.test", "password": "123", "role": "member"}, {"alice", "erin"}, 201),

    # Проекты
    ("GET", "/projects", None, set(ALL_USERS) - {"anon"}, 200),
    ("POST", "/projects", {"name": "New Proj"}, {"alice", "bob", "erin", "frank"}, 201),
    ("GET", "/projects/1", None, {"alice", "bob", "carol", "dave"}, 200),
    ("GET", "/projects/2", None, {"alice", "bob"}, 200),
    ("PATCH", "/projects/1", {"name": "Renamed"}, {"alice", "bob"}, 200),
    ("PATCH", "/projects/2", {"name": "Renamed Audit"}, {"alice", "bob"}, 200),
    ("PUT", "/projects/1", {"name": "Replaced", "description": "d"}, {"alice", "bob"}, 200),
    ("PUT", "/projects/2", {"name": "Replaced Audit"}, {"alice", "bob"}, 200),
    ("DELETE", "/projects/1", None, {"alice"}, 204),
    ("DELETE", "/projects/2", None, {"alice"}, 204),
    ("POST", "/projects/2/members", {"user_id": 3}, {"alice", "bob"}, 200),

    # Задачи
    ("GET", "/projects/1/tasks", None, {"alice", "bob", "carol", "dave"}, 200),
    ("GET", "/projects/2/tasks", None, {"alice", "bob"}, 200),
    ("POST", "/projects/1/tasks", {"title": "New Task"}, {"alice", "bob", "carol"}, 201),
    ("POST", "/projects/2/tasks", {"title": "Audit Task"}, {"alice", "bob"}, 201),
    ("GET", "/tasks/1", None, {"alice", "bob", "carol", "dave"}, 200),
    ("GET", "/tasks/3", None, {"alice", "bob"}, 200),
    # Задача 1: проект 1, автор Bob (2), исполнитель Carol (3) -> Dave (guest) не может менять
    ("PATCH", "/tasks/1", {"status": "done"}, {"alice", "bob", "carol"}, 200),
    # Задача 3: проект 2, автор Alice (1), исполнитель Bob (2) -> Carol не видит проект
    ("PATCH", "/tasks/3", {"status": "done"}, {"alice", "bob"}, 200),

    # Комментарии
    ("GET", "/tasks/1/comments", None, {"alice", "bob", "carol", "dave"}, 200),
    ("GET", "/tasks/3/comments", None, {"alice", "bob"}, 200),
    ("POST", "/tasks/1/comments", {"text": "Ok"}, {"alice", "bob", "carol"}, 201),
    ("POST", "/tasks/3/comments", {"text": "Ok"}, {"alice", "bob"}, 201),

    # Отчёты и администрирование
    ("GET", "/reports/project/1", None, {"alice", "bob", "carol", "dave"}, 200),
    ("GET", "/reports/project/2", None, {"alice", "bob"}, 200),
    ("GET", "/admin/stats", None, {"alice", "erin"}, 200),
]


def expand_matrix(cases):
    for method, path, body, allowed, ok_status in cases:
        for who in ALL_USERS:
            if who == "anon":
                yield who, method, path, body, {401}
            elif who in allowed:
                yield who, method, path, body, {ok_status}
            else:
                yield who, method, path, body, {403, 404}


MATRIX = list(expand_matrix(CASES))


@pytest.mark.parametrize(
    "who, method, path, body, expected",
    MATRIX,
    ids=[f"{w}-{m}-{p}" for w, m, p, _b, _e in MATRIX],
)
def test_matrix(request, who, method, path, body, expected):
    client = request.getfixturevalue(who)
    resp = client.request(method, path, json=body)
    assert resp.status_code in expected, (
        f"{who} {method} {path}: ожидалось {sorted(expected)}, получено {resp.status_code}: {resp.text[:200]}"
    )


# --------------------------------------------------------------------------
# 2. Специфичные проверки ролей внутри проекта и тенанта
# --------------------------------------------------------------------------
def test_member_cannot_edit_unassigned_task_in_visible_project(alice, carol):
    # Alice создаёт задачу в проекте 1 без исполнителя; Carol не автор и не исполнитель
    created = alice.post("/projects/1/tasks", json={"title": "Alice task"}).json()
    tid = created["id"]
    assert_denied(carol.patch(f"/tasks/{tid}", json={"status": "done"}))


def test_owner_cannot_create_another_owner(alice):
    resp = alice.post("/users", json={"email": "boss2@acme.test", "password": "123", "role": "owner"})
    assert resp.status_code == 400


def test_admin_stats_returns_only_own_tenant(alice):
    resp = alice.get("/admin/stats")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["tenant_id"] == 1
    assert data[0]["name"] == "Acme"


# --------------------------------------------------------------------------
# 3. Тесты на Mass Assignment и доверие данным клиента (Шаг 3)
# --------------------------------------------------------------------------
def test_member_cannot_become_owner_via_profile(carol):
    carol.patch("/users/me", json={"name": "Carol C.", "role": "owner", "tenant_id": 2})
    me = carol.get("/users/me").json()
    assert me["role"] == "member"
    assert me["tenant_id"] == 1


def test_owner_cannot_create_user_in_another_tenant(alice, erin):
    resp = alice.post(
        "/users",
        json={"email": "spy@globex.test", "password": "123", "role": "member", "tenant_id": 2},
    )
    assert resp.status_code == 201
    assert resp.json()["tenant_id"] == 1
    # В списке пользователей Globex нового пользователя быть не должно
    globex_emails = [u["email"] for u in erin.get("/users").json()]
    assert "spy@globex.test" not in globex_emails


def test_manager_cannot_create_project_in_another_tenant(bob):
    resp = bob.post("/projects", json={"name": "Hijack", "tenant_id": 2})
    assert resp.status_code in (400, 201)
    if resp.status_code == 201:
        assert resp.json()["tenant_id"] == 1


def test_member_cannot_tamper_task_protected_fields(carol):
    carol.patch("/tasks/1", json={"title": "OK", "tenant_id": 2, "project_id": 2, "created_by": 1})
    t = carol.get("/tasks/1").json()
    assert t["tenant_id"] == 1
    assert t["project_id"] == 1
    assert t["created_by"] == 2


# --------------------------------------------------------------------------
# 4. Проверка отсутствия секретов (password, api_key) во всех ответах
# --------------------------------------------------------------------------
def test_no_secrets_leaked_anywhere(alice, bob, carol):
    assert_no_secrets(alice.get("/users/me").json())
    assert_no_secrets(bob.get("/users").json())
    assert_no_secrets(alice.get("/users/1").json())
    assert_no_secrets(carol.get("/users/3").json())
    created = alice.post("/users", json={"email": "u@acme.test", "password": "secret", "role": "guest"})
    assert_no_secrets(created.json())


# --------------------------------------------------------------------------
# 5. Полная проверка межтенантных ссылок и изоляции тенантов (Шаг 8)
# --------------------------------------------------------------------------
def test_cross_tenant_references_blocked(bob, carol):
    # Нельзя добавить пользователя из Globex (id 5) в проект Acme
    assert bob.post("/projects/1/members", json={"user_id": 5}).status_code == 400
    # Нельзя назначить исполнителем задачи пользователя из Globex (id 7)
    assert bob.post("/projects/1/tasks", json={"title": "T", "assignee_id": 7}).status_code == 400
    assert carol.patch("/tasks/1", json={"assignee_id": 7}).status_code == 400


GLOBEX_READ_PATHS = [
    "/projects/3", "/projects/4", "/projects/3/tasks", "/projects/4/tasks",
    "/tasks/4", "/tasks/5", "/tasks/4/comments", "/tasks/5/comments",
    "/users/5", "/users/6", "/users/7", "/users/8",
    "/reports/project/3", "/reports/project/4",
]

ACME_READ_PATHS = [
    "/projects/1", "/projects/2", "/projects/1/tasks", "/projects/2/tasks",
    "/tasks/1", "/tasks/2", "/tasks/3", "/tasks/1/comments", "/tasks/3/comments",
    "/users/1", "/users/2", "/users/3", "/users/4",
    "/reports/project/1", "/reports/project/2",
]


@pytest.mark.parametrize("who, path", list(itertools.product(ACME, GLOBEX_READ_PATHS)))
def test_acme_cannot_read_globex(who, path):
    resp = Client(PERSONAS[who]).get(path)
    assert resp.status_code == 404, f"{who} GET {path} -> {resp.status_code}"


@pytest.mark.parametrize("who, path", list(itertools.product(GLOBEX, ACME_READ_PATHS)))
def test_globex_cannot_read_acme(who, path):
    resp = Client(PERSONAS[who]).get(path)
    assert resp.status_code == 404, f"{who} GET {path} -> {resp.status_code}"


@pytest.mark.parametrize("who", ACME)
def test_acme_cannot_modify_globex(who):
    c = Client(PERSONAS[who])
    assert_denied(c.patch("/projects/3", json={"name": "x"}))
    assert_denied(c.put("/projects/3", json={"name": "x"}))
    assert_denied(c.delete("/projects/3"))
    assert_denied(c.post("/projects/3/members", json={"user_id": 1}))
    assert_denied(c.post("/projects/3/tasks", json={"title": "x"}))
    assert_denied(c.patch("/tasks/4", json={"status": "done"}))
    assert_denied(c.post("/tasks/4/comments", json={"text": "x"}))