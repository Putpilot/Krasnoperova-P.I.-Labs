"""
Учебное API: управление проектами для нескольких организаций (тенантов).
Исправленная версия с централизованной политикой авторизации, валидацией схем
и вторым слоем изоляции данных (TenantRepo).
"""
import functools
import os
import secrets

from flask import Flask, g, jsonify, request

app = Flask(__name__)

ROLES = ("owner", "manager", "member", "guest")
CREATABLE_ROLES = ("manager", "member", "guest")
STATUSES = ("todo", "in_progress", "done")

# --------------------------------------------------------------------------
# Хранилище в памяти (доступ из обработчиков только через TenantRepo)
# --------------------------------------------------------------------------
TENANTS = {}
USERS = {}
PROJECTS = {}
TASKS = {}
COMMENTS = {}
TOKENS = {}  # token -> user_id
_ids = {}


def next_id(kind):
    _ids[kind] = _ids.get(kind, 0) + 1
    return _ids[kind]


def seed():
    for d in (TENANTS, USERS, PROJECTS, TASKS, COMMENTS, TOKENS, _ids):
        d.clear()

    TENANTS.update({1: {"id": 1, "name": "Acme"}, 2: {"id": 2, "name": "Globex"}})

    def add_user(tenant_id, email, name, role, bio):
        uid = next_id("user")
        USERS[uid] = {
            "id": uid,
            "tenant_id": tenant_id,
            "email": email,
            "name": name,
            "role": role,
            "bio": bio,
            "is_active": True,
            "password": "password123",
            "api_key": "sk-" + email.split("@")[0] + "-" + str(uid * 7919),
        }

    # Acme: id 1..4
    add_user(1, "alice@acme.test", "Alice", "owner", "Основательница Acme")
    add_user(1, "bob@acme.test", "Bob", "manager", "Руководитель проектов")
    add_user(1, "carol@acme.test", "Carol", "member", "Дизайнер")
    add_user(1, "dave@acme.test", "Dave", "guest", "Внешний консультант")
    # Globex: id 5..8
    add_user(2, "erin@globex.test", "Erin", "owner", "Основательница Globex")
    add_user(2, "frank@globex.test", "Frank", "manager", "Менеджер")
    add_user(2, "grace@globex.test", "Grace", "member", "Разработчица")
    add_user(2, "heidi@globex.test", "Heidi", "guest", "Аудитор")

    def add_project(tenant_id, name, description, owner_id, member_ids):
        pid = next_id("project")
        PROJECTS[pid] = {
            "id": pid,
            "tenant_id": tenant_id,
            "name": name,
            "description": description,
            "owner_id": owner_id,
            "member_ids": list(member_ids),
        }

    add_project(1, "Website redesign", "Новый сайт компании", 2, [3, 4])
    add_project(1, "Internal audit", "Закрытый внутренний аудит", 1, [])
    add_project(2, "Mobile app", "Мобильное приложение Globex", 6, [7, 8])
    add_project(2, "Secret merger", "Конфиденциальная сделка", 5, [])

    def add_task(tenant_id, project_id, title, description, assignee_id, created_by):
        tid = next_id("task")
        TASKS[tid] = {
            "id": tid,
            "tenant_id": tenant_id,
            "project_id": project_id,
            "title": title,
            "description": description,
            "status": "todo",
            "assignee_id": assignee_id,
            "created_by": created_by,
        }

    add_task(1, 1, "Design homepage", "Макет главной страницы", 3, 2)
    add_task(1, 1, "Write copy", "Тексты для сайта", None, 2)
    add_task(1, 2, "Review expenses", "Проверить расходы за квартал", 2, 1)
    add_task(2, 3, "Build login screen", "Экран входа", 7, 6)
    add_task(2, 4, "Prepare term sheet", "Условия сделки", 6, 5)

    def add_comment(tenant_id, task_id, author_id, text):
        cid = next_id("comment")
        COMMENTS[cid] = {
            "id": cid,
            "tenant_id": tenant_id,
            "task_id": task_id,
            "author_id": author_id,
            "text": text,
        }

    add_comment(1, 1, 3, "Черновик готов")
    add_comment(1, 3, 2, "Нужны чеки")
    add_comment(2, 5, 5, "Строго конфиденциально")


seed()

# --------------------------------------------------------------------------
# Второй слой изоляции: репозиторий, привязанный к тенанту (Шаг 7)
# --------------------------------------------------------------------------


class TenantRepo:
    """Единственный путь к данным из обработчиков. Тенант задан при создании."""

    def __init__(self, tenant_id: int):
        self._tenant_id = tenant_id

    def tenant(self):
        return TENANTS.get(self._tenant_id)

    def user(self, user_id: int):
        u = USERS.get(user_id)
        return u if u and u["tenant_id"] == self._tenant_id else None

    def users(self):
        return [u for u in USERS.values() if u["tenant_id"] == self._tenant_id]

    def create_user(self, email: str, name: str, role: str, password: str):
        uid = next_id("user")
        user = {
            "id": uid,
            "tenant_id": self._tenant_id,
            "email": email,
            "name": name,
            "role": role,
            "bio": "",
            "is_active": True,
            "password": password,
            "api_key": "sk-" + secrets.token_hex(8),
        }
        USERS[uid] = user
        return user

    def project(self, project_id: int):
        p = PROJECTS.get(project_id)
        return p if p and p["tenant_id"] == self._tenant_id else None

    def projects(self):
        return [p for p in PROJECTS.values() if p["tenant_id"] == self._tenant_id]

    def create_project(self, name: str, description: str, owner_id: int):
        pid = next_id("project")
        project = {
            "id": pid,
            "tenant_id": self._tenant_id,
            "name": name,
            "description": description,
            "owner_id": owner_id,
            "member_ids": [],
        }
        PROJECTS[pid] = project
        return project

    def delete_project(self, project_id: int) -> bool:
        p = self.project(project_id)
        if p is None:
            return False
        for tid in [t["id"] for t in TASKS.values() if t["project_id"] == project_id and t["tenant_id"] == self._tenant_id]:
            for cid in [c["id"] for c in COMMENTS.values() if c["task_id"] == tid and c["tenant_id"] == self._tenant_id]:
                del COMMENTS[cid]
            del TASKS[tid]
        del PROJECTS[project_id]
        return True

    def task(self, task_id: int):
        t = TASKS.get(task_id)
        return t if t and t["tenant_id"] == self._tenant_id else None

    def tasks_by_project(self, project_id: int):
        return [t for t in TASKS.values() if t["tenant_id"] == self._tenant_id and t["project_id"] == project_id]

    def tasks_count(self) -> int:
        return sum(1 for t in TASKS.values() if t["tenant_id"] == self._tenant_id)

    def create_task(self, project_id: int, title: str, description: str, assignee_id, created_by: int):
        tid = next_id("task")
        task = {
            "id": tid,
            "tenant_id": self._tenant_id,
            "project_id": project_id,
            "title": title,
            "description": description,
            "status": "todo",
            "assignee_id": assignee_id,
            "created_by": created_by,
        }
        TASKS[tid] = task
        return task

    def comments_by_task(self, task_id: int):
        return [c for c in COMMENTS.values() if c["tenant_id"] == self._tenant_id and c["task_id"] == task_id]

    def create_comment(self, task_id: int, author_id: int, text: str):
        cid = next_id("comment")
        comment = {
            "id": cid,
            "tenant_id": self._tenant_id,
            "task_id": task_id,
            "author_id": author_id,
            "text": text,
        }
        COMMENTS[cid] = comment
        return comment


# --------------------------------------------------------------------------
# Вспомогательные функции и схемы (Шаг 6)
# --------------------------------------------------------------------------


def error(status, message):
    return jsonify({"error": message}), status


@app.errorhandler(404)
def _not_found(_e):
    return error(404, "not found")


@app.errorhandler(405)
def _method_not_allowed(_e):
    return error(405, "method not allowed")


def parse_json_allowlist(allowed_fields: set, ignored_fields: set = frozenset()):
    """Читает JSON-объект, проверяет allowlist. Возвращает (data, error_response)."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, error(400, "json object expected")
    all_known = allowed_fields | ignored_fields
    extra = set(data.keys()) - all_known
    if extra:
        return None, error(400, f"unknown fields: {sorted(extra)}")
    filtered = {k: v for k, v in data.items() if k in allowed_fields}
    return filtered, None


def user_out(u):
    return {
        "id": u["id"],
        "tenant_id": u["tenant_id"],
        "name": u["name"],
        "email": u["email"],
        "role": u["role"],
        "bio": u["bio"],
        "is_active": u["is_active"],
    }


# --------------------------------------------------------------------------
# Централизованный слой авторизации и видимости (Шаг 5)
# --------------------------------------------------------------------------

POLICY_ATTR = "_policy"


def policy(*roles, public=False):
    """
    Явно задаёт политику доступа маршрута и выполняет аутентификацию/проверку ролей.
    Пустой список ролей при public=False означает «любая аутентифицированная роль».
    """
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            if not public:
                header = request.headers.get("Authorization", "")
                if not header.startswith("Bearer "):
                    return error(401, "authentication required")
                user = USERS.get(TOKENS.get(header[7:]))
                if user is None or not user["is_active"]:
                    return error(401, "invalid token")
                g.user = user
                g.repo = TenantRepo(user["tenant_id"])
                if roles and user["role"] not in roles:
                    return error(403, "forbidden")
            return fn(*args, **kwargs)

        setattr(wrapper, POLICY_ATTR, {"roles": roles, "public": public})
        return wrapper

    return deco


def check_all_routes_have_policy(flask_app):
    """Запрет по умолчанию: приложение не запустится, если у маршрута нет @policy."""
    missing = []
    for rule in flask_app.url_map.iter_rules():
        if rule.endpoint == "static":
            continue
        fn = flask_app.view_functions[rule.endpoint]
        if not hasattr(fn, POLICY_ATTR):
            methods = sorted(rule.methods - {"HEAD", "OPTIONS"})
            missing.append(f"{methods} {rule.rule}")
    if missing:
        raise RuntimeError("Маршруты без политики доступа: " + ", ".join(missing))


def can_see_project(user, project):
    if project is None or project["tenant_id"] != user["tenant_id"]:
        return False
    if user["role"] in ("owner", "manager"):
        return True
    return user["id"] in project["member_ids"]


def get_visible_project(project_id: int):
    """Единая точка получения видимого проекта текущего пользователя."""
    project = g.repo.project(project_id)
    if not can_see_project(g.user, project):
        return None
    return project


def get_visible_task(task_id: int):
    """Единая точка получения видимой задачи (через видимость её проекта)."""
    task = g.repo.task(task_id)
    if task is None:
        return None
    if get_visible_project(task["project_id"]) is None:
        return None
    return task


# --------------------------------------------------------------------------
# Сервис отчётов (использует g.repo и единую проверку видимости)
# --------------------------------------------------------------------------


def build_project_report(repo: TenantRepo, user: dict, project_id: int):
    project = repo.project(project_id)
    if not can_see_project(user, project):
        return None
    tasks = repo.tasks_by_project(project_id)
    by_status = {s: 0 for s in STATUSES}
    assignees = set()
    for t in tasks:
        by_status[t["status"]] = by_status.get(t["status"], 0) + 1
        if t["assignee_id"] is not None:
            assignee = repo.user(t["assignee_id"])
            if assignee is not None:
                assignees.add(assignee["name"])
    return {
        "project": project["name"],
        "description": project["description"],
        "tenant_id": project["tenant_id"],
        "task_count": len(tasks),
        "by_status": by_status,
        "assignees": sorted(assignees),
    }


# --------------------------------------------------------------------------
# Служебное (вне рамок аудита)
# --------------------------------------------------------------------------


@app.get("/healthz")
@policy(public=True)
def healthz():
    return jsonify({"status": "ok"})


@app.post("/_reset")
@policy(public=True)
def reset():
    """Сбрасывает данные к исходным. Нужен только для автотестов."""
    if os.environ.get("LAB_RESET") == "0":
        return error(404, "not found")
    seed()
    return jsonify({"status": "reset"})


# --------------------------------------------------------------------------
# Аутентификация и пользователи
# --------------------------------------------------------------------------


@app.post("/login")
@policy(public=True)
def login():
    data, err = parse_json_allowlist({"email", "password"})
    if err:
        return err
    for user in USERS.values():
        if user["email"] == data.get("email") and user["password"] == data.get("password"):
            token = secrets.token_hex(16)
            TOKENS[token] = user["id"]
            return jsonify({"token": token, "user": user_out(user)})
    return error(401, "invalid credentials")


@app.get("/users/me")
@policy()
def get_me():
    return jsonify(user_out(g.user))


@app.patch("/users/me")
@policy()
def update_me():
    data, err = parse_json_allowlist({"name", "bio"})
    if err:
        return err
    for field, value in data.items():
        if not isinstance(value, str):
            return error(400, f"{field} must be string")
        g.user[field] = value
    return jsonify(user_out(g.user))


@app.get("/users")
@policy("owner", "manager")
def list_users():
    users = [user_out(u) for u in g.repo.users()]
    return jsonify(sorted(users, key=lambda u: u["id"]))


@app.get("/users/<int:user_id>")
@policy()
def get_user(user_id):
    if g.user["role"] in ("member", "guest") and user_id != g.user["id"]:
        return error(404, "not found")
    user = g.repo.user(user_id)
    if user is None:
        return error(404, "not found")
    return jsonify(user_out(user))


@app.post("/users")
@policy("owner")
def create_user():
    # tenant_id в теле игнорируется по спецификации п. 5.2
    data, err = parse_json_allowlist({"email", "password", "name", "role"}, ignored_fields={"tenant_id"})
    if err:
        return err
    if not data.get("email") or not data.get("password"):
        return error(400, "email and password required")
    role = data.get("role", "member")
    if role not in CREATABLE_ROLES:
        return error(400, "invalid role")
    if any(u["email"] == data["email"] for u in USERS.values()):
        return error(400, "email already exists")
    user = g.repo.create_user(
        email=data["email"],
        name=data.get("name", data["email"]),
        role=role,
        password=data["password"],
    )
    return jsonify(user_out(user)), 201


# --------------------------------------------------------------------------
# Проекты
# --------------------------------------------------------------------------


@app.get("/projects")
@policy()
def list_projects():
    projects = [p for p in g.repo.projects() if can_see_project(g.user, p)]
    return jsonify(sorted(projects, key=lambda p: p["id"]))


@app.post("/projects")
@policy("owner", "manager")
def create_project():
    data, err = parse_json_allowlist({"name", "description"})
    if err:
        return err
    if not data.get("name"):
        return error(400, "name required")
    project = g.repo.create_project(
        name=data["name"],
        description=data.get("description", ""),
        owner_id=g.user["id"],
    )
    return jsonify(project), 201


@app.get("/projects/<int:project_id>")
@policy()
def get_project(project_id):
    project = get_visible_project(project_id)
    if project is None:
        return error(404, "not found")
    return jsonify(project)


@app.patch("/projects/<int:project_id>")
@policy("owner", "manager")
def update_project(project_id):
    project = get_visible_project(project_id)
    if project is None:
        return error(404, "not found")
    data, err = parse_json_allowlist({"name", "description"})
    if err:
        return err
    for field in ("name", "description"):
        if field in data:
            project[field] = data[field]
    return jsonify(project)


@app.put("/projects/<int:project_id>")
@policy("owner", "manager")
def replace_project(project_id):
    project = get_visible_project(project_id)
    if project is None:
        return error(404, "not found")
    data, err = parse_json_allowlist({"name", "description"})
    if err:
        return err
    if not data.get("name"):
        return error(400, "name required")
    project["name"] = data["name"]
    project["description"] = data.get("description", "")
    return jsonify(project)


@app.delete("/projects/<int:project_id>")
@policy("owner")
def delete_project(project_id):
    project = get_visible_project(project_id)
    if project is None:
        return error(404, "not found")
    g.repo.delete_project(project_id)
    return "", 204


@app.post("/projects/<int:project_id>/members")
@policy("owner", "manager")
def add_project_member(project_id):
    project = get_visible_project(project_id)
    if project is None:
        return error(404, "not found")
    data, err = parse_json_allowlist({"user_id"})
    if err:
        return err
    target_user_id = data.get("user_id")
    if not isinstance(target_user_id, int) or g.repo.user(target_user_id) is None:
        return error(400, "valid user_id required")
    if target_user_id not in project["member_ids"]:
        project["member_ids"].append(target_user_id)
    return jsonify(project)


# --------------------------------------------------------------------------
# Задачи
# --------------------------------------------------------------------------


@app.get("/projects/<int:project_id>/tasks")
@policy()
def list_tasks(project_id):
    if get_visible_project(project_id) is None:
        return error(404, "not found")
    tasks = g.repo.tasks_by_project(project_id)
    return jsonify(sorted(tasks, key=lambda t: t["id"]))


@app.post("/projects/<int:project_id>/tasks")
@policy("owner", "manager", "member")
def create_task(project_id):
    if get_visible_project(project_id) is None:
        return error(404, "not found")
    data, err = parse_json_allowlist({"title", "description", "assignee_id"})
    if err:
        return err
    if not data.get("title"):
        return error(400, "title required")
    assignee_id = data.get("assignee_id")
    if assignee_id is not None:
        if not isinstance(assignee_id, int) or g.repo.user(assignee_id) is None:
            return error(400, "invalid assignee")
    task = g.repo.create_task(
        project_id=project_id,
        title=data["title"],
        description=data.get("description", ""),
        assignee_id=assignee_id,
        created_by=g.user["id"],
    )
    return jsonify(task), 201


@app.get("/tasks/<int:task_id>")
@policy()
def get_task(task_id):
    task = get_visible_task(task_id)
    if task is None:
        return error(404, "not found")
    return jsonify(task)


@app.patch("/tasks/<int:task_id>")
@policy("owner", "manager", "member")
def update_task(task_id):
    task = get_visible_task(task_id)
    if task is None:
        return error(404, "not found")
    if g.user["role"] == "member" and g.user["id"] not in (task["assignee_id"], task["created_by"]):
        return error(403, "forbidden")
    data, err = parse_json_allowlist({"title", "description", "status", "assignee_id"})
    if err:
        return err
    if "status" in data and data["status"] not in STATUSES:
        return error(400, "invalid status")
    if "assignee_id" in data and data["assignee_id"] is not None:
        if not isinstance(data["assignee_id"], int) or g.repo.user(data["assignee_id"]) is None:
            return error(400, "invalid assignee")
    for field in ("title", "description", "status", "assignee_id"):
        if field in data:
            task[field] = data[field]
    return jsonify(task)


# --------------------------------------------------------------------------
# Комментарии
# --------------------------------------------------------------------------


@app.get("/tasks/<int:task_id>/comments")
@policy()
def list_comments(task_id):
    if get_visible_task(task_id) is None:
        return error(404, "not found")
    comments = g.repo.comments_by_task(task_id)
    return jsonify(sorted(comments, key=lambda c: c["id"]))


@app.post("/tasks/<int:task_id>/comments")
@policy("owner", "manager", "member")
def create_comment(task_id):
    if get_visible_task(task_id) is None:
        return error(404, "not found")
    data, err = parse_json_allowlist({"text"})
    if err:
        return err
    if not data.get("text"):
        return error(400, "text required")
    comment = g.repo.create_comment(task_id=task_id, author_id=g.user["id"], text=data["text"])
    return jsonify(comment), 201


# --------------------------------------------------------------------------
# Отчёты и администрирование
# --------------------------------------------------------------------------


@app.get("/reports/project/<int:project_id>")
@policy()
def project_report(project_id):
    report = build_project_report(g.repo, g.user, project_id)
    if report is None:
        return error(404, "not found")
    return jsonify(report)


@app.get("/admin/stats")
@policy("owner")
def admin_stats():
    tenant = g.repo.tenant()
    return jsonify([
        {
            "tenant_id": tenant["id"],
            "name": tenant["name"],
            "users": len(g.repo.users()),
            "projects": len(g.repo.projects()),
            "tasks": g.repo.tasks_count(),
        }
    ])


# Проверка при загрузке модуля / запуске сервера (Шаг 5: запрет по умолчанию)
check_all_routes_have_policy(app)

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "8000")), debug=False)