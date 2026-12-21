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


def test_twitter_x_pulls_user_timeline_pagination_and_default_keywords():
    calls: list[tuple[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.url.path, req.url.params.get("cursor", "")))
        if req.url.path.endswith("/advanced_search"):
            return httpx.Response(
                200,
                json={
                    "tweets": [
                        {
                            "id": "1",
                            "url": "https://x.com/promo_bot/status/1",
                            "text": "link gacor https://awal1.com/reg",
                            "author": {"userName": "promo_bot"},
                        }
                    ]
                },
            )
        if req.url.path.endswith("/last_tweets"):
            cur = req.url.params.get("cursor", "")
            if cur == "":
                return httpx.Response(
                    200,
                    json={
                        "tweets": [
                            {
                                "id": "2",
                                "url": "https://x.com/promo_bot/status/2",
                                "text": "daftar https://page1.com/login",
                            }
                        ],
                        "has_next_page": True,
                        "next_cursor": "c2",
                    },
                )
            return httpx.Response(
                200,
                json={
                    "tweets": [
                        {
                            "id": "3",
                            "url": "https://x.com/promo_bot/status/3",
                            "text": "bonus https://page2.com/daftar",
                        }
                    ],
                    "has_next_page": False,
                },
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    st = Settings(
        twitterapi_io_key="test_key",
        twitter_max_pages_per_user=2,
        twitter_max_users_per_run=2,
    )
    src = TwitterApiIoSource(settings=st, client=client)
    res = src.discover(None, limit=100)
    assert res.fetch_status == FetchStatus.OK
    targets = [r.raw_target for r in res.records]
    assert "https://awal1.com/reg" in targets
    assert "https://page1.com/login" in targets
    assert "https://page2.com/daftar" in targets
    assert any(p.endswith("/last_tweets") and c == "c2" for p, c in calls)


def test_discontinued_search_stops_remaining_keywords():
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.params["query"])
        return httpx.Response(410, json={"code": "service_discontinued", "message": "private"})

    st = Settings(twitterapi_io_key="test_key", twitter_default_queries="one,two")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        res = TwitterApiIoSource(settings=st, client=client).discover()
    assert calls == ["one"]
    assert res.fetch_status == FetchStatus.HTTP_ERROR
    assert res.error == "twitterapi.io HTTP 410: service_discontinued"


def test_discontinued_timeline_keeps_partial_records_and_reports_failure():
    paths = []

    def handler(req: httpx.Request) -> httpx.Response:
        paths.append(req.url.path)
        if req.url.path.endswith("/advanced_search"):
            tweet = {"text": "https://example.org/post", "author": {"userName": "example"}}
            return httpx.Response(200, json={"tweets": [tweet]})
        return httpx.Response(410, json={"code": "service_discontinued"})

    st = Settings(twitterapi_io_key="test_key", twitter_default_queries="one,two")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        res = TwitterApiIoSource(settings=st, client=client).discover()
    assert res.fetch_status == FetchStatus.HTTP_ERROR
    assert [r.raw_target for r in res.records] == ["https://example.org/post"]
    assert paths == ["/twitter/tweet/advanced_search", "/twitter/user/last_tweets"]


def test_other_gone_response_does_not_stop_remaining_keywords():
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.params["query"] == "one":
            return httpx.Response(410, text="gone")
        return httpx.Response(200, json={"tweets": [{"text": "https://example.org/post"}]})

    st = Settings(twitterapi_io_key="test_key", twitter_default_queries="one,two")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        res = TwitterApiIoSource(settings=st, client=client).discover()
    assert res.fetch_status == FetchStatus.OK
