
import hashlib
import hmac
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.api.routes import github_webhooks


TEST_SECRET = "test-webhook-secret-for-unit-tests"
ENDPOINT = "/api/v1/github/webhooks"

client = TestClient(app)


@pytest.fixture(autouse=True)
def configure_test_secret(monkeypatch):
    # Avoid depending on the real .env secret during tests.
    monkeypatch.setattr(
        github_webhooks,
        "get_settings",
        lambda: SimpleNamespace(
            GITHUB_WEBHOOK_SECRET=TEST_SECRET
        ),
    )


def make_signature(body: bytes) -> str:
    digest = hmac.new(
        TEST_SECRET.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest()
    return f"sha256={digest}"


def send_webhook(event: str, payload: dict) -> object:
    body = json.dumps(payload).encode("utf-8")

    return client.post(
        ENDPOINT,
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": make_signature(body),
            "X-GitHub-Event": event,
            "X-GitHub-Delivery": f"test-{uuid4()}",
        },
    )


def pull_request_payload(action: str = "opened") -> dict:
    return {
        "action": action,
        "repository": {
            "id": 12345,
            "full_name": "test-owner/test-repo",
        },
        "pull_request": {
            "number": 7,
            "head": {"sha": "abc123"},
        },
    }


def push_payload() -> dict:
    return {
        "ref": "refs/heads/main",
        "repository": {
            "id": 12345,
            "full_name": "test-owner/test-repo",
        },
        "commits": [
            {"id": "commit001"},
            {"id": "commit002"},
        ],
        "head_commit": {"id": "commit002"},
    }


def test_valid_pull_request_event():
    response = send_webhook(
        "pull_request",
        pull_request_payload("opened"),
    )

    assert response.status_code == 200
    assert response.json()["status"] == "accepted"
    assert response.json()["event"] == "pull_request"
    assert response.json()["pull_request_number"] == 7


@pytest.mark.parametrize(
    "action",
    ["opened", "reopened", "synchronize", "closed"],
)
def test_supported_pull_request_actions(action):
    response = send_webhook(
        "pull_request",
        pull_request_payload(action),
    )

    assert response.status_code == 200
    assert response.json()["status"] == "accepted"


def test_unsupported_pull_request_action():
    response = send_webhook(
        "pull_request",
        pull_request_payload("assigned"),
    )

    assert response.status_code == 200
    assert response.json()["status"] == "ignored"


def test_valid_push_event():
    response = send_webhook("push", push_payload())

    assert response.status_code == 200
    assert response.json()["status"] == "accepted"
    assert response.json()["commit_count"] == 2


def test_invalid_signature():
    body = json.dumps(
        pull_request_payload()
    ).encode("utf-8")

    response = client.post(
        ENDPOINT,
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": "sha256=invalid",
            "X-GitHub-Event": "pull_request",
            "X-GitHub-Delivery": "test-delivery-002",
        },
    )

    assert response.status_code == 403


def test_missing_signature_header():
    response = client.post(
        ENDPOINT,
        json=pull_request_payload(),
        headers={
            "X-GitHub-Event": "pull_request",
            "X-GitHub-Delivery": "test-delivery-003",
        },
    )

    assert response.status_code == 400


def test_missing_event_header():
    body = json.dumps(pull_request_payload()).encode("utf-8")

    response = client.post(
        ENDPOINT,
        content=body,
        headers={
            "X-Hub-Signature-256": make_signature(body),
            "X-GitHub-Delivery": "test-delivery-004",
        },
    )

    assert response.status_code == 400


def test_malformed_json():
    body = b'{"action":'

    response = client.post(
        ENDPOINT,
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": make_signature(body),
            "X-GitHub-Event": "pull_request",
            "X-GitHub-Delivery": "test-delivery-005",
        },
    )

    assert response.status_code == 400


def test_unsupported_event_is_ignored():
    response = send_webhook(
        "issues",
        {"action": "opened"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "ignored"


def test_missing_repository_identity():
    payload = pull_request_payload()
    payload["repository"] = {}

    response = send_webhook("pull_request", payload)

    assert response.status_code == 400


def test_invalid_pull_request_object():
    payload = pull_request_payload()
    payload["pull_request"] = None

    response = send_webhook("pull_request", payload)

    assert response.status_code == 400
