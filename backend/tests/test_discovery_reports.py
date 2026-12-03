from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.routes import get_discovery_registry
from app.auth.deps import current_user
from app.core.config import Settings
from app.core.normalize import InvalidTarget, normalize
from app.db.models import Role
from app.db.session import get_db
from app.discovery.base import ConfidenceLevel, DiscoveryRecord, DiscoveryResult, FetchStatus
from app.discovery.registry import SourceRegistry
from app.discovery.reports import ReportParseError, build_community_records, parse_public_report
from app.discovery.runner import DiscoveryRunner, build_default_registry, ingest_records
from app.main import create_app


def test_parse_public_report_csv_with_metadata():
    raw = (
        b"domain,raw_ref,source\n"
        b"slot88.example.com,komdigi-2026-01,komdigi_manual\n"
        b"hxxps://togel[.]example.org/login,,\n"
    )
    recs = parse_public_report(raw, source="public_report", filename="batch1.csv")
    assert len(recs) == 2
    assert recs[0].raw_target == "slot88.example.com"
    assert recs[0].source == "komdigi_manual"
    assert recs[0].raw_ref == "komdigi-2026-01"
    assert recs[0].method == "public_report_csv"
    assert recs[0].confidence == ConfidenceLevel.PUBLIC_REPORT.value

    assert recs[1].raw_target == "hxxps://togel[.]example.org/login"
    assert recs[1].source == "public_report"
    assert recs[1].raw_ref == "batch1.csv#row=3"
    assert normalize(recs[1].raw_target).host == "togel.example.org"


def test_parse_public_report_txt_extracts_defanged_and_skips_comments():
    raw = (
        b"# Laporan publik mingguan\n"
        b"Ditemukan situs diduga judol di hxxps://gacor99[.]example.id/daftar "
        b"dan slot77(.)example.net.\n"
        b"Juga mirror https://www.gacor99.example.com/promo\n"
        b"slot77(.)example.net\n"
    )
    recs = parse_public_report(raw, source="osint_feed", filename="report.txt")
    targets = [r.raw_target for r in recs]
    assert "hxxps://gacor99[.]example.id/daftar" in targets
    assert "slot77(.)example.net" in targets
    assert "https://www.gacor99.example.com/promo" in targets
    assert len(recs) == 3  # dedup raw exact match
    assert recs[0].raw_ref == "report.txt#line=2"
    assert normalize(recs[0].raw_target).host == "gacor99.example.id"
    assert normalize(recs[1].raw_target).host == "slot77.example.net"


def test_parse_public_report_json_list_and_object():
    raw_list = b'["alpha.example.com", {"url": "https://beta.example.com", "raw_ref": "ref-2"}]'
    recs = parse_public_report(raw_list, filename="feed.json")
    assert len(recs) == 2
    assert recs[0].raw_target == "alpha.example.com"
    assert recs[1].raw_target == "https://beta.example.com"
    assert recs[1].raw_ref == "ref-2"

    raw_obj = b'{"domains": ["gamma.example.org"]}'
    recs2 = parse_public_report(raw_obj, fmt="json")
    assert len(recs2) == 1 and recs2[0].raw_target == "gamma.example.org"


def test_parse_public_report_errors():
    with pytest.raises(ReportParseError):
        parse_public_report(b"\xff\xfe\x00bad")
    with pytest.raises(ReportParseError):
        parse_public_report(b"{not valid json", fmt="json")
    with pytest.raises(ReportParseError):
        parse_public_report(b"a.com", fmt="xml")


def test_build_community_records_provenance():
    recs = build_community_records(
        ["  hxxp://slot-komunitas[.]example.com  ", "", "togel.example.org"],
        reporter="@relawan01",
        reference_url="https://forum.example.id/thread/12",
        notes="Iklan pop-up di blog lokal",
    )
    assert len(recs) == 2
    assert recs[0].source == "community"
    assert recs[0].method == "community_submission"
    assert recs[0].confidence == ConfidenceLevel.COMMUNITY.value
    assert "reporter=@relawan01" in (recs[0].raw_ref or "")
    assert "ref=https://forum.example.id/thread/12" in (recs[0].raw_ref or "")


def test_runner_and_ingest_records_unit_with_fake_session(monkeypatch):
    """Uji orkestrasi DiscoveryRunner + ingest_records tanpa bergantung PostgreSQL."""
    ingested: list[dict] = []
    audited: list[dict] = []

    class _FakeNested:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class _FakeDB:
        def __init__(self) -> None:
            self.commits = 0

        def begin_nested(self):
            return _FakeNested()

        def commit(self) -> None:
            self.commits += 1

    seen_hosts: set[str] = set()

    def fake_ingest(db, raw, **kwargs):
        n = normalize(raw)
        created = n.host not in seen_hosts
        seen_hosts.add(n.host)
        ingested.append({"host": n.host, **kwargs})
        cand = SimpleNamespace(id=len(seen_hosts), host=n.host)
        return SimpleNamespace(candidate=cand, created=created)

    def fake_audit(db, actor, action, entity_type, entity_id, detail):
        audited.append({"action": action, "entity_id": entity_id, "detail": detail})

    from app.auth import service as auth_service
    from app.intake import service as intake_service

    monkeypatch.setattr(intake_service, "ingest", fake_ingest)
    monkeypatch.setattr(auth_service, "audit", fake_audit)

    # Uji ingest_records langsung
    db = _FakeDB()
    records = [
        DiscoveryRecord(
            raw_target="alpha.example.com", source="crtsh", method="ct_log", raw_ref="r1"
        ),
        DiscoveryRecord(
            raw_target="www.alpha.example.com", source="crtsh", method="ct_log", raw_ref="r2"
        ),
        DiscoveryRecord(raw_target="127.0.0.1", source="crtsh", method="ct_log", raw_ref="r3"),
    ]
    summary = ingest_records(db, records)
    assert (summary.total, summary.created, summary.duplicates, summary.invalid) == (3, 1, 1, 1)
    assert ingested[0]["raw_ref"] == "r1"
    assert ingested[1]["raw_ref"] == "r2"
    assert db.commits == 1

    # Uji DiscoveryRunner
    from app.discovery.base import DiscoverySource

    class _StubSource(DiscoverySource):
        name = "stub"
        method = "stub_api"

        def discover(self, query=None, *, limit=100):
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.OK,
                records=[
                    DiscoveryRecord(
                        raw_target="beta.example.com",
                        source="stub",
                        method="stub_api",
                        raw_ref="s1",
                    )
                ],
                raw_ref="stub:q",
            )

    reg = SourceRegistry()
    reg.register(_StubSource())
    runner = DiscoveryRunner(reg)
    report = runner.run_source(db, "stub", query="demo")
    assert report.fetch_status == "ok"
    assert (report.discovered, report.created, report.duplicates, report.invalid) == (1, 1, 0, 0)
    assert len(audited) == 1 and audited[0]["action"] == "discovery.run"

    # Pastikan InvalidTarget tetap terpicu untuk input ilegal
    with pytest.raises(InvalidTarget):
        normalize("localhost")


def test_discovery_api_routes_unit_with_mocked_deps(monkeypatch):
    """Verifikasi endpoint FastAPI discovery & community + RBAC tanpa butuh PostgreSQL."""
    from app.auth import service as auth_service
    from app.intake import service as intake_service

    class _FakeNested:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class _FakeDB:
        def begin_nested(self):
            return _FakeNested()

        def commit(self) -> None:
            pass

    seen_hosts: set[str] = set()

    def fake_ingest(db, raw, **kwargs):
        n = normalize(raw)
        created = n.host not in seen_hosts
        seen_hosts.add(n.host)
        cand = SimpleNamespace(id=len(seen_hosts), host=n.host)
        return SimpleNamespace(candidate=cand, created=created)

    monkeypatch.setattr(intake_service, "ingest", fake_ingest)
    monkeypatch.setattr(auth_service, "audit", lambda *a, **kw: None)

    crtsh_fixture = [{"id": 501, "name_value": "*.slot-api.com\npromo.slot-api.com"}]
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json=crtsh_fixture))
    http_client = httpx.Client(transport=transport)
    registry = build_default_registry(
        settings=Settings(otx_api_key="", abuse_ch_auth_key="", brave_search_api_key=""),
        client=http_client,
    )

    active_user = SimpleNamespace(id=1, name="rev1", role=Role.REVIEWER.value, is_active=True)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: _FakeDB()
    app.dependency_overrides[current_user] = lambda: active_user
    app.dependency_overrides[get_discovery_registry] = lambda: registry

    try:
        client = TestClient(app)

        # 1. GET /api/discovery/sources
        res_src = client.get("/api/discovery/sources")
        assert res_src.status_code == 200
        assert {s["name"] for s in res_src.json()} == {
            "crtsh",
            "otx",
            "urlhaus",
            "searxng",
            "provider_discovery",
            "twitter_x",
            "brave_search",
            "context_dev",
            "google_cse",
        }

        # 2. POST /api/discovery/run
        res_run = client.post(
            "/api/discovery/run", json={"source": "crtsh", "query": "%.example.com", "limit": 5}
        )
        assert res_run.status_code == 200
        body = res_run.json()
        assert body["fetch_status"] == "ok"
        assert (body["discovered"], body["created"], body["duplicates"]) == (2, 2, 0)

        # 3. Unknown source -> 404
        assert client.post("/api/discovery/run", json={"source": "missing"}).status_code == 404

        # 4. POST /api/community/submit
        res_comm = client.post(
            "/api/community/submit",
            json={
                "urls": ["slot-api.com", "baru.example.org", "127.0.0.1"],
                "reporter": "relawan-x",
            },
        )
        assert res_comm.status_code == 200
        assert (
            res_comm.json()["created"],
            res_comm.json()["duplicates"],
            res_comm.json()["invalid"],
        ) == (1, 1, 1)

        # 5. POST /api/discovery/import-report
        res_rep = client.post(
            "/api/discovery/import-report",
            files={"file": ("laporan.txt", b"hxxps://baru2[.]example.net\nbaru.example.org\n")},
            data={"source_label": "komdigi_manual"},
        )
        assert res_rep.status_code == 200
        assert (res_rep.json()["created"], res_rep.json()["duplicates"]) == (1, 1)

        # 6. RBAC: submitter tidak diizinkan akses discovery
        active_user.role = Role.SUBMITTER.value
        assert client.get("/api/discovery/sources").status_code == 403
        assert client.post("/api/community/submit", json={"urls": ["x.com"]}).status_code == 403
    finally:
        http_client.close()
