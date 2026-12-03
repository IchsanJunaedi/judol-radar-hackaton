"""Adapter sumber discovery."""

from app.discovery.sources.crtsh import CrtShSource
from app.discovery.sources.otx import OtxSource
from app.discovery.sources.provider import ProviderDiscoverySource
from app.discovery.sources.search import (
    BraveSearchSource,
    ContextDevSearchSource,
    GoogleCseSource,
    SearxngSource,
)
from app.discovery.sources.twitter import TwitterApiIoSource
from app.discovery.sources.urlhaus import UrlhausSource

__all__ = [
    "BraveSearchSource",
    "ContextDevSearchSource",
    "CrtShSource",
    "GoogleCseSource",
    "OtxSource",
    "ProviderDiscoverySource",
    "SearxngSource",
    "TwitterApiIoSource",
    "UrlhausSource",
]
