from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache
from pydantic import Field

class Settings(BaseSettings):

    APP_NAME : str 
    DATABASE_URL : str 
    GITHUB_CLIENT_ID : str
    GITHUB_CLIENT_SECRET : str
    GITHUB_REDIRECT_URI : str
    SESSION_SECRET_KEY: str 
    SESSION_COOKIE_NAME: str = "session"
    SESSION_MAX_AGE: int = 60*60*24*7
    TEST_DATABASE_URL : str
    
    EMBEDDING_MODEL: str = "Qwen/Qwen3-Embedding-0.6B"
    EMBEDDING_DIMENSIONS: int = Field(default=1024, gt=0)
    EMBEDDING_BATCH_SIZE: int = Field(default=32, gt=0)
    EMBEDDING_DEVICE: str | None = None
    
    GITHUB_WEBHOOK_SECRET: str = Field(min_length=32)


    QDRANT_URL: str = "http://localhost:6333"
    QDRANT_API_KEY: str | None = None
    QDRANT_COLLECTION_NAME: str = "code_chunks_v1"
    QDRANT_TIMEOUT: int = Field(default=30, gt=0)
    CODE_INDEX_MAX_FILES: int = Field(default=2_000, gt=0)
    CODE_INDEX_MAX_FILE_SIZE_BYTES: int = Field(
        default=1_000_000,
        gt=0,
    )
    CODE_INDEX_MAX_TOTAL_BYTES: int = Field(
        default=50_000_000,
        gt=0,
    )
    CODE_INDEX_MAX_CONCURRENT_BLOB_REQUESTS: int = Field(
        default=5,
        gt=0,
    )

    AI_CREDENTIAL_ENCRYPTION_KEY: str | None = None

    # AI gateway
    AI_REQUEST_TIMEOUT: int = Field(
        default=60,
        gt=0,
    )

    AI_MAX_RETRIES: int = Field(
        default=2,
        ge=0,
        le=5,
    )

    # Agent execution limits
    AGENT_MAX_STEPS: int = Field(
        default=20,
        gt=0,
    )

    AGENT_MAX_REPAIR_ATTEMPTS: int = Field(
        default=3,
        ge=0,
    )

    AGENT_MAX_CONTEXT_MESSAGES: int = Field(
        default=20,
        gt=0,
    )
    
    AGENT_TASK_TIMEOUT_SECONDS: int = Field(
        default=900,
        gt=0,
    )
    # Agent context limits

    AGENT_CONTEXT_MAX_TOKENS: int = Field(
        default=16000,
        gt=0,
    )

    AGENT_CONTEXT_OUTPUT_RESERVE: int = Field(
        default=2048,
        gt=0,
    )

    AGENT_CONTEXT_SYSTEM_RESERVE: int = Field(
        default=1500,
        gt=0,
    )

    AGENT_CONTEXT_MAX_MEMORY_TOKENS: int = Field(
        default=4000,
        ge=0,
    )

    AGENT_CONTEXT_MAX_CODE_TOKENS: int = Field(
        default=10000,
        gt=0,
    )

    
    # ==========================================
    # Agent sandbox execution
    # ==========================================

    AGENT_EXECUTION_TIMEOUT_SECONDS: int = Field(
        default=120,
        gt=0,
        le=600,
    )

    AGENT_WORKSPACE_MAX_FILES: int = Field(
        default=3000,
        gt=0,
    )

    AGENT_WORKSPACE_MAX_FILE_BYTES: int = Field(
        default=5 * 1024 * 1024,
        gt=0,
    )

    AGENT_WORKSPACE_MAX_TOTAL_BYTES: int = Field(
        default=100 * 1024 * 1024,
        gt=0,
    )

    AGENT_SANDBOX_IMAGE: str = "ai-codebase-sandbox:1.0"

    AGENT_SANDBOX_MEMORY_MB: int = Field(
        default=512,
        ge=128,
    )

    AGENT_SANDBOX_CPUS: float = Field(
        default=1.0,
        gt=0,
        le=4,
    )

    AGENT_SANDBOX_PIDS_LIMIT: int = Field(
        default=128,
        gt=0,
    )

    AGENT_EXECUTION_MAX_OUTPUT_BYTES: int = Field(
        default=100 * 1024,
        gt=0,
    )

    # --------------------------------------------------
    # Machine Learning - PR Risk Prediction
    # --------------------------------------------------

    ML_ENABLED: bool = False

    ML_ARTIFACT_DIR: str = "ml_artifacts"

    ML_RANDOM_STATE: int = 42

    ML_DEFECT_WINDOW_DAYS: int = Field(
        default=90,
        gt=0,
        le=365,
    )

    ML_GITHUB_COLLECTION_PAGE_SIZE: int = Field(
        default=100,
        ge=1,
        le=100,
    )

    ML_MIN_TRAINING_SAMPLES: int = Field(
        default=1000,
        gt=0,
    )

    ML_GITHUB_TOKEN: str | None = None

    ML_COLLECTION_MAX_PRS_PER_REPOSITORY: int = Field(
        default=1000,
        gt=0,
    )

    ML_COLLECTION_HISTORY_DAYS: int = Field(
        default=1095,
        gt=0,
    )
    ML_GIT_REPOSITORY_DIR: str = "ml_artifacts/repositories"

    ML_GIT_COMMAND_TIMEOUT: int = Field(
        default=300,
        gt=0,
    )

    ML_GIT_CLONE_TIMEOUT: int = Field(
        default=1800,
        gt=0,
    )
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

@lru_cache
def get_settings() -> Settings:
    return Settings()
    