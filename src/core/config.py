from functools import lru_cache
from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR: Path = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Paths (cross-platform via pathlib)
    data_dir: Path = Field(default=BASE_DIR / "data", alias="DATA_DIR")
    models_dir: Path = Field(default=BASE_DIR / "models", alias="MODELS_DIR")

    # Cloud LLM Configuration (for heavy reasoning: root-cause RAG & analytics QA)
    llm_api_key: str = Field(default="", alias="LLM_API_KEY")
    llm_base_url: str = Field(default="https://api.openai.com/v1", alias="LLM_BASE_URL")
    llm_model: str = Field(default="gpt-4o-mini", alias="LLM_MODEL")
    llm_timeout_seconds: int = Field(default=30, alias="LLM_TIMEOUT_SECONDS")

    # Local Lightweight Embedding & ML Classifier Configuration
    local_embedding_model: str = Field(
        default="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        alias="LOCAL_EMBEDDING_MODEL",
    )
    embedding_dim: int = Field(default=384, alias="EMBEDDING_DIM")
    classifier_model_filename: str = Field(
        default="severity_classifier.joblib",
        alias="CLASSIFIER_MODEL_FILENAME",
    )
    dedup_similarity_threshold: float = Field(
        default=0.86,
        alias="DEDUP_SIMILARITY_THRESHOLD",
    )

    # PostgreSQL Configuration
    postgres_user: str = Field(default="pulseops", alias="POSTGRES_USER")
    postgres_password: str = Field(default="pulseops_secret", alias="POSTGRES_PASSWORD")
    postgres_db: str = Field(default="pulseops_db", alias="POSTGRES_DB")
    postgres_host: str = Field(default="localhost", alias="POSTGRES_HOST")
    postgres_port: int = Field(default=5432, alias="POSTGRES_PORT")

    # Qdrant Configuration
    qdrant_host: str = Field(default="localhost", alias="QDRANT_HOST")
    qdrant_port: int = Field(default=6333, alias="QDRANT_PORT")
    qdrant_collection: str = Field(default="user_feedbacks", alias="QDRANT_COLLECTION")

    # Optional Automation / Webhook Configuration
    alert_webhook_url: str = Field(default="", alias="ALERT_WEBHOOK_URL")
    github_token: str = Field(default="", alias="GITHUB_TOKEN")
    github_repo: str = Field(default="", alias="GITHUB_REPO")

    @property
    def classifier_model_path(self) -> Path:
        return self.models_dir / self.classifier_model_filename

    @property
    def sample_feedbacks_path(self) -> Path:
        return self.data_dir / "raw" / "sample_feedbacks.csv"

    @property
    def knowledge_base_path(self) -> Path:
        return self.data_dir / "knowledge_base" / "product_docs.md"

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+psycopg2://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.models_dir.mkdir(parents=True, exist_ok=True)
    return settings