"""Test P0 #6: penyaringan noise discovery sebelum intake (vendor/media/regulator/platform)."""

import pytest

from app.discovery.base import DiscoveryRecord
from app.discovery.noise_filter import classify_discovery_noise, query_targets_noise
from app.discovery.runner import ingest_records
from app.intake import service as intake


@pytest.mark.parametrize(
    ("url", "reason_fragment"),
    [
        ("https://www.pragmaticplay.com/en/games/", "vendor"),
        ("https://pgsoft-games.com/", "vendor"),
        ("https://en.wikipedia.org/wiki/Slot_machine", "platform"),
        ("https://www.komdigi.go.id/berita", "regulator"),
        ("https://news.detik.com/berita/judi-online", "platform"),
        ("https://disdik.kabupaten.go.id/", "institusi"),
        ("https://kampus.ac.id/penelitian", "institusi"),
        ("https://sites.google.com/view/slot", "platform"),
        ("https://foo.pages.dev/", "platform"),
        ("https://www.instagram.com/dewa88/", "platform"),
        ("https://slot-gacor--maxwin.ahlemeyewear.com/", "double hyphen"),
        ("https://gacor--77.netlify.lol/", "platform"),
        ("http://slot-gacor--4d.themeadow.com/", "double hyphen"),
    ],
)
def test_noise_targets_are_rejected(url: str, reason_fragment: str):
    decision = classify_discovery_noise(url)
    assert decision.rejected is True
    assert reason_fragment in (decision.reason or "")


@pytest.mark.parametrize(
    "url",
    [
        "https://dewa88.xyz/",
        "https://brand-baru777.vip/daftar",
        "https://slotgacor-maxwin88.xyz/",
        "https://mirror-operator.top/",
    ],
)
def test_operator_like_targets_pass_filter(url: str):
    assert classify_discovery_noise(url).rejected is False


def test_unparseable_target_is_left_for_intake(db):
    """Input rusak bukan noise: biar intake yang menolak sebagai invalid."""
    assert classify_discovery_noise("127.0.0.1").rejected is False


def test_query_targeting_noise_domains_is_flagged():
    assert query_targets_noise("site:wikipedia.org slot") is True
    assert query_targets_noise("slot gacor") is False


def test_ingest_records_filters_noise_without_creating_candidates(db):
    """Regresi: hasil search berisi vendor/wikipedia tidak boleh jadi kandidat."""
    records = [
        DiscoveryRecord(
            raw_target="https://www.pragmaticplay.com/",
            source="searxng",
            method="search_api",
        ),
        DiscoveryRecord(
            raw_target="https://en.wikipedia.org/wiki/Slot_machine",
            source="searxng",
            method="search_api",
        ),
        DiscoveryRecord(
            raw_target="https://dewa88-baru.xyz/daftar",
            source="searxng",
            method="search_api",
        ),
    ]
    summary = ingest_records(db, records, commit=True)

    assert summary.total == 3
    assert summary.filtered_noise == 2
    assert summary.created == 1
    assert len(summary.noise_samples) == 2

    from sqlalchemy import select

    from app.db.models import Candidate

    hosts = {c.host for c in db.scalars(select(Candidate))}
    assert hosts == {"dewa88-baru.xyz"}


def test_ingest_records_can_disable_noise_filter(db):
    records = [
        DiscoveryRecord(
            raw_target="https://en.wikipedia.org/wiki/Slot_machine",
            source="manual_import",
            method="public_report_csv",
        )
    ]
    summary = ingest_records(db, records, commit=True, filter_noise=False)
    assert summary.filtered_noise == 0
    assert summary.created == 1


def test_batch_summary_defaults_keep_noise_fields():
    s = intake.BatchSummary()
    assert s.filtered_noise == 0 and s.noise_samples == []
