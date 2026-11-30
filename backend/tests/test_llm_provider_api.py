import pytest
from app.config import get_settings
from app.models import User, UserRole
from app.security import hash_password
from fastapi.testclient import TestClient


def _login_super_admin(client: TestClient, db_session) -> None:
    admin = User(
        account="root01",
        password_hash=hash_password("Root@123"),
        name="超级管理员",
        role="super_admin",
        status="enabled",
    )
    db_session.add(admin)
    db_session.flush()
    db_session.add(UserRole(user_id=admin.id, role="super_admin"))
    db_session.commit()
    response = client.post(
        "/api/v1/auth/login", json={"account": "root01", "password": "Root@123"}
    )
    assert response.status_code == 200, response.text


def test_provider_creation_binds_to_assistant_status(
    client: TestClient,
    db_session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SETTINGS_ENCRYPTION_KEY", "test-settings-encryption-key")
    get_settings.cache_clear()
    _login_super_admin(client, db_session)

    created = client.post(
        "/api/v1/llm/providers",
        json={
            "name": "测试供应商",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "api_key": "sk-test-key",
            "timeout": 30,
            "temperature": 0.3,
            "enabled": True,
            "is_default": True,
            "supports_tools": True,
        },
    )
    assert created.status_code == 201, created.text
    provider = created.json()
    assert provider["has_api_key"] is True

    bound = client.put(
        "/api/v1/llm/bindings/assistant",
        json={"provider_id": provider["id"], "prompt_id": None, "enabled": True},
    )
    assert bound.status_code == 200, bound.text

    status = client.get("/api/v1/assistant/status")
    assert status.status_code == 200, status.text
    assert status.json()["configured"] is True


def test_provider_with_api_key_requires_encryption_key(
    client: TestClient,
    db_session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SETTINGS_ENCRYPTION_KEY", "")
    get_settings.cache_clear()
    _login_super_admin(client, db_session)

    response = client.post(
        "/api/v1/llm/providers",
        json={
            "name": "无密钥供应商",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "api_key": "sk-test-key",
        },
    )

    assert response.status_code == 400
    assert "SETTINGS_ENCRYPTION_KEY" in response.json()["detail"]

def test_assistant_chat_replies_after_provider_binding(
    client: TestClient,
    db_session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SETTINGS_ENCRYPTION_KEY", "test-settings-encryption-key")
    get_settings.cache_clear()
    _login_super_admin(client, db_session)

    created = client.post(
        "/api/v1/llm/providers",
        json={
            "name": "助手供应商",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "api_key": "sk-test-key",
            "is_default": True,
        },
    )
    assert created.status_code == 201, created.text
    bound = client.put(
        "/api/v1/llm/bindings/assistant",
        json={"provider_id": created.json()["id"], "prompt_id": None, "enabled": True},
    )
    assert bound.status_code == 200, bound.text

    from app.agent import llm as agent_llm

    monkeypatch.setattr(
        agent_llm,
        "run_chat",
        lambda config, messages, *, timeout=None: "这是测试回答",
    )

    thread = client.post("/api/v1/assistant/threads", json={})
    assert thread.status_code == 201, thread.text
    reply = client.post(
        f"/api/v1/assistant/threads/{thread.json()['id']}/messages",
        json={"content": "你好", "context": {"route": "/dashboard"}},
    )

    assert reply.status_code == 200, reply.text
    body = reply.json()
    assert body["configured"] is True
    assert body["answer"] == "这是测试回答"
