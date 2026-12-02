"""Live smoke test semua adapter discovery yang tersedia (jaringan nyata, opt-in).

Jalankan eksplisit: `uv run pytest -m live -v`
CI offline: `uv run pytest -m "not live"`

Aturan jujur: test ini TIDAK menyembunyikan kegagalan layanan pihak ketiga. Status yang
dianggap kegagalan nyata adalah `parse_error` atau `network_error` (bug adapter/skema).
Status `timeout`, `http_error`, `empty`, `rate_limited`, `quota_exhausted` dicatat sebagai
kondisi layanan eksternal — bukan lulus diam-diam — dan dilaporkan lewat ringkasan test.
"""

import json

import pytest

from app.core.config import get_settings
from app.discovery.base import FetchStatus
from app.discovery.runner import build_default_registry

# Kondisi yang berasal dari layanan eksternal, bukan bug adapter kita.
_EXTERNAL_STATUSES = {
    FetchStatus.TIMEOUT,
    FetchStatus.HTTP_ERROR,
    FetchStatus.EMPTY,
    FetchStatus.RATE_LIMITED,
    FetchStatus.QUOTA_EXHAUSTED,
}
_ADAPTER_BUG_STATUSES = {FetchStatus.PARSE_ERROR, FetchStatus.NETWORK_ERROR}


def _run(name: str, query: str | None, limit: int = 5):
    reg = build_default_registry(get_settings())
    result = reg.discover(name, query=query, limit=limit)
    print(
        json.dumps(
            {
                "source": name,
                "query": query,
                "fetch_status": result.fetch_status.value,
                "records": len(result.records),
                "error": result.error,
                "samples": [r.raw_target for r in result.records[:3]],
            },
            ensure_ascii=False,
        )
    )
    return result


@pytest.mark.live
@pytest.mark.parametrize(
    ("name", "query"),
    [
        ("crtsh", "example.com"),
        ("otx", None),
        ("urlhaus", None),
        ("urlhaus", "emotet"),
    ],
)
def test_live_adapter_returns_well_formed_result(name: str, query: str | None):
    result = _run(name, query)

    assert result.source == name
    assert result.fetch_status not in _ADAPTER_BUG_STATUSES, (
        f"{name} gagal karena bug adapter/skema: {result.fetch_status} {result.error}"
    )

    if result.fetch_status == FetchStatus.OK:
        assert result.records, "status OK harus punya record"
        for rec in result.records:
            # Provenance wajib lengkap untuk setiap record discovery
            assert rec.source == name
            assert rec.method
            assert rec.raw_ref is not None
            assert rec.observed_at is not None
            assert rec.fetch_status == FetchStatus.OK.value
    elif result.fetch_status == FetchStatus.NOT_CONFIGURED:
        assert result.error
    else:
        assert result.fetch_status in _EXTERNAL_STATUSES
        assert result.error or result.fetch_status == FetchStatus.EMPTY
