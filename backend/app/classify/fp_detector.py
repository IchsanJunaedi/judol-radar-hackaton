"""Deteksi False Positive: berita, edukasi/pemerintah, forum, review/riset, penayang iklan."""

import re
from dataclasses import dataclass
from enum import StrEnum

from app.ads.analyzer import AdAnalysisReport
from app.crawler.parser import ParsedPage


class FalsePositiveKind(StrEnum):
    NEWS_MEDIA = "news_media"
    EDUCATION_GOVERNMENT = "education_government"
    FORUM_DISCUSSION = "forum_discussion"
    REVIEW_ANALYSIS = "review_analysis"
    AD_PUBLISHER = "ad_publisher"


@dataclass(frozen=True)
class FalsePositiveSignal:
    kind: FalsePositiveKind
    penalty: float
    evidence: str
    description: str


_EDU_GOV_SUFFIXES = (".go.id", ".ac.id", ".sch.id", ".edu", ".gov", ".mil", ".or.id")

_NEWS_KEYWORDS = (
    "redaksi",
    "wartawan",
    "jurnalis",
    "breaking news",
    "berita terkini",
    "polisi menangkap",
    "bareskrim",
    "polda",
    "kejaksaan",
    "komdigi memblokir",
    "kominfo memblokir",
    "satgas judol",
    "satgas pemberantasan",
    "pemberantasan judi online",
    "tersangka",
    "laporan polisi",
    "liputan khusus",
    "baca juga",
    "artikel berita",
    "newsroom",
    "editorial",
)

_EDU_GOV_KEYWORDS = (
    "bahaya judi online",
    "dampak negatif judi",
    "pencegahan judi online",
    "stop judol",
    "anti judi online",
    "edukasi",
    "literasi digital",
    "konseling kecanduan",
    "skripsi",
    "jurnal ilmiah",
    "penelitian",
    "universitas",
    "kementerian",
    "lapor aduan",
    "aduankonten",
    "academic paper",
    "gambling addiction help",
    "responsible gambling",
    "helpline",
)

_FORUM_KEYWORDS = (
    "forum diskusi",
    "tanya jawab",
    "balasan",
    "komentar",
    "thread",
    "postingan",
    "upvote",
    "downvote",
    "replied",
    "discussion board",
    "community forum",
)

_FORUM_HOSTS = ("reddit.com", "kaskus.co.id", "quora.com", "stackoverflow.com", "medium.com")

_REVIEW_RESEARCH_KEYWORDS = (
    "threat intelligence",
    "indikator kompromi",
    "osint",
    "analisis keamanan",
    "riset keamanan",
    "cara mengenali",
    "waspada penipuan",
    "ulasan objektif",
    "investigasi digital",
    "security writeup",
    "malware analysis",
)

_WORD_CACHE: dict[str, re.Pattern[str]] = {}


def _has_phrase(phrase: str, text_lower: str) -> bool:
    pat = _WORD_CACHE.get(phrase)
    if pat is None:
        pat = re.compile(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])")
        _WORD_CACHE[phrase] = pat
    return pat.search(text_lower) is not None


def _matched_phrases(phrases: tuple[str, ...], text_lower: str) -> list[str]:
    return [p for p in phrases if _has_phrase(p, text_lower)]


def _has_operator_form(parsed: ParsedPage) -> bool:
    op_fields = {"bank", "rekening", "norek", "no_rek", "deposit", "withdraw", "nominal"}
    for form in parsed.forms:
        names = {n.lower() for n in form.input_names}
        if any(k in n for n in names for k in op_fields):
            return True
    return False


def detect_false_positives(
    parsed: ParsedPage,
    ad_report: AdAnalysisReport | None = None,
) -> list[FalsePositiveSignal]:
    """Deteksi konteks non-operator agar berita/edukasi/forum/review/penayang tidak salah skor."""
    signals: list[FalsePositiveSignal] = []
    text_lower = f"{parsed.title} {parsed.meta_description} {parsed.visible_text}".lower()
    host = (parsed.base_host or "").lower()
    reg = (parsed.base_registrable_domain or "").lower()

    # 1. Domain institusi pendidikan / pemerintah
    if any(host.endswith(sfx) for sfx in _EDU_GOV_SUFFIXES):
        signals.append(
            FalsePositiveSignal(
                kind=FalsePositiveKind.EDUCATION_GOVERNMENT,
                penalty=35.0,
                evidence=f"domain institusi/edukasi ({host})",
                description="Domain berakhiran institusi pemerintah/akademik/organisasi",
            )
        )

    # 2. Konten edukasi / pencegahan / penelitian
    edu_hits = _matched_phrases(_EDU_GOV_KEYWORDS, text_lower)
    if len(edu_hits) >= 2:
        sample = ", ".join(edu_hits[:4])
        signals.append(
            FalsePositiveSignal(
                kind=FalsePositiveKind.EDUCATION_GOVERNMENT,
                penalty=min(40.0, 14.0 * len(edu_hits)),
                evidence=f"frasa edukasi/pencegahan: {sample}",
                description="Konten bersifat edukasi, pencegahan, atau akademik",
            )
        )

    # 3. Berita / portal media
    news_hits = _matched_phrases(_NEWS_KEYWORDS, text_lower)
    if len(news_hits) >= 2:
        sample = ", ".join(news_hits[:4])
        signals.append(
            FalsePositiveSignal(
                kind=FalsePositiveKind.NEWS_MEDIA,
                penalty=min(45.0, 15.0 * len(news_hits)),
                evidence=f"frasa jurnalistik/berita: {sample}",
                description="Halaman tampak seperti artikel berita/peliputan media",
            )
        )

    # 4. Forum / diskusi komunitas
    forum_hits = _matched_phrases(_FORUM_KEYWORDS, text_lower)
    is_forum_host = reg in _FORUM_HOSTS or host in _FORUM_HOSTS
    if is_forum_host or len(forum_hits) >= 3:
        ev = f"host forum ({reg})" if is_forum_host else f"frasa forum: {', '.join(forum_hits[:4])}"
        signals.append(
            FalsePositiveSignal(
                kind=FalsePositiveKind.FORUM_DISCUSSION,
                penalty=30.0,
                evidence=ev,
                description="Halaman tampak seperti forum diskusi/tanya jawab publik",
            )
        )

    # 5. Review / riset / artikel analisis yang membahas tanpa mengoperasikan
    rev_hits = _matched_phrases(_REVIEW_RESEARCH_KEYWORDS, text_lower)
    if len(rev_hits) >= 2 and not _has_operator_form(parsed):
        sample = ", ".join(rev_hits[:4])
        signals.append(
            FalsePositiveSignal(
                kind=FalsePositiveKind.REVIEW_ANALYSIS,
                penalty=min(35.0, 15.0 * len(rev_hits)),
                evidence=f"frasa analisis/ulasan: {sample}",
                description="Halaman membahas topik judol sebagai ulasan/riset tanpa form operator",
            )
        )

    # 6. Situs penayang iklan (publisher != operator judol)
    if ad_report is not None and ad_report.publisher_likely and not _has_operator_form(parsed):
        signals.append(
            FalsePositiveSignal(
                kind=FalsePositiveKind.AD_PUBLISHER,
                penalty=25.0,
                evidence=(
                    f"ad_networks={len(ad_report.ad_network_domains)}, "
                    f"landing_leads={len(ad_report.landing_leads)}"
                ),
                description=(
                    "Halaman menayangkan iklan/banner eksternal tanpa form operator; "
                    "penayang iklan berbeda dari operator dan landing page perlu diuji terpisah"
                ),
            )
        )

    return signals
