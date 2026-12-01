import pytest

from app.core.normalize import InvalidTarget, normalize


@pytest.mark.parametrize(
    "raw,host,reg",
    [
        ("Example.COM", "example.com", "example.com"),
        ("https://www.Example.com/Path?a=1#frag", "example.com", "example.com"),
        ("hxxps://evil[.]example[.]co[.]id/x", "evil.example.co.id", "example.co.id"),
        ("  http://a.b.example.com:8080/  ", "a.b.example.com", "example.com"),
        ("//example.com", "example.com", "example.com"),
        ("example.com.", "example.com", "example.com"),
        ("http://user:pw@example.com/", "example.com", "example.com"),
        ("bücher.de", "xn--bcher-kva.de", "xn--bcher-kva.de"),
        ("slot88.xyz", "slot88.xyz", "slot88.xyz"),
    ],
)
def test_normalize_ok(raw, host, reg):
    n = normalize(raw)
    assert n.host == host
    assert n.registrable_domain == reg


def test_url_canonical_drops_fragment_and_userinfo():
    n = normalize("HTTPS://WWW.Example.com/Path?a=1#frag")
    assert n.url == "https://example.com/Path?a=1"


def test_www_variants_dedup_key_equal():
    assert normalize("www.example.com").host == normalize("example.com").host


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "localhost",
        "http://127.0.0.1/",
        "http://[::1]/",
        "10.0.0.1",
        "http://example",  # tanpa TLD publik
        "ftp://example.com",
        "exa mple.com",
        "-bad-.com",
        "a" * 64 + ".com",
        "http://example.com:99999/",
        "x" * 3000,
        "foo.invalidtldzzz",
    ],
)
def test_normalize_rejects(raw):
    with pytest.raises(InvalidTarget):
        normalize(raw)


def test_non_string_rejected():
    with pytest.raises(InvalidTarget):
        normalize(None)  # type: ignore[arg-type]
