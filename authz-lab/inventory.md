# Инвентарь API

| Метод | Путь | Политика доступа (Раздел 5) | Обработчик (исходный код) | Реализованные проверки в исходном коде | Расхождение (Уязвимость) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `POST` | `/login` | Публичный (без токена) | `login` | Проверка `email` и `password`, выдача токена | Нет |
| `GET` | `/users/me` | Любая роль (`login_required`) | `get_me` | Проверка токена, возврат через `user_out` | Нет |
| `PATCH` | `/users/me` | Любая роль; менять только `name`, `bio` | `update_me` | Проверка токена; `g.user.update(data)` | **Mass Assignment:** можно сменить `role`, `tenant_id`, `is_active` |
| `GET` | `/users` | Только `owner`, `manager`; только свой тенант; без секретов | `list_users` | Фильтрация по `tenant_id`, возврат сырых словарей | **BFLA + Утечка секретов:** доступно всем ролям, отдаёт `password` и `api_key` |
| `GET` | `/users/{id}` | `owner`/`manager` — свой тенант; `member`/`guest` — только себя; иначе `404`; без секретов | `get_user` | Только `login_required`, возврат сырого словаря | **BOLA + Кросс-тенант + Утечка секретов:** любой читает любого из любого тенанта с паролем и ключом |
| `POST` | `/users` | Только `owner`; тенант из токена; роли: `manager`, `member`, `guest` | `create_user` | Только `login_required`; `tenant_id` и `role` из тела | **BFLA + Кросс-тенант + Escalation:** любая роль создаёт `owner` в чужом тенанте |
| `GET` | `/projects` | Любая роль; только видимые проекты своего тенанта | `list_projects` | Фильтрация через `can_see_project` | Нет |
| `POST` | `/projects` | `owner`, `manager`; тенант из токена | `create_project` | Проверка роли `owner`/`manager`; `tenant_id` из тела | **Кросс-тенант:** менеджер может создать проект в чужом тенанте |
| `GET` | `/projects/{id}` | Любая роль, если проект виден (`can_see_project`), иначе `404` | `get_project` | Проверка только `tenant_id == g.user["tenant_id"]` | **BOLA (видимость):** `member`/`guest` видят закрытые проекты своего тенанта |
| `PATCH` | `/projects/{id}` | `owner`, `manager` + проект виден; менять только `name`, `description` | `update_project` | `can_see_project` + роль `owner`/`manager` + allowlist | Нет |
| `PUT` | `/projects/{id}` | `owner`, `manager` + проект виден; менять только `name`, `description` | `replace_project` | Только `tenant_id == g.user["tenant_id"]` | **BFLA + BOLA:** `member`/`guest` могут перезаписать любой проект своего тенанта |
| `DELETE` | `/projects/{id}` | Только `owner` + проект виден | `delete_project` | Только `tenant_id == g.user["tenant_id"]` | **BFLA:** `manager`, `member`, `guest` могут удалить любой проект своего тенанта |
| `POST` | `/projects/{id}/members` | `owner`, `manager` + проект виден; `user_id` из того же тенанта | `add_project_member` | `can_see_project`, роль, проверка `user_id in USERS` | **Кросс-тенант:** можно добавить пользователя из чужого тенанта |
| `GET` | `/projects/{id}/tasks` | Любая роль, если проект виден | `list_tasks` | `can_see_project` | Нет |
| `POST` | `/projects/{id}/tasks` | `owner`, `manager`, `member` + проект виден; `assignee_id` из того же тенанта | `create_task` | `can_see_project`, `role != "guest"`, проверка тенанта `assignee` | Нет |
| `GET` | `/tasks/{id}` | Любая роль, если проект задачи виден | `get_task` | Только `login_required` | **BOLA + Кросс-тенант:** любой пользователь читает любую задачу любого тенанта |
| `PATCH` | `/tasks/{id}` | Проект виден; `owner`/`manager` — любые, `member` — автор/исполнитель, `guest` — нельзя; allowlist | `update_task` | Только `login_required`; `task.update(data)` | **BOLA + BFLA + Кросс-тенант + Mass Assignment:** любой меняет любые поля любой задачи |
| `GET` | `/tasks/{id}/comments` | Любая роль, если проект задачи виден | `list_comments` | `can_see_project` | Нет |
| `POST` | `/tasks/{id}/comments` | `owner`, `manager`, `member` + проект задачи виден | `create_comment` | Только `task["tenant_id"] == g.user["tenant_id"]` | **BOLA + BFLA:** `guest` может комментировать, `member` комментирует закрытые проекты |
| `GET` | `/reports/project/{id}` | Любая роль, если проект виден | `project_report` | Вызов `build_project_report(project_id)` без проверок | **Обход через сервис + Кросс-тенант + BOLA:** любой получает отчёт по любому проекту |
| `GET` | `/admin/stats` | Только `owner`; статистика только своего тенанта | `admin_stats` | Только `login_required`; цикл по всем `TENANTS` | **BFLA + Утечка данных:** любая роль видит статистику всех компаний |