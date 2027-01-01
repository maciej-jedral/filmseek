from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# The embedding models that the code knows. Any other name is refused.
type EmbeddingModel = Literal["BAAI/bge-small-en-v1.5", "voyage-4-large"]


class Settings(BaseSettings):
    """Each field can be set by an environment variable, such as FILMSEEK_DATABASE_URL."""

    model_config = SettingsConfigDict(env_prefix="FILMSEEK_")

    # The default is the `db` service in compose.yaml.
    database_url: str = "postgresql://filmseek:filmseek@db:5432/filmseek"
    embedding_model: EmbeddingModel = "BAAI/bge-small-en-v1.5"
    # Only for embedding films with voyage-4-large. A SecretStr shows as ***** when it is printed.
    voyage_api_key: SecretStr | None = None
    # Relative to the working directory, which is the repo.
    data_directory: Path = Path("data")


@cache
def get_settings() -> Settings:
    return Settings()
