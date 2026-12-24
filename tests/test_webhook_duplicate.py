import hashlib
import hmac
import json
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app.api.routes import github_webhooks
from app.db.session import get_db
from app.main import app


def test_duplicate_delivery_is_ignored(monkeypatch):
    secret = "local-webhook-test-secret"
    monkeypatch.setattr(
        github_webhooks,
        "get_settings",
        lambda: type("Settings", (), {"GITHUB_WEBHOOK_SECRET": secret})(),
    )
    reserve = MagicMock(side_effect=[True, False])
    monkeypatch.setattr(
        github_webhooks,
        "reserve_webhook_delivery",
        reserve,
    )
    app.dependency_overrides[get_db] = lambda: MagicMock()

    payload = {"action": "opened"}
    body = json.dumps(payload).encode("utf-8")
    signature = hmac.new(
        secret.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest()
    headers = {
        "Content-Type": "application/json",
        "X-Hub-Signature-256": f"sha256={signature}",
        "X-GitHub-Event": "issues",
        "X-GitHub-Delivery": "duplicate-test-delivery",
    }

    try:
        with TestClient(app) as client:
            first = client.post(
                "/api/v1/github/webhooks",
                content=body,
                headers=headers,
            )
            second = client.post(
                "/api/v1/github/webhooks",
                content=body,
                headers=headers,
            )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert first.status_code == 200
    assert first.json()["status"] == "ignored"
    assert second.status_code == 200
    assert second.json()["status"] == "duplicate"
    assert reserve.call_count == 2
