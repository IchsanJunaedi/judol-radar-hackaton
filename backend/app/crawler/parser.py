"""Parser HTML pasif: ekstrak metadata, teks terlihat, link, iframe, script, form, dan redirect."""

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from app.core.normalize import InvalidTarget, normalize

_META_REFRESH_URL_RE = re.compile(r"url\s*=\s*['\"]?([^'\"\s;>]+)", re.IGNORECASE)
_JS_REDIRECT_RE = re.compile(
    r"(?:window\.location(?:\.href)?|location\.href|top\.location(?:\.href)?)\s*=\s*['\"]([^'\"]+)['\"]"
    r"|(?:window\.)?location\.(?:replace|assign)\(\s*['\"]([^'\"]+)['\"]\s*\)",
    re.IGNORECASE,
)
_AD_HINT_RE = re.compile(
    r"(?:^|[-_\s])(ad|ads|adv|advert|banner|sponsor|promo|popup|popunder|floating[-_]?ad|slot[-_]?banner)(?:$|[-_\s0-9])",
    re.IGNORECASE,
)
_WHITESPACE_RE = re.compile(r"\s+")
_ONCLICK_URL_RE = re.compile(
    r"""(?:window\.open|location\.href\s*=|window\.location(?:\.href)?\s*=)\s*\(?\s*['"]([^'"]+)['"]""",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ExtractedLink:
    url: str
    text: str
    rel: tuple[str, ...] = ()
    is_external: bool = False
    host: str | None = None
    registrable_domain: str | None = None
    in_ad_container: bool = False
    has_image_child: bool = False
    image_src: str | None = None
    image_alt: str | None = None
    image_width: int | None = None
    image_height: int | None = None


@dataclass(frozen=True)
class ExtractedIframe:
    src: str
    width: int | None = None
    height: int | None = None
    sandbox: str | None = None
    title: str | None = None
    is_external: bool = False
    host: str | None = None
    registrable_domain: str | None = None
    in_ad_container: bool = False


@dataclass(frozen=True)
class ExtractedScript:
    src: str
    is_external: bool = False
    host: str | None = None
    registrable_domain: str | None = None


@dataclass(frozen=True)
class ExtractedForm:
    action: str
    method: str
    input_names: tuple[str, ...] = ()
    input_types: tuple[str, ...] = ()


@dataclass
class ParsedPage:
    base_url: str
    base_host: str | None
    base_registrable_domain: str | None
    title: str = ""
    meta_description: str = ""
    html_lang: str | None = None
    og_locale: str | None = None
    canonical_url: str | None = None
    visible_text: str = ""
    # Teks yang ada di DOM namun disembunyikan CSS (display:none, visibility:hidden,
    # font-size:0, off-screen). Sinyal khas konten judol tersuntik pada situs korban.
    hidden_text: str = ""
    links: list[ExtractedLink] = field(default_factory=list)
    iframes: list[ExtractedIframe] = field(default_factory=list)
    scripts: list[ExtractedScript] = field(default_factory=list)
    forms: list[ExtractedForm] = field(default_factory=list)
    meta_refresh_url: str | None = None
    js_redirect_urls: list[str] = field(default_factory=list)


def _safe_host_and_reg(url: str) -> tuple[str | None, str | None]:
    try:
        n = normalize(url)
        return n.host, n.registrable_domain
    except InvalidTarget:
        return None, None


def _parse_int_attr(value: object) -> int | None:
    if value is None:
        return None
    s = str(value).strip().lower().removesuffix("px")
    try:
        n = int(s)
        return n if n > 0 else None
    except ValueError:
        return None


def _has_ad_ancestor(tag: Tag, max_depth: int = 4) -> bool:
    cur: Tag | None = tag
    for _ in range(max_depth):
        if cur is None or not isinstance(cur, Tag):
            break
        classes = cur.get("class") or []
        cls_str = " ".join(classes) if isinstance(classes, list) else str(classes)
        ident = str(cur.get("id") or "")
        role_hint = f"{cls_str} {ident}"
        if role_hint.strip() and _AD_HINT_RE.search(role_hint):
            return True
        cur = cur.parent if isinstance(cur.parent, Tag) else None
    return False


_HIDDEN_STYLE_RE = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?:px|em|rem)?\b"
    r"|opacity\s*:\s*0(?:\.0+)?\b|height\s*:\s*0(?:px)?\b|width\s*:\s*0(?:px)?\b"
    r"|left\s*:\s*-\d{3,}px|top\s*:\s*-\d{3,}px|text-indent\s*:\s*-\d{3,}px",
    re.IGNORECASE,
)
_HIDDEN_ATTR_VALUES = frozenset({"hidden", "none", "true"})


def _is_hidden_tag(tag: Tag) -> bool:
    """True bila elemen (atau leluhurnya) disembunyikan CSS/atribut.

    Hanya menilai elemen in-flow biasa; `script/style/noscript` sudah dibuang terpisah.
    """
    attrs = tag.attrs or {}
    if "hidden" in attrs:
        return True
    aria = str(attrs.get("aria-hidden") or "").strip().lower()
    if aria in _HIDDEN_ATTR_VALUES:
        return True
    style = str(attrs.get("style") or "")
    if style and _HIDDEN_STYLE_RE.search(style):
        return True
    # Cek beberapa leluhur: div pembungkus sering membawa style penyembunyi.
    cur = tag.parent
    depth = 0
    while isinstance(cur, Tag) and depth < 6:
        if "hidden" in (cur.attrs or {}):
            return True
        cur_style = str((cur.attrs or {}).get("style") or "")
        if cur_style and _HIDDEN_STYLE_RE.search(cur_style):
            return True
        cur = cur.parent
        depth += 1
    return False


def _extract_hidden_text(soup: BeautifulSoup, *, max_chars: int) -> str:
    """Kumpulkan teks dari elemen yang disembunyikan CSS (calon bukti injeksi tersembunyi)."""
    parts: list[str] = []
    total = 0
    for tag in soup.find_all(["div", "span", "p", "a", "section", "li", "h1", "h2", "h3"]):
        if not isinstance(tag, Tag) or not _is_hidden_tag(tag):
            continue
        # Hindari menambahkan teks anak berulang kali: lewati jika leluhurnya juga hidden.
        if any(isinstance(anc, Tag) and _is_hidden_tag(anc) for anc in list(tag.parents)[:3]):
            continue
        text = _WHITESPACE_RE.sub(" ", tag.get_text(" ", strip=True)).strip()
        if not text:
            continue
        parts.append(text)
        total += len(text)
        if total >= max_chars:
            break
    return " ".join(parts)[:max_chars]


def _resolve_http_url(base_url: str, raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = raw.strip()
    if not cleaned or cleaned.startswith(("#", "javascript:", "mailto:", "tel:", "data:")):
        return None
    joined = urljoin(base_url, cleaned)
    scheme = urlsplit(joined).scheme.lower()
    return joined if scheme in ("http", "https") else None


def parse_html(html: str, base_url: str, *, max_text_chars: int = 20_000) -> ParsedPage:
    """Parse HTML secara pasif (tanpa eksekusi JS) untuk konten, link, iframe, dan redirect."""
    soup = BeautifulSoup(html or "", "html.parser")
    base_host, base_reg = _safe_host_and_reg(base_url)

    # Hormati <base href="..."> bila ada dan valid http/https
    effective_base = base_url
    base_tag = soup.find("base", href=True)
    if isinstance(base_tag, Tag):
        resolved_base = _resolve_http_url(base_url, str(base_tag.get("href") or ""))
        if resolved_base:
            effective_base = resolved_base

    title = _WHITESPACE_RE.sub(" ", (soup.title.string or "")).strip() if soup.title else ""

    html_lang: str | None = None
    html_tag = soup.find("html")
    if isinstance(html_tag, Tag):
        raw_lang = str(html_tag.get("lang") or "").strip()
        if raw_lang:
            html_lang = raw_lang[:32]

    meta_desc = ""
    og_locale: str | None = None
    meta_refresh_url: str | None = None
    for meta in soup.find_all("meta"):
        if not isinstance(meta, Tag):
            continue
        name = str(meta.get("name") or "").strip().lower()
        prop = str(meta.get("property") or "").strip().lower()
        http_equiv = str(meta.get("http-equiv") or "").strip().lower()
        content = str(meta.get("content") or "").strip()
        if name == "description" and content and not meta_desc:
            meta_desc = _WHITESPACE_RE.sub(" ", content)[:500]
        if prop == "og:locale" and content and og_locale is None:
            og_locale = content[:32]
        if http_equiv == "refresh" and content and meta_refresh_url is None:
            m = _META_REFRESH_URL_RE.search(content)
            if m:
                meta_refresh_url = _resolve_http_url(effective_base, m.group(1))

    canonical_url: str | None = None
    for link_tag in soup.find_all("link", href=True):
        if not isinstance(link_tag, Tag):
            continue
        rels = [str(r).lower() for r in (link_tag.get("rel") or [])]
        if "canonical" in rels:
            canonical_url = _resolve_http_url(effective_base, str(link_tag.get("href") or ""))
            break

    # Ekstrak script eksternal + deteksi hint JS redirect pada inline script (pasif)
    scripts: list[ExtractedScript] = []
    seen_scripts: set[str] = set()
    js_redirects: list[str] = []
    for script in soup.find_all("script"):
        if not isinstance(script, Tag):
            continue
        src = _resolve_http_url(effective_base, str(script.get("src") or ""))
        if src:
            if src not in seen_scripts:
                seen_scripts.add(src)
                h, reg = _safe_host_and_reg(src)
                scripts.append(
                    ExtractedScript(
                        src=src,
                        is_external=bool(reg and base_reg and reg != base_reg),
                        host=h,
                        registrable_domain=reg,
                    )
                )
        else:
            body_js = script.string or script.get_text() or ""
            for match in _JS_REDIRECT_RE.finditer(body_js):
                raw_target = match.group(1) or match.group(2)
                resolved = _resolve_http_url(effective_base, raw_target)
                if resolved and resolved not in js_redirects:
                    js_redirects.append(resolved)

    # Ekstrak iframe
    iframes: list[ExtractedIframe] = []
    for frame in soup.find_all("iframe"):
        if not isinstance(frame, Tag):
            continue
        src = _resolve_http_url(effective_base, str(frame.get("src") or ""))
        if not src:
            continue
        h, reg = _safe_host_and_reg(src)
        sandbox_attr = frame.get("sandbox")
        sandbox = (
            " ".join(sandbox_attr)
            if isinstance(sandbox_attr, list)
            else (str(sandbox_attr) if sandbox_attr is not None else None)
        )
        iframes.append(
            ExtractedIframe(
                src=src,
                width=_parse_int_attr(frame.get("width")),
                height=_parse_int_attr(frame.get("height")),
                sandbox=sandbox,
                title=str(frame.get("title")).strip()[:200] if frame.get("title") else None,
                is_external=bool(reg and base_reg and reg != base_reg),
                host=h,
                registrable_domain=reg,
                in_ad_container=_has_ad_ancestor(frame),
            )
        )

    # Ekstrak anchor links (termasuk banner <a><img></a> untuk ad intel pasif)
    links: list[ExtractedLink] = []
    for a in soup.find_all("a", href=True):
        if not isinstance(a, Tag):
            continue
        href = _resolve_http_url(effective_base, str(a.get("href") or ""))
        if not href:
            continue
        h, reg = _safe_host_and_reg(href)
        rels = tuple(str(r).lower() for r in (a.get("rel") or []))
        img = a.find("img")
        img_src = (
            _resolve_http_url(effective_base, str(img.get("src") or ""))
            if isinstance(img, Tag)
            else None
        )
        img_alt = str(img.get("alt") or "").strip()[:200] if isinstance(img, Tag) else None
        img_w = _parse_int_attr(img.get("width")) if isinstance(img, Tag) else None
        img_h = _parse_int_attr(img.get("height")) if isinstance(img, Tag) else None
        link_text = _WHITESPACE_RE.sub(" ", a.get_text(" ", strip=True))[:300]
        if not link_text:
            link_text = _WHITESPACE_RE.sub(
                " ", str(a.get("aria-label") or a.get("title") or "")
            ).strip()[:300]
        links.append(
            ExtractedLink(
                url=href,
                text=link_text,
                rel=rels,
                is_external=bool(reg and base_reg and reg != base_reg),
                host=h,
                registrable_domain=reg,
                in_ad_container=_has_ad_ancestor(a),
                has_image_child=isinstance(img, Tag),
                image_src=img_src,
                image_alt=img_alt or None,
                image_width=img_w,
                image_height=img_h,
            )
        )

    # Ekstrak link dari tombol/elemen klik (onclick, data-href, data-url)
    seen_link_urls = {lk.url for lk in links}
    for elem in soup.find_all(["button", "a", "div", "span"]):
        if not isinstance(elem, Tag):
            continue
        raw_targets: list[str] = []
        for attr in ("data-href", "data-url"):
            val = elem.get(attr)
            if val:
                raw_targets.append(str(val))
        onclick = str(elem.get("onclick") or "")
        if onclick:
            for m in _ONCLICK_URL_RE.finditer(onclick):
                raw_targets.append(m.group(1))
        for raw_t in raw_targets:
            resolved = _resolve_http_url(effective_base, raw_t)
            if not resolved or resolved in seen_link_urls:
                continue
            seen_link_urls.add(resolved)
            h, reg = _safe_host_and_reg(resolved)
            link_text = _WHITESPACE_RE.sub(" ", elem.get_text(" ", strip=True))[:300]
            if not link_text:
                link_text = _WHITESPACE_RE.sub(
                    " ", str(elem.get("aria-label") or elem.get("title") or "")
                ).strip()[:300]
            links.append(
                ExtractedLink(
                    url=resolved,
                    text=link_text,
                    rel=(),
                    is_external=bool(reg and base_reg and reg != base_reg),
                    host=h,
                    registrable_domain=reg,
                    in_ad_container=_has_ad_ancestor(elem),
                )
            )

    # Ekstrak form
    forms: list[ExtractedForm] = []
    for form in soup.find_all("form"):
        if not isinstance(form, Tag):
            continue
        raw_action = str(form.get("action") or "")
        action = _resolve_http_url(effective_base, raw_action) or effective_base
        method = str(form.get("method") or "get").strip().upper()
        names: list[str] = []
        types: list[str] = []
        for inp in form.find_all(["input", "select", "textarea"]):
            if not isinstance(inp, Tag):
                continue
            if inp.get("name"):
                names.append(str(inp.get("name"))[:80])
            t = str(inp.get("type") or inp.name).lower()[:40]
            if t not in types:
                types.append(t)
        forms.append(
            ExtractedForm(
                action=action,
                method=method,
                input_names=tuple(names[:30]),
                input_types=tuple(types[:20]),
            )
        )

    # Teks yang disembunyikan CSS adalah ciri khas injeksi SEO-hijack: konten judol ada di
    # DOM tetapi tidak terlihat reviewer di screenshot. Ambil terpisah agar bisa dilaporkan
    # sebagai bukti tersendiri, lalu buang dari "teks terlihat" (audit P1 #8).
    hidden_text = _extract_hidden_text(soup, max_chars=max_text_chars)

    # Bersihkan tag non-konten sebelum ekstrak teks terlihat
    for noise in soup(["script", "style", "noscript", "svg"]):
        noise.decompose()
    visible_text = _WHITESPACE_RE.sub(" ", soup.get_text(" ", strip=True)).strip()[:max_text_chars]

    return ParsedPage(
        base_url=effective_base,
        base_host=base_host,
        base_registrable_domain=base_reg,
        title=title[:300],
        meta_description=meta_desc,
        html_lang=html_lang,
        og_locale=og_locale,
        canonical_url=canonical_url,
        visible_text=visible_text,
        hidden_text=hidden_text,
        links=links,
        iframes=iframes,
        scripts=scripts,
        forms=forms,
        meta_refresh_url=meta_refresh_url,
        js_redirect_urls=js_redirects,
    )
