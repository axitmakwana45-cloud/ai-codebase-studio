from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.settings import get_settings
from app.models.ai_provider_credential import AIProviderCredential

    
class CredentialServiceError(Exception):
    """Base error for AI credential operations."""

class CredentialConfigurationError(CredentialServiceError):
    """Encryption configuration is missing or invalid."""

class CredentialDecryptionError(CredentialServiceError):
    """Stored credential cannot be decrypted."""

class CredentialService:
    """
    Encrypts and manages user-owned AI provider API keys.
    API keys are encrypted before being persisted.
    Plaintext credentials are never returned by API endpoints.
    Decrypted keys stay inside the backend only, for internal provider calls.
    """

    def __init__(self):
        settings = get_settings()

        primary_key = settings.AI_CREDENTIAL_ENCRYPTION_KEY

        if not primary_key:
            raise CredentialConfigurationError(
                "AI credential encryption is not configured."
            )

        # Old keys are kept only for decryption during rotation.
        # Format: comma-separated Fernet keys.
        old_keys_raw = getattr(
            settings, "AI_CREDENTIAL_ENCRYPTION_OLD_KEYS", ""
        ) or ""
        old_keys = [
            k.strip() for k in old_keys_raw.split(",") if k.strip()
        ]

        try:
            all_keys = [Fernet(primary_key.encode("utf-8"))]
            for old_key in old_keys:
                all_keys.append(Fernet(old_key.encode("utf-8")))

            # MultiFernet encrypts with first key, decrypts with any key.
            self._fernet = MultiFernet(all_keys)
        except (ValueError, TypeError) as exc:
            raise CredentialConfigurationError(
                "AI credential encryption key is invalid."
            ) from exc

    @staticmethod
    def _validate_provider(provider: str) -> str:
        if not isinstance(provider, str):
            raise ValueError("Provider must be a string.")

        provider = provider.strip().lower()

        if not provider:
            raise ValueError("Provider must not be empty.")

        if len(provider) > 50:
            raise ValueError(
                "Provider name must not exceed 50 characters."
            )

        return provider

    @staticmethod
    def _validate_api_key(api_key: str) -> str:
        if not isinstance(api_key, str):
            raise ValueError("API key must be a string.")

        api_key = api_key.strip()

        if not api_key:
            raise ValueError("API key must not be empty.")

        if len(api_key) > 10000:
            raise ValueError("API key is too long.")

        return api_key

    def encrypt_api_key(self, api_key: str) -> str:
        """
        Encrypt an API key for database storage.
        """

        api_key = self._validate_api_key(api_key)

        encrypted = self._fernet.encrypt(
            api_key.encode("utf-8")
        )

        return encrypted.decode("utf-8")

    def decrypt_api_key(
        self,
        encrypted_api_key: str,
    ) -> str:
        """
        Decrypt a stored API key for internal provider use.
        Never expose this return value in an API response.
        """

        if not encrypted_api_key:
            raise CredentialDecryptionError(
                "Stored credential is empty."
            )

        try:
            decrypted = self._fernet.decrypt(
                encrypted_api_key.encode("utf-8")
            )

            return decrypted.decode("utf-8")

        except (InvalidToken, ValueError, TypeError) as exc:
            raise CredentialDecryptionError(
                "Unable to decrypt stored AI credential."
            ) from exc

    def save_credential(
        self,
        db: Session,
        *,
        user_id: int,
        provider: str,
        api_key: str,
    ) -> AIProviderCredential:
        """
        Save or replace a user's credential for a provider.

        Existing credential is replaced in the same transaction.
        Safe against concurrent creation via row lock + IntegrityError retry.
        """

        if user_id <= 0:
            raise ValueError("Invalid user ID.")

        provider = self._validate_provider(provider)
        encrypted_api_key = self.encrypt_api_key(api_key)

        try:
            # SAVEPOINT: if concurrent insert fails, we can retry
            # without losing the outer transaction.
            with db.begin_nested():
                existing = db.scalar(
                    select(AIProviderCredential)
                    .where(
                        AIProviderCredential.user_id == user_id,
                        AIProviderCredential.provider == provider,
                    )
                    .with_for_update()
                )

                if existing is not None:
                    existing.encrypted_api_key = encrypted_api_key
                    existing.status = "active"
                    db.flush()
                    return existing

                credential = AIProviderCredential(
                    user_id=user_id,
                    provider=provider,
                    encrypted_api_key=encrypted_api_key,
                    status="active",
                )
                db.add(credential)
                db.flush()
                return credential

        except IntegrityError:
            # Another request created the row first.
            # Fetch it with lock and replace it.
            existing = db.scalar(
                select(AIProviderCredential)
                .where(
                    AIProviderCredential.user_id == user_id,
                    AIProviderCredential.provider == provider,
                )
                .with_for_update()
            )
            if existing is None:
                raise
            existing.encrypted_api_key = encrypted_api_key
            existing.status = "active"
            db.flush()
            return existing

    def get_credential(
        self,
        db: Session,
        *,
        user_id: int,
        provider: str,
    ) -> AIProviderCredential | None:
        """
        Return credential metadata internally.

        This method does not decrypt or expose the API key.
        """

        provider = self._validate_provider(provider)

        return db.scalar(
            select(AIProviderCredential).where(
                AIProviderCredential.user_id == user_id,
                AIProviderCredential.provider == provider,
                AIProviderCredential.status == "active",
            )
        )

    def get_api_key(
        self,
        db: Session,
        *,
        user_id: int,
        provider: str,
    ) -> str:
        """
        Retrieve and decrypt a user's active API key.

        Intended for internal gateway use only.
        Never return this value from an API endpoint.
        """

        credential = self.get_credential(
            db,
            user_id=user_id,
            provider=provider,
        )

        if credential is None:
            raise CredentialServiceError(
                "No active credential configured "
                "for the selected provider."
            )

        return self.decrypt_api_key(
            credential.encrypted_api_key
        )

    def delete_credential(
        self,
        db: Session,
        *,
        user_id: int,
        provider: str,
    ) -> bool:
        """
        Delete a user's credential for a provider.
        """

        provider = self._validate_provider(provider)

        credential = db.scalar(
            select(AIProviderCredential).where(
                AIProviderCredential.user_id == user_id,
                AIProviderCredential.provider == provider,
            )
        )

        if credential is None:
            return False

        db.delete(credential)

        db.flush()

        return True

@lru_cache(maxsize=1)
def get_credential_service() -> CredentialService:
    """
    Reuse the encryption service instance.
    """

    return CredentialService()