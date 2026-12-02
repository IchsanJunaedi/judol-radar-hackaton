"""Domain Discovery Engine — modular adapter sumber, rate limiting, dan quota handling."""

from app.discovery.base import (
    ConfidenceLevel,
    DiscoveryError,
    DiscoveryRecord,
    DiscoveryResult,
    DiscoverySource,
    FetchStatus,
    QuotaExhaustedError,
    RateLimitError,
    SourceNotConfiguredError,
)
from app.discovery.noise_filter import NoiseDecision, classify_discovery_noise
from app.discovery.rate_limit import QuotaManager, TokenBucketRateLimiter
from app.discovery.registry import SourceRegistry
from app.discovery.reports import ReportParseError, build_community_records, parse_public_report
from app.discovery.runner import (
    DISCOVERY_JOB,
    DiscoveryRunner,
    DiscoveryRunReport,
    build_default_registry,
    get_default_registry,
    ingest_records,
)

__all__ = [
    "DISCOVERY_JOB",
    "ConfidenceLevel",
    "DiscoveryError",
    "DiscoveryRecord",
    "DiscoveryResult",
    "DiscoveryRunReport",
    "DiscoveryRunner",
    "DiscoverySource",
    "FetchStatus",
    "NoiseDecision",
    "QuotaExhaustedError",
    "QuotaManager",
    "RateLimitError",
    "ReportParseError",
    "SourceNotConfiguredError",
    "SourceRegistry",
    "TokenBucketRateLimiter",
    "build_community_records",
    "classify_discovery_noise",
    "build_default_registry",
    "get_default_registry",
    "ingest_records",
    "parse_public_report",
]
