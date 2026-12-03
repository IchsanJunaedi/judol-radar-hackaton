"""Orkestrasi discovery: jalankan adapter → ingest ke intake dengan provenance penuh + audit."""

from dataclasses import dataclass, field
from functools import lru_cache

import httpx
from sqlalchemy.orm import Session

from app.auth import service as auth
from app.core.config import Settings, get_settings
from app.core.normalize import InvalidTarget
from app.db.models import User
from app.discovery.base import DiscoveryRecord, FetchStatus
from app.discovery.noise_filter import classify_discovery_noise
from app.discovery.registry import SourceRegistry
from app.discovery.sources import (
    BraveSearchSource,
    ContextDevSearchSource,
    CrtShSource,
    GoogleCseSource,
    OtxSource,
    ProviderDiscoverySource,
    SearxngSource,
    TwitterApiIoSource,
    UrlhausSource,
)
from app.intake import service as intake

DISCOVERY_JOB = "run_discovery"


def build_default_registry(
    settings: Settings | None = None, *, client: httpx.Client | None = None
) -> SourceRegistry:
    """Daftarkan semua adapter bawaan. Tambah sumber baru = tambah adapter & daftarkan di sini."""
    st = settings or get_settings()
    reg = SourceRegistry()
    reg.register(CrtShSource(settings=st, client=client))
    reg.register(OtxSource(settings=st, client=client))
    reg.register(UrlhausSource(settings=st, client=client))
    reg.register(SearxngSource(settings=st, client=client))
    reg.register(ProviderDiscoverySource(settings=st, client=client))
    reg.register(TwitterApiIoSource(settings=st, client=client))
    reg.register(BraveSearchSource(settings=st, client=client))
    reg.register(ContextDevSearchSource(settings=st, client=client))
    reg.register(GoogleCseSource(settings=st, client=client))
    return reg


@lru_cache
def get_default_registry() -> SourceRegistry:
    return build_default_registry()


@dataclass
class DiscoveryRunReport:
    source: str
    method: str
    fetch_status: str
    discovered: int = 0
    created: int = 0
    duplicates: int = 0
    invalid: int = 0
    filtered_noise: int = 0
    invalid_samples: list[dict] = field(default_factory=list)
    noise_samples: list[dict] = field(default_factory=list)
    raw_ref: str | None = None
    error: str | None = None
    retry_after_seconds: float | None = None
    quota_remaining: int | None = None


def ingest_records(
    db: Session,
    records: list[DiscoveryRecord],
    *,
    actor: User | None = None,
    commit: bool = True,
    filter_noise: bool = True,
) -> intake.BatchSummary:
    """Ingest kumpulan DiscoveryRecord ke candidates/observations dengan provenance per item.

    Secara default, target yang jelas bukan operator (vendor resmi, media, regulator,
    platform) disaring sebelum intake dan dihitung di `filtered_noise`. Tujuannya agar
    antrean review tidak dipenuhi halaman seperti Wikipedia atau situs vendor (audit P0 #6).
    """
    summary = intake.BatchSummary()
    for rec in records:
        summary.total += 1
        if filter_noise:
            noise = classify_discovery_noise(rec.raw_target)
            if noise.rejected:
                summary.filtered_noise += 1
                if len(summary.noise_samples) < 20:
                    summary.noise_samples.append(
                        {
                            "input": rec.raw_target[:200],
                            "reason": noise.reason,
                            "source": rec.source,
                        }
                    )
                continue
        try:
            with db.begin_nested():
                res = intake.ingest(
                    db,
                    rec.raw_target,
                    source=rec.source,
                    method=rec.method,
                    raw_ref=rec.raw_ref,
                    fetch_status=rec.fetch_status,
                    observed_at=rec.observed_at,
                    actor=actor,
                    commit=False,
                )
        except InvalidTarget as e:
            summary.invalid += 1
            if len(summary.invalid_samples) < 20:
                summary.invalid_samples.append({"input": rec.raw_target[:200], "reason": str(e)})
            continue
        if res.created:
            summary.created += 1
        else:
            summary.duplicates += 1
    if commit:
        db.commit()
    return summary


class DiscoveryRunner:
    def __init__(self, registry: SourceRegistry) -> None:
        self._registry = registry

    def run_source(
        self,
        db: Session,
        name: str,
        *,
        query: str | None = None,
        limit: int | None = None,
        actor: User | None = None,
    ) -> DiscoveryRunReport:
        st = get_settings()
        eff_limit = max(1, min(limit or st.discovery_default_limit, st.discovery_max_limit))
        result = self._registry.discover(name, query=query, limit=eff_limit)
        summary = (
            ingest_records(db, result.records, actor=actor, commit=False)
            if result.records
            else intake.BatchSummary()
        )
        auth.audit(
            db,
            actor,
            "discovery.run",
            "discovery_source",
            name,
            {
                "query": query,
                "fetch_status": result.fetch_status.value,
                "discovered": len(result.records),
                "created": summary.created,
                "duplicates": summary.duplicates,
                "invalid": summary.invalid,
                "filtered_noise": summary.filtered_noise,
                "quota_remaining": result.quota_remaining,
                "error": result.error,
            },
        )
        db.commit()
        return DiscoveryRunReport(
            source=result.source,
            method=result.method,
            fetch_status=result.fetch_status.value,
            discovered=len(result.records),
            created=summary.created,
            duplicates=summary.duplicates,
            invalid=summary.invalid,
            filtered_noise=summary.filtered_noise,
            invalid_samples=summary.invalid_samples,
            noise_samples=summary.noise_samples,
            raw_ref=result.raw_ref,
            error=result.error,
            retry_after_seconds=result.retry_after_seconds,
            quota_remaining=result.quota_remaining,
        )

    def run_all_configured(
        self,
        db: Session,
        *,
        query: str | None = None,
        limit: int | None = None,
        actor: User | None = None,
    ) -> list[DiscoveryRunReport]:
        reports: list[DiscoveryRunReport] = []
        for src in self._registry.configured_sources():
            reports.append(self.run_source(db, src.name, query=query, limit=limit, actor=actor))
        return reports


def fetch_status_is_transient(status: str) -> bool:
    return status in {
        FetchStatus.RATE_LIMITED.value,
        FetchStatus.TIMEOUT.value,
        FetchStatus.NETWORK_ERROR.value,
    }
