from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from cryptography.fernet import Fernet

from app.services.ai.credential_service import (
    CredentialDecryptionError,
    CredentialService,
    CredentialServiceError,
)


@pytest.fixture
def service(monkeypatch):
    key = Fernet.generate_key().decode("ascii")
    monkeypatch.setattr(
        "app.services.ai.credential_service.get_settings",
        lambda: SimpleNamespace(
            AI_CREDENTIAL_ENCRYPTION_KEY=key,
            AI_CREDENTIAL_ENCRYPTION_OLD_KEYS="",
        ),
    )
    return CredentialService()


def test_credential_round_trip_is_encrypted(service):
    encrypted = service.encrypt_api_key(" secret-key ")

    assert encrypted != "secret-key"
    assert service.decrypt_api_key(encrypted) == "secret-key"


def test_decryption_rejects_invalid_ciphertext(service):
    with pytest.raises(CredentialDecryptionError):
        service.decrypt_api_key("not-encrypted")


def test_save_replaces_existing_credential(service):
    db = MagicMock()
    existing = SimpleNamespace(
        encrypted_api_key=service.encrypt_api_key("old"),
        status="inactive",
    )
    db.scalar.return_value = existing

    result = service.save_credential(
        db,
        user_id=4,
        provider=" OpenAI ",
        api_key=" new-key ",
    )

    assert result is existing
    assert result.status == "active"
    assert service.decrypt_api_key(result.encrypted_api_key) == "new-key"
    db.flush.assert_called_once()


def test_get_api_key_requires_active_credential(service):
    db = MagicMock()
    db.scalar.return_value = None

    with pytest.raises(CredentialServiceError, match="No active credential"):
        service.get_api_key(db, user_id=4, provider="openai")


def test_delete_credential_flushes_deleted_row(service):
    db = MagicMock()
    credential = object()
    db.scalar.return_value = credential

    assert service.delete_credential(
        db,
        user_id=4,
        provider="openai",
    )
    db.delete.assert_called_once_with(credential)
    db.flush.assert_called_once()
