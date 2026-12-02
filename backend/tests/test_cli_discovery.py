"""Regresi P1 #17: DISCOVERY_JOB terdaftar di worker + bisa di-enqueue lewat CLI."""

from app.cli import handle_discovery
from app.discovery import DISCOVERY_JOB
from app.queue import jobs as queue_jobs


def test_discovery_job_constant():
    assert DISCOVERY_JOB == "run_discovery"


def test_handle_discovery_invokes_runner(monkeypatch):
    calls: list[tuple] = []

    class _FakeRunner:
        def run_all_configured(self, db, *, query=None, limit=None):
            calls.append(("all", query, limit))

        def run_source(self, db, name, *, query=None, limit=None):
            calls.append(("source", name, query, limit))

    monkeypatch.setattr("app.cli.get_default_registry", lambda: object())
    monkeypatch.setattr("app.cli.DiscoveryRunner", lambda reg: _FakeRunner())

    class _Ctx:
        def __enter__(self):
            return object()

        def __exit__(self, *a):
            return False

    monkeypatch.setattr("app.cli.get_session_factory", lambda: _Ctx)

    handle_discovery({"limit": 25, "sources": ["provider_discovery", "crtsh"]})
    assert len(calls) == 2
    assert calls[0][0] == "source" and calls[0][1] == "provider_discovery"
    assert calls[1][1] == "crtsh"

    handle_discovery({"limit": 10})
    assert calls[-1] == ("all", None, 10)


def test_enqueue_discovery_job_kind(db):
    j = queue_jobs.enqueue(db, DISCOVERY_JOB, {"limit": 5}, dedup_key="discovery:test")
    db.commit()
    assert j is not None and j.kind == "run_discovery" and j.payload["limit"] == 5
