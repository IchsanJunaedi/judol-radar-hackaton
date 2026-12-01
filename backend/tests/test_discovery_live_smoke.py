"""Live smoke test (1 sumber publik tanpa API key: crt.sh).

Jalankan secara eksplisit: uv run pytest -m live -v
CI offline dapat melewatinya: uv run pytest -m "not live"
"""

import pytest

from app.core.normalize import normalize
from app.discovery.base import FetchStatus
from app.discovery.registry import SourceRegistry
from app.discovery.sources.crtsh import CrtShSource


@pytest.mark.live
def test_crtsh_live_smoke():
    reg = SourceRegistry()
    reg.register(CrtShSource())

    result = reg.discover("crtsh", query="example.com", limit=5)

    assert result.source == "crtsh"
    assert result.method == "ct_log"
    assert result.raw_ref is not None
    assert result.fetch_status == FetchStatus.OK, (
        f"crt.sh live smoke failed: status={result.fetch_status} error={result.error}"
    )
    assert len(result.records) >= 1
    for rec in result.records:
        assert rec.source == "crtsh"
        assert rec.method == "ct_log"
        assert rec.raw_ref is not None
        assert rec.observed_at is not None
        norm = normalize(rec.raw_target)
        assert norm.registrable_domain == "example.com"
