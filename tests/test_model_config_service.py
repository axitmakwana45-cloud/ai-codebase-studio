from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from app.services.ai.model_config_service import (
    AIModelConfigurationService,
    AIProviderCredentialNotFoundError,
    UnsupportedProviderError,
)


def test_configure_model_uses_owned_active_credential():
    db = MagicMock()
    credential = SimpleNamespace(id=uuid4())
    db.scalar.side_effect = [credential, None]
    service = AIModelConfigurationService()

    configuration = service.configure_model(
        db,
        user_id=8,
        credential_id=credential.id,
        provider=" OpenAI ",
        model_name=" test-model ",
    )

    assert configuration.user_id == 8
    assert configuration.credential_id == credential.id
    assert configuration.provider == "openai"
    assert configuration.model_name == "test-model"
    db.add.assert_called_once_with(configuration)


def test_configure_model_rejects_missing_or_foreign_credential():
    db = MagicMock()
    db.scalar.return_value = None

    with pytest.raises(AIProviderCredentialNotFoundError):
        AIModelConfigurationService().configure_model(
            db,
            user_id=8,
            credential_id=uuid4(),
            provider="openai",
            model_name="test-model",
        )

    assert db.scalar.call_count == 1
    db.add.assert_not_called()


def test_configure_model_rejects_unsupported_provider():
    with pytest.raises(UnsupportedProviderError):
        AIModelConfigurationService().configure_model(
            MagicMock(),
            user_id=8,
            credential_id=uuid4(),
            provider="unknown",
            model_name="test-model",
        )


def test_get_configuration_rejects_invalid_user():
    with pytest.raises(ValueError, match="Invalid user ID"):
        AIModelConfigurationService().get_configuration(
            MagicMock(),
            user_id=0,
        )
