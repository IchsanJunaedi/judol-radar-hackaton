from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    database_url: str = "postgresql+psycopg://localhost:5432/judol_radar"
    test_database_url: str = "postgresql+psycopg://localhost:5432/judol_radar_test"

    # Batas submission — BELUM diverifikasi ke ketentuan resmi panitia.
    submission_max_batch_size: int = 20
    submission_batch_interval_seconds: int = 3

    # Intake limits
    csv_max_rows: int = 10000
    csv_max_bytes: int = 2_000_000

    # Job queue
    job_lease_seconds: int = 300
    job_max_attempts: int = 3

    # Secrets: SecretStr agar tidak tercetak di repr/log.
    otx_api_key: SecretStr = SecretStr("")
    abuse_ch_auth_key: SecretStr = SecretStr("")
    virustotal_api_key: SecretStr = SecretStr("")
    brave_search_api_key: SecretStr = SecretStr("")


@lru_cache
def get_settings() -> Settings:
    return Settings()
