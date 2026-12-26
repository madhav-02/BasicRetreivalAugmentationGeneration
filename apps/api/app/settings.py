from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from pydantic import Field, PositiveInt, SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

from app.voyage import API_URL


class Settings(BaseSettings):
    """Configuration from environment variables, or the .env file at the repo root."""

    model_config = SettingsConfigDict(
        env_file=("../../.env", ".env"), extra="ignore", env_ignore_empty=True
    )

    postgres_password: SecretStr
    postgres_user: str = "rag"
    postgres_db: str = "rag"
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5433

    data_dir: Path = Path("../../data")
    # Where uploaded files are kept (see app/r2.py). Without these, in a folder in data_dir.
    r2_account_id: str | None = None
    r2_access_key_id: str | None = None
    r2_secret_access_key: SecretStr | None = None
    r2_bucket: str | None = None
    max_upload_mb: PositiveInt = 50
    # Longest document that is read. More pages need more memory (see docker-compose.yml).
    max_pages: PositiveInt = 200
    # Where the PDF reading models are. If unset, they are downloaded on first use.
    docling_models_dir: Path | None = None

    # Turns text into embeddings. Only needed by code that embeds; the rest runs without it.
    voyage_api_key: SecretStr | None = None
    embedding_model: str = "voyage-4"
    voyage_url: str = API_URL
    # Sorts the passages that search finds, with the same key (see app/retrieval/rerank.py).
    rerank_model: str = "rerank-3"
    # Most estimated tokens sent in one embedding request. Kept small so a new account's
    # low per-minute limit is never exceeded by a single request. Raise it once billing
    # is set up on Voyage, for faster ingestion of large documents.
    embedding_batch_tokens: PositiveInt = 6000

    # Most that may be spent on Voyage in a day, at list prices. 0 stops all paid calls.
    daily_spend_limit_usd: Decimal = Field(default=Decimal(1), ge=0, allow_inf_nan=False)

    # Names this API answers to: on this computer, and inside Docker for the web app.
    # Any other name is refused (see app/security.py).
    allowed_hosts: list[str] = ["127.0.0.1", "localhost", "[::1]", "api"]

    # Set this wherever the app is reached over HTTPS, so logins are never sent without it.
    # Off by default because some browsers refuse such cookies from plain http://localhost.
    cookie_secure: bool = False

    # Where people open the app, for the links in emails.
    app_url: str = "http://localhost:3000"
    # Sends the emails (see app/emails.py). The rest of the app runs without a key.
    resend_api_key: SecretStr | None = None
    email_from: str = "onboarding@resend.dev"
    smtp_host: str = "smtp.resend.com"
    smtp_port: int = 465
    smtp_username: str = "resend"

    # Lets people log in with Google (see app/google.py). Without these there is no such button.
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None

    # Writes the answers. A name that starts with "gemini-" is one of Google's models, and any
    # other is run on this computer by the Ollama app (see app/generation/models.py).
    answer_model: str = "gemini-3.5-flash-lite"
    gemini_api_key: SecretStr | None = None
    gemini_url: str = "https://generativelanguage.googleapis.com/v1beta"
    ollama_url: str = "http://127.0.0.1:11434"
    # Always run by Ollama. Marks answers when the app is scored (see app/evals/judge.py).
    judge_model: str = "qwen3.5:4b"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def database_url(self) -> URL:
        return URL.create(
            "postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


@lru_cache
def get_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as error:
        # List only names and reasons: the full error can include secret values.
        problems = "\n".join(
            f"  {str(e['loc'][0]).upper()}: {e['msg']}" for e in error.errors(include_input=False)
        )
        raise SystemExit(
            f"Invalid configuration:\n{problems}\nCopy .env.example to .env and fill it in."
        ) from None
