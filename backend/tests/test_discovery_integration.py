"""Integration tests untuk DiscoveryRunner + API discovery/community (perlu DB uji)."""

import httpx
from sqlalchemy import select

from app.api.routes import get_discovery_registry
from app.core.config import Settings
from app.db.models import AuditLog, Candidate, Observation
from app.discovery.runner import DiscoveryRunner, build_default_registry


def test_discovery_api_sources_run_report_and_community(client, db, tokens):
    crtsh_fixture = [
        {"id": 9001, "name_value": "*.slot-live.example.com\npromo.slot-live.example.com"},
        {"id": 9002, "name_value": "localhost"},
    ]
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json=crtsh_fixture))
    http_client = httpx.Client(transport=transport)
    registry = build_default_registry(
        settings=Settings(otx_api_key="", abuse_ch_auth_key="", brave_search_api_key=""),
        client=http_client,
    )
    client.app.dependency_overrides[get_discovery_registry] = lambda: registry

    try:
        headers = tokens["reviewer"]

        # 1. List sources
        sources_resp = client.get("/api/discovery/sources", headers=headers)
        assert sources_resp.status_code == 200
        names = {s["name"] for s in sources_resp.json()}
        assert {"crtsh", "otx", "urlhaus", "brave_search", "google_cse"}.issubset(names)

        # 2. Run crtsh discovery via API
        run_resp = client.post(
            "/api/discovery/run",
            json={"source": "crtsh", "query": "%.example.com", "limit": 10},
            headers=headers,
        )
        assert run_resp.status_code == 200
        body = run_resp.json()
        assert body["fetch_status"] == "ok"
        assert (body["discovered"], body["created"], body["invalid"]) == (3, 2, 1)

        # 3. Unknown source -> 404
        unknown_resp = client.post(
            "/api/discovery/run", json={"source": "unknown"}, headers=headers
        )
        assert unknown_resp.status_code == 404

        # 4. Community submission
        comm_resp = client.post(
            "/api/community/submit",
            json={
                "urls": ["hxxps://slot-live[.]example.com/login", "baru-komunitas.example.org"],
                "reporter": "relawan-a",
                "reference_url": "https://laporan.example.id/1",
            },
            headers=headers,
        )
        assert comm_resp.status_code == 200
        cbody = comm_resp.json()
        assert (cbody["created"], cbody["duplicates"], cbody["invalid"]) == (1, 1, 0)

        # 5. Public report import (TXT)
        txt_bytes = b"# laporan publik\nhttps://publik1.example.net\nbaru-komunitas.example.org\n"
        imp_resp = client.post(
            "/api/discovery/import-report",
            files={"file": ("publik.txt", txt_bytes, "text/plain")},
            data={"source_label": "komdigi_manual", "raw_ref": "rilis-2026-05"},
            headers=headers,
        )
        assert imp_resp.status_code == 200
        ibody = imp_resp.json()
        assert (ibody["created"], ibody["duplicates"]) == (1, 1)

        # Verify provenance & audit logs persisted in DB
        cands = list(db.scalars(select(Candidate)))
        assert len(cands) == 4
        obs_sources = {o.source for o in db.scalars(select(Observation))}
        assert {"crtsh", "community", "komdigi_manual"}.issubset(obs_sources)
        audit_actions = {a.action for a in db.scalars(select(AuditLog))}
        assert {
            "discovery.run",
            "discovery.community_submit",
            "discovery.import_report",
        }.issubset(audit_actions)

        # Submitter role tidak boleh menjalankan discovery
        assert (
            client.get("/api/discovery/sources", headers=tokens["submitter"]).status_code == 403
        )
    finally:
        client.app.dependency_overrides.pop(get_discovery_registry, None)
        http_client.close()


def test_runner_run_all_configured_graceful_degradation(db):
    transport = httpx.MockTransport(lambda req: httpx.Response(503, text="upstream down"))
    with httpx.Client(transport=transport) as http_client:
        registry = build_default_registry(
            settings=Settings(otx_api_key="", abuse_ch_auth_key="", brave_search_api_key=""),
            client=http_client,
        )
        runner = DiscoveryRunner(registry)
        reports = runner.run_all_configured(db, query="%.example.com")
    assert len(reports) == 1
    assert reports[0].source == "crtsh"
    assert reports[0].fetch_status == "http_error"
