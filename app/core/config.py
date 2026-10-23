from pydantic import Field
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

    github_token: str | None = None

    groq_api_key: str | None = None

    llm_base_url: str = "https://api.groq.com/openai/v1"

    llm_model: str = "openai/gpt-oss-20b"

    auth_secret_key: str = Field(min_length=32)

    access_token_expire_minutes: int = Field(default=30, gt=0)


settings = Settings()