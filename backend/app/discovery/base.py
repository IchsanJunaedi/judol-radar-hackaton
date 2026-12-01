"""Interface dasar DiscoverySource dan model provenance hasil discovery."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


def utcnow() -> datetime:
    return datetime.now(UTC)


class ConfidenceLevel(StrEnum):
    """Indikasi konteks sumber — bukan bukti status judol."""

    LOW_GENERAL_THREAT_INTEL = "low_general_threat_intel"  # OTX, URLhaus (threat intel umum)
    LEAD = "lead"  # crt.sh, search API
    COMMUNITY = "community"  # laporan komunitas
    PUBLIC_REPORT = "public_report"  # impor CSV / laporan publik


class FetchStatus(StrEnum):
    OK = "ok"
    EMPTY = "empty"
    NOT_CONFIGURED = "not_configured"
    RATE_LIMITED = "rate_limited"
    QUOTA_EXHAUSTED = "quota_exhausted"
    TIMEOUT = "timeout"
    HTTP_ERROR = "http_error"
    PARSE_ERROR = "parse_error"
    NETWORK_ERROR = "network_error"


class DiscoveryError(Exception):
    pass


class SourceNotConfiguredError(DiscoveryError):
    pass


class RateLimitError(DiscoveryError):
    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class QuotaExhaustedError(DiscoveryError):
    def __init__(self, message: str, *, reset_at: datetime | None = None) -> None:
        super().__init__(message)
        self.reset_at = reset_at


@dataclass(frozen=True)
class DiscoveryRecord:
    """Satu kandidat mentah dengan provenance wajib sebelum normalisasi/intake."""

    raw_target: str
    source: str
    method: str
    observed_at: datetime = field(default_factory=utcnow)
    raw_ref: str | None = None
    fetch_status: str = FetchStatus.OK.value
    confidence: str = ConfidenceLevel.LEAD.value
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class DiscoveryResult:
    """Hasil satu eksekusi adapter sumber."""

    source: str
    method: str
    fetch_status: FetchStatus
    records: list[DiscoveryRecord] = field(default_factory=list)
    fetched_at: datetime = field(default_factory=utcnow)
    raw_ref: str | None = None
    error: str | None = None
    retry_after_seconds: float | None = None
    quota_remaining: int | None = None

    @property
    def ok(self) -> bool:
        return self.fetch_status in {FetchStatus.OK, FetchStatus.EMPTY}


class DiscoverySource(ABC):
    """Kontrak modular sumber discovery: tambah sumber = tambah file adapter."""

    name: str
    method: str
    confidence: ConfidenceLevel = ConfidenceLevel.LEAD
    requires_api_key: bool = False
    description: str = ""
    default_rate_per_minute: float = 30.0
    default_daily_quota: int | None = None

    def is_configured(self) -> bool:
        return True

    @abstractmethod
    def discover(self, query: str | None = None, *, limit: int = 100) -> DiscoveryResult:
        """Ambil kandidat domain dari sumber eksternal/lokal dengan batas jumlah."""

    def info(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "method": self.method,
            "confidence": self.confidence.value,
            "requires_api_key": self.requires_api_key,
            "configured": self.is_configured(),
            "description": self.description,
            "default_rate_per_minute": self.default_rate_per_minute,
            "default_daily_quota": self.default_daily_quota,
        }
