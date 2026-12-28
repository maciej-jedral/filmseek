from functools import cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Each field can be set by an environment variable, such as FILMSEEK_DATABASE_URL."""

    model_config = SettingsConfigDict(env_prefix="FILMSEEK_")

    # The default is the `db` service in compose.yaml.
    database_url: str = "postgresql://filmseek:filmseek@db:5432/filmseek"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    # Relative to the working directory, which is the repo.
    data_directory: Path = Path("data")


@cache
def get_settings() -> Settings:
    return Settings()
