from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_current_user
from app.api.v1 import ai_configuration
from app.db.session import get_db


def test_credential_response_never_exposes_api_key(monkeypatch):
    credential = SimpleNamespace(
        id=uuid4(),
        provider="openai",
        status="active",
        encrypted_api_key="ciphertext",
    )
    db = MagicMock()
    service = MagicMock()
    service.save_credential.return_value = credential
    monkeypatch.setattr(
        ai_configuration,
        "get_credential_service",
        lambda: service,
    )

    app = FastAPI()
    app.include_router(ai_configuration.router, prefix="/api/v1")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=5)

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/ai/credentials",
            json={"provider": "openai", "api_key": "private-key"},
        )

    assert response.status_code == 200
    assert response.json() == {
        "id": str(credential.id),
        "provider": "openai",
        "status": "active",
    }
    assert "private-key" not in response.text
    assert "encrypted_api_key" not in response.text
    service.save_credential.assert_called_once_with(
        db,
        user_id=5,
        provider="openai",
        api_key="private-key",
    )
