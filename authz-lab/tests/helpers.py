"""Небольшие помощники для тестов авторизации."""
import json

SECRET_FIELDS = ("password", "api_key")


def assert_denied(resp, msg=""):
    """Операция должна быть отклонена: 403 (нет прав) или 404 (объект не виден)."""
    assert resp.status_code in (403, 404), (
        f"ожидался отказ (403/404), получен {resp.status_code}: {resp.text[:200]} {msg}"
    )


def assert_no_secrets(payload, msg=""):
    """В ответе не должно быть секретных полей пользователя."""
    text = json.dumps(payload)
    for field in SECRET_FIELDS:
        assert f'"{field}"' not in text, f"в ответе есть поле {field!r} {msg}"
