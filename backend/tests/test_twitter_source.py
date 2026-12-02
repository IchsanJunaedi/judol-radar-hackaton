import httpx

from app.core.config import Settings
from app.discovery.base import FetchStatus
from app.discovery.sources.twitter import TwitterApiIoSource


def test_twitter_x_not_configured():
    src = TwitterApiIoSource(settings=Settings(twitterapi_io_key=""))
    assert src.is_configured() is False
    assert src.discover("slot").fetch_status == FetchStatus.NOT_CONFIGURED


def test_twitter_x_extracts_urls_and_author_metadata():
    payload = {
        "tweets": [
            {
                "id": "12345",
                "url": "https://x.com/agen_slot88/status/12345",
                "text": "Gas daftar https://t.co/abc123 sekarang juga https://menang99.xyz/daftar",
                "author": {
                    "userName": "agen_slot88",
                    "entities": {"url": {"urls": [{"expanded_url": "https://bio-slot99.com/reg"}]}},
                },
                "entities": {
                    "urls": [
                        {"url": "https://t.co/abc123", "expanded_url": "https://slot77.vip/login"}
                    ]
                },
            }
        ]
    }

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["X-API-Key"] == "test_key"
        return httpx.Response(200, json=payload)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    src = TwitterApiIoSource(settings=Settings(twitterapi_io_key="test_key"), client=client)
    res = src.discover("slot gacor", limit=10)
    assert res.fetch_status == FetchStatus.OK
    targets = [r.raw_target for r in res.records]
    assert targets == [
        "https://slot77.vip/login",
        "https://bio-slot99.com/reg",
        "https://menang99.xyz/daftar",
    ]
    assert res.records[0].metadata["author_username"] == "agen_slot88"
    assert res.records[0].raw_ref == "https://x.com/agen_slot88/status/12345"
