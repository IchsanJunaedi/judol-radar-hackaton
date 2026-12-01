"""Web Crawler Engine: safe_fetch SSRF, HTTP crawler, robots, parser, frontier, Playwright."""

from app.crawler.frontier import CrawlFrontier, FrontierItem
from app.crawler.http_crawler import CrawlFetchResult, CrawlFetchStatus, HttpCrawler
from app.crawler.parser import (
    ExtractedForm,
    ExtractedIframe,
    ExtractedLink,
    ExtractedScript,
    ParsedPage,
    parse_html,
)
from app.crawler.playwright_engine import (
    BlockedRequest,
    BrowserRenderResult,
    PlaywrightEngine,
    evaluate_route_request,
)
from app.crawler.redirect import RedirectSummary, analyze_redirects
from app.crawler.robots import RobotsChecker, RobotsDecision
from app.crawler.safe_fetch import (
    DNSResolutionError,
    RedirectHop,
    ResponseTooLargeError,
    SafeFetchError,
    SafeFetchResponse,
    SSRFBlockedError,
    TooManyRedirectsError,
    ValidatedTarget,
    is_public_ip,
    safe_fetch,
    validate_url_and_resolve,
)

__all__ = [
    "BlockedRequest",
    "BrowserRenderResult",
    "CrawlFetchResult",
    "CrawlFetchStatus",
    "CrawlFrontier",
    "DNSResolutionError",
    "ExtractedForm",
    "ExtractedIframe",
    "ExtractedLink",
    "ExtractedScript",
    "FrontierItem",
    "HttpCrawler",
    "ParsedPage",
    "PlaywrightEngine",
    "RedirectHop",
    "RedirectSummary",
    "ResponseTooLargeError",
    "RobotsChecker",
    "RobotsDecision",
    "SSRFBlockedError",
    "SafeFetchError",
    "SafeFetchResponse",
    "TooManyRedirectsError",
    "ValidatedTarget",
    "analyze_redirects",
    "evaluate_route_request",
    "is_public_ip",
    "parse_html",
    "safe_fetch",
    "validate_url_and_resolve",
]
