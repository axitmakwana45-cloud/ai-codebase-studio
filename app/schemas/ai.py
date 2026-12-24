from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
)

# ==========================================
# Provider credential schemas
# ==========================================

class AIProviderCredentialCreate(BaseModel):
    """
    Request schema for saving an AI provider API key.
    """

    provider: str = Field(
        min_length=1,
        max_length=50,
    )

    api_key: str = Field(
        min_length=1,
        max_length=10000,
    )

    model_config = ConfigDict(
        extra="forbid",
    )

    @field_validator("provider", mode="before")
    @classmethod
    def normalize_provider(cls, v: str) -> str:
        if isinstance(v, str):
            return v.strip().lower()
        return v

    @field_validator("api_key")
    @classmethod
    def validate_api_key(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("api_key must not be empty or whitespace-only")
        return v.strip()

class AIProviderCredentialResponse(BaseModel):
    """
    Safe credential response.

    Never return the actual API key.
    """

    id: UUID

    provider: str

    status: str

    model_config = ConfigDict(
        from_attributes=True,
    )

# ==========================================
# AI model configuration schemas
# ==========================================

class AIModelConfigurationCreate(BaseModel):
    """
    Request schema for selecting an AI model.
    """

    credential_id: UUID

    provider: str = Field(
        min_length=1,
        max_length=50,
    )

    model_name: str = Field(
        min_length=1,
        max_length=255,
    )

    model_config = ConfigDict(
        extra="forbid",
    )

    @field_validator("provider", mode="before")
    @classmethod
    def normalize_provider(cls, v: str) -> str:
        if isinstance(v, str):
            return v.strip().lower()
        return v

    @field_validator("model_name")
    @classmethod
    def strip_model_name(cls, v: str) -> str:
        if isinstance(v, str):
            v = v.strip()
            if not v:
                raise ValueError("model_name must not be empty or whitespace-only")
            return v
        return v

class AIModelConfigurationResponse(BaseModel):
    """
    Safe response containing the selected model.
    """

    id: UUID

    credential_id: UUID

    provider: str

    model_name: str

    status: str

    model_config = ConfigDict(
        from_attributes=True,
    )

# ==========================================
# Model selection response
# ==========================================

class AIModelSelectionResponse(BaseModel):
    """
    Response containing the user's selected model.
    """

    configured: bool

    configuration: (
        AIModelConfigurationResponse | None
    )



