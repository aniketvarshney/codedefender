from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "CodeDefender API"

    database_url: str

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: object) -> object:
        """Use the installed Psycopg 3 SQLAlchemy driver."""
        if not isinstance(value, str):
            return value

        if value.startswith("postgres://"):
            return "postgresql+psycopg://" + value[len("postgres://"):]

        if value.startswith("postgresql://"):
            return "postgresql+psycopg://" + value[len("postgresql://"):]

        return value

    github_token: str | None = None

    groq_api_key: str | None = None

    llm_base_url: str = "https://api.groq.com/openai/v1"

    llm_model: str = "openai/gpt-oss-20b"

    auth_secret_key: str = Field(min_length=32)

    access_token_expire_minutes: int = Field(default=30, gt=0)


settings = Settings()