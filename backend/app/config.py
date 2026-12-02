from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Multilingual AI Document Intelligence & Reconciliation Platform"
    app_version: str = "1.0.0"
    pipeline_version: str = "pipeline_v1.0"
    reconciliation_algorithm_version: str = "recon_v1.0"
    prompt_version: str = "extract_prompt_v1.0"

    database_url: str = "postgresql+psycopg://docintel:docintel@localhost:5432/docintel"
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"

    storage_dir: str = "./storage"
    max_file_mb: int = 100
    max_pdf_pages: int = 1500
    max_spreadsheet_rows: int = 10000
    max_xlsx_uncompressed_mb: int = 200
    max_xlsx_compression_ratio: int = 50
    max_zip_entries: int = 2000
    max_image_pixels: int = 50_000_000
    page_chunk_size: int = 15
    parser_timeout_seconds: int = 45

    llm_provider: str = "openai"
    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_model: str = "gpt-4o-mini"
    embedding_api_key: str = ""
    embedding_base_url: str = ""
    embedding_model: str = "text-embedding-3-small"
    embedding_dim: int = 1536
    llm_timeout_seconds: int = 60

    cors_origins: str = "http://localhost:3000"
    run_tasks_eager: bool = False

    @property
    def storage_path(self) -> Path:
        p = Path(self.storage_dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
