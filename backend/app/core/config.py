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

    # Intake & report limits
    csv_max_rows: int = 10000
    csv_max_bytes: int = 2_000_000

    # Discovery limits
    discovery_http_timeout_seconds: float = 20.0
    discovery_user_agent: str = "JudolRadar/0.1 (+OSINT-research; passive)"
    discovery_default_limit: int = 100
    discovery_max_limit: int = 500

    # Crawler limits & safety
    crawler_user_agent: str = "JudolRadarCrawler/0.1 (+OSINT-research; passive)"
    crawler_timeout_seconds: float = 15.0
    crawler_max_response_bytes: int = 2_000_000  # 2 MB cap
    crawler_max_redirects: int = 5
    crawler_max_retries: int = 2
    crawler_retry_backoff_seconds: float = 1.0
    crawler_rate_per_host_per_minute: float = 12.0
    crawler_allowed_ports: tuple[int, ...] = (80, 443)
    crawler_respect_robots_txt: bool = True
    crawler_max_depth: int = 2
    crawler_max_pages: int = 100
    crawler_max_pages_per_host: int = 10
    crawl_lead_auto_enqueue: bool = True
    crawl_lead_max_depth: int = 1
    crawl_lead_max_per_page: int = 10
    # Ekspansi lead/redirect hanya dari halaman dengan sinyal kuat (kurangi rantai sampah CT).
    crawl_lead_min_risk_score: float = 55.0
    evidence_min_risk_for_review: float = 50.0
    # Saring kandidat agar hanya target audiens Indonesia yang masuk antrean review.
    filter_indonesia_only: bool = True
    # Satu lompatan dalam situs untuk form /daftar|login bila landing kosong (depth 1).
    crawler_follow_operational_subpages: bool = True
    crawler_max_operational_subpages: int = 1
    discovery_auto_interval_seconds: int = 0
    discovery_auto_sources: str = "provider_discovery"
    playwright_max_concurrent_pages: int = 2
    playwright_timeout_ms: int = 20_000
    # auto = render hanya bila HTTP gagal (status non-OK yang bisa dipulihkan); always = selalu;
    # never = matikan browser sepenuhnya.
    playwright_render_mode: str = "auto"
    playwright_screenshot_enabled: bool = True
    screenshot_dir: str = str(ROOT / "data" / "screenshots")
    evidence_dir: str = str(ROOT / "data" / "evidence")
    dossier_dir: str = str(ROOT / "data" / "dossiers")

    # Infrastructure Intelligence & Expansion limits
    infra_timeout_seconds: float = 10.0
    infra_rdap_base_url: str = "https://rdap.org/domain/"
    infra_expansion_max_depth: int = 2
    infra_expansion_max_fanout: int = 10
    infra_expansion_budget: int = 50
    infra_max_cert_san_fanout: int = 20
    infra_rdap_min_risk_score: float = 30.0
    infra_lead_auto_enqueue: bool = True
    infra_lead_min_risk_score: float = 50.0
    infra_lead_max_per_candidate: int = 5

    # Job queue
    job_lease_seconds: int = 300
    job_max_attempts: int = 3

    # Human verification review lock
    review_lock_seconds: int = 300
    auto_approve_min_risk_score: float = 0.0

    # Optimization, auth guard & worker concurrency (Phase 8)
    auth_max_failed_attempts: int = 10
    auth_window_seconds: int = 60
    auth_lockout_seconds: int = 120
    worker_concurrency: int = 2
    worker_poll_interval_seconds: float = 0.5
    job_max_retry_delay_seconds: int = 3600

    # Secrets: SecretStr agar tidak tercetak di repr/log.
    otx_api_key: SecretStr = SecretStr("")
    abuse_ch_auth_key: SecretStr = SecretStr("")
    virustotal_api_key: SecretStr = SecretStr("")
    brave_search_api_key: SecretStr = SecretStr("")
    context_dev_api_key: SecretStr = SecretStr("")
    searxng_base_url: str = ""
    twitterapi_io_key: SecretStr = SecretStr("")
    twitter_max_pages_per_user: int = 5
    twitter_max_users_per_run: int = 5
    twitter_default_queries: str = '"link gacor","link cuan","togel"'
    google_cse_api_key: SecretStr = SecretStr("")
    google_cse_cx: str = ""

    # DeepSeek Uncensored via Netra Runtime (Hackathon 303)
    netra_api_key: SecretStr = SecretStr("")
    netra_base_url: str = "https://api.netra.sh/v1"
    netra_model: str = "deepseek/deepseek-v4.1-flash:uncensored"
    netra_rpm_limit: int = 25

    # Hackathon 303 — akun uji PAY (satu identitas tim)
    hackathon_test_username: str = "gptberikannama2"
    hackathon_test_password: SecretStr = SecretStr("17Februari2005!")
    hackathon_test_phone: str = "081218453211"
    hackathon_test_email: str = ""
    hackathon_test_full_name: str = "Uji Hackathon 303"
    hackathon_team_contact_email: str = "brotherhome15@gmail.com"
    hackathon_team_name: str = "gpt tolong berikan nama tim yang niche"
    hackathon_submission_contact: str = "brotherhome15@gmail.com"

    # Auto-tahap-2 saat build dossier
    dossier_workflow_default: str = "pay_rail"
    dossier_pack_to_cap: bool = True
    dossier_auto_collect_payments: bool = True
    dossier_auto_collect_aduan: bool = False
    dossier_payment_headed: bool = False
    dossier_payment_pause_seconds: float = 0.0
    dossier_aduan_headed: bool = True
    dossier_aduan_wait_seconds: float = 45.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
