"""Crawl Frontier: antrean BFS dengan normalisasi URL, dedup, batas depth, dan budget per host."""

from collections import deque
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from app.core.config import Settings, get_settings
from app.core.normalize import InvalidTarget, normalize

_SKIP_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".svg",
    ".ico",
    ".bmp",
    ".css",
    ".js",
    ".mjs",
    ".map",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".otf",
    ".pdf",
    ".zip",
    ".rar",
    ".7z",
    ".tar",
    ".gz",
    ".mp4",
    ".webm",
    ".mp3",
    ".wav",
    ".avi",
    ".mov",
    ".exe",
    ".apk",
    ".dmg",
}


@dataclass(frozen=True)
class FrontierItem:
    url: str
    host: str
    registrable_domain: str
    depth: int
    parent_url: str | None = None
    source_kind: str = "seed"


class CrawlFrontier:
    """Antrean crawl bounded: dedup URL kanonis, batas depth, total budget, & budget per host."""

    def __init__(
        self,
        *,
        max_depth: int | None = None,
        max_pages: int | None = None,
        max_pages_per_host: int | None = None,
        allowed_registrable_domains: set[str] | None = None,
        settings: Settings | None = None,
    ) -> None:
        st = settings or get_settings()
        self.max_depth = st.crawler_max_depth if max_depth is None else max_depth
        self.max_pages = st.crawler_max_pages if max_pages is None else max_pages
        self.max_pages_per_host = (
            st.crawler_max_pages_per_host if max_pages_per_host is None else max_pages_per_host
        )
        self.allowed_registrable_domains = (
            {d.lower() for d in allowed_registrable_domains}
            if allowed_registrable_domains
            else None
        )
        self._queue: deque[FrontierItem] = deque()
        self._seen_urls: set[str] = set()
        self._host_counts: dict[str, int] = {}
        self._enqueued_total = 0
        self._popped_total = 0
        self._skipped_duplicates = 0
        self._skipped_depth = 0
        self._skipped_budget = 0
        self._skipped_invalid = 0

    def _is_binary_asset(self, url: str) -> bool:
        path = urlsplit(url).path
        suffix = PurePosixPath(path).suffix.lower()
        return suffix in _SKIP_EXTENSIONS

    def add(
        self,
        raw_url: str,
        *,
        depth: int = 0,
        parent_url: str | None = None,
        source_kind: str = "seed",
    ) -> bool:
        if depth < 0 or depth > self.max_depth:
            self._skipped_depth += 1
            return False
        if self._enqueued_total >= self.max_pages:
            self._skipped_budget += 1
            return False
        try:
            norm = normalize(raw_url)
        except InvalidTarget:
            self._skipped_invalid += 1
            return False
        if self._is_binary_asset(norm.url):
            self._skipped_invalid += 1
            return False
        if (
            self.allowed_registrable_domains is not None
            and norm.registrable_domain not in self.allowed_registrable_domains
        ):
            self._skipped_budget += 1
            return False
        if norm.url in self._seen_urls:
            self._skipped_duplicates += 1
            return False
        if self._host_counts.get(norm.host, 0) >= self.max_pages_per_host:
            self._skipped_budget += 1
            return False

        self._seen_urls.add(norm.url)
        self._host_counts[norm.host] = self._host_counts.get(norm.host, 0) + 1
        self._enqueued_total += 1
        self._queue.append(
            FrontierItem(
                url=norm.url,
                host=norm.host,
                registrable_domain=norm.registrable_domain,
                depth=depth,
                parent_url=parent_url,
                source_kind=source_kind,
            )
        )
        return True

    def add_many(
        self,
        urls: list[str],
        *,
        depth: int = 0,
        parent_url: str | None = None,
        source_kind: str = "link",
    ) -> int:
        added = 0
        for u in urls:
            if self.add(u, depth=depth, parent_url=parent_url, source_kind=source_kind):
                added += 1
        return added

    def pop(self) -> FrontierItem | None:
        if not self._queue:
            return None
        self._popped_total += 1
        return self._queue.popleft()

    def __len__(self) -> int:
        return len(self._queue)

    def stats(self) -> dict[str, int]:
        return {
            "queued": len(self._queue),
            "enqueued_total": self._enqueued_total,
            "popped_total": self._popped_total,
            "unique_hosts": len(self._host_counts),
            "skipped_duplicates": self._skipped_duplicates,
            "skipped_depth": self._skipped_depth,
            "skipped_budget": self._skipped_budget,
            "skipped_invalid": self._skipped_invalid,
        }
