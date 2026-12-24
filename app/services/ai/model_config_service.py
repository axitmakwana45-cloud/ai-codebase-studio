from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.ai_provider_credential import (
    AIProviderCredential,
)

from app.models.ai_model_configuration import (
    AIModelConfiguration,
)

# Supported provider registry.
# Add a new provider here only after gateway support is added.
SUPPORTED_PROVIDERS = frozenset({
    "openai",
    "anthropic",
    "groq",
    "google"
})

class AIModelConfigurationError(Exception):
    """Base error for AI model configuration operations."""

class AIProviderCredentialNotFoundError(
    AIModelConfigurationError
):
    """Credential does not exist or belongs to another user."""

class UnsupportedProviderError(AIModelConfigurationError):
    """Selected provider is not in the supported registry."""

class AIModelConfigurationService:
    """
    Manage the user's selected AI provider and model.

    Each user has one active model configuration.

    The service does not commit transactions.
    The API route owns commit and rollback.
    """

    @staticmethod
    def _validate_provider(provider: str) -> str:
        if not isinstance(provider, str):
            raise ValueError(
                "Provider must be a string."
            )

        provider = provider.strip().lower()

        if not provider:
            raise ValueError(
                "Provider must not be empty."
            )

        if len(provider) > 50:
            raise ValueError(
                "Provider name must not exceed 50 characters."
            )

        if provider not in SUPPORTED_PROVIDERS:
            raise UnsupportedProviderError(
                f"Provider '{provider}' is not supported."
            )

        return provider

    @staticmethod
    def _validate_model_name(model_name: str) -> str:
        if not isinstance(model_name, str):
            raise ValueError(
                "Model name must be a string."
            )

        model_name = model_name.strip()

        if not model_name:
            raise ValueError(
                "Model name must not be empty."
            )

        if len(model_name) > 255:
            raise ValueError(
                "Model name must not exceed 255 characters."
            )

        return model_name

    def configure_model(
        self,
        db: Session,
        *,
        user_id: int,
        credential_id: UUID,
        provider: str,
        model_name: str,
    ) -> AIModelConfiguration:
        """
        Create or replace the user's selected model.

        The credential must:
        - belong to the current user (authenticated user_id)
        - be active
        - match the selected provider
        - provider must be in SUPPORTED_PROVIDERS
        """

        if user_id <= 0:
            raise ValueError(
                "Invalid user ID."
            )

        provider = self._validate_provider(
            provider
        )

        model_name = self._validate_model_name(
            model_name
        )

        # Verify credential ownership and provider.
        # user_id filter ensures another user's credential
        # can never be used, even if credential_id is known.
        credential = db.scalar(
            select(AIProviderCredential).where(
                AIProviderCredential.id == credential_id,
                AIProviderCredential.user_id == user_id,
                AIProviderCredential.provider == provider,
                AIProviderCredential.status == "active",
            )
        )

        if credential is None:
            raise AIProviderCredentialNotFoundError(
                "Active provider credential was not found "
                "for this user and provider."
            )

        try:
            with db.begin_nested():
                # One model configuration per user.
                # Lock the row to prevent concurrent duplicate creation.
                configuration = db.scalar(
                    select(AIModelConfiguration).where(
                        AIModelConfiguration.user_id == user_id
                    ).with_for_update()
                )

                if configuration is not None:
                    # Replace the previous selected model.
                    configuration.credential_id = credential.id
                    configuration.provider = provider
                    configuration.model_name = model_name
                    configuration.status = "active"

                    db.flush()
                    return configuration

                configuration = AIModelConfiguration(
                    user_id=user_id,
                    credential_id=credential.id,
                    provider=provider,
                    model_name=model_name,
                    status="active",
                )

                db.add(configuration)
                db.flush()
                return configuration

        except IntegrityError:
            # Another request created the configuration first.
            # Fetch it with lock and replace it.
            configuration = db.scalar(
                select(AIModelConfiguration).where(
                    AIModelConfiguration.user_id == user_id
                ).with_for_update()
            )
            if configuration is None:
                raise
            configuration.credential_id = credential.id
            configuration.provider = provider
            configuration.model_name = model_name
            configuration.status = "active"
            db.flush()
            return configuration

    def get_configuration(
        self,
        db: Session,
        *,
        user_id: int,
    ) -> AIModelConfiguration | None:
        """
        Return the user's selected model configuration.

        Does not return or decrypt the provider API key.
        """

        if user_id <= 0:
            raise ValueError(
                "Invalid user ID."
            )

        return db.scalar(
            select(AIModelConfiguration).where(
                AIModelConfiguration.user_id == user_id,
                AIModelConfiguration.status == "active",
            )
        )

    def delete_configuration(
        self,
        db: Session,
        *,
        user_id: int,
    ) -> bool:
        """
        Delete the user's model selection.

        This does not delete the provider credential.
        """

        configuration = db.scalar(
            select(AIModelConfiguration).where(
                AIModelConfiguration.user_id == user_id
            )
        )

        if configuration is None:
            return False

        db.delete(configuration)

        db.flush()

        return True

def get_ai_model_configuration_service(
) -> AIModelConfigurationService:
    """
    Return a model configuration service instance.
    """

    return AIModelConfigurationService()