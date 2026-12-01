"""Parser laporan publik (CSV/TXT/JSON) dan builder laporan komunitas dengan provenance."""

import csv
import io
import json
import re
from pathlib import Path

from app.core.config import get_settings
from app.discovery.base import ConfidenceLevel, DiscoveryRecord, FetchStatus, utcnow

# Ekstrak URL (termasuk defanged hxxp/h**p/[.]) atau domain kandidat dari teks laporan publik.
_URL_OR_DOMAIN_RE = re.compile(
    r"(?:"
    r"(?:https?|hxxps?|h\*\*ps?)(?:\[:\]|:)//(?:\[\.\]|\(\.\)|\[:\]|[^\s<>\"',;)}\[\]])+"
    r"|"
    r"(?:[a-zA-Z0-9-]+(?:\[\.\]|\(\.\)|\.))+[a-zA-Z]{2,24}(?:/[^\s<>\"',;)}\]]*)?"
    r")"
)


class ReportParseError(ValueError):
    pass


def _sanitize_source_label(label: str, default: str = "public_report") -> str:
    clean = re.sub(r"[^a-zA-Z0-9_.-]+", "_", (label or "").strip()).strip("_").lower()
    return (clean or default)[:64]


def _detect_format(filename: str | None, text: str, fmt: str) -> str:
    f = (fmt or "auto").strip().lower()
    if f in {"csv", "txt", "json"}:
        return f
    if f != "auto":
        raise ReportParseError(f"unsupported report format: {fmt}")
    if filename:
        ext = Path(filename).suffix.lower()
        if ext == ".csv":
            return "csv"
        if ext == ".json":
            return "json"
        if ext in {".txt", ".md", ".log", ".list"}:
            return "txt"
    stripped = text.lstrip()
    if stripped.startswith(("[", "{")):
        return "json"
    first_line = next((ln.strip() for ln in stripped.splitlines() if ln.strip()), "")
    if "," in first_line:
        return "csv"
    return "txt"


def _parse_csv_records(
    text: str,
    *,
    source: str,
    filename: str | None,
    default_raw_ref: str | None,
    max_rows: int,
) -> list[DiscoveryRecord]:
    rows = list(csv.reader(io.StringIO(text)))
    rows = [r for r in rows if r and any(c.strip() for c in r)]
    if not rows:
        return []

    header = [c.strip().lower() for c in rows[0]]
    target_col = next((header.index(k) for k in ("url", "domain", "host") if k in header), None)
    has_header = target_col is not None
    body = rows[1:] if has_header else rows
    col = target_col or 0

    ref_col = (
        next(
            (header.index(k) for k in ("raw_ref", "reference", "ref", "notes") if k in header),
            None,
        )
        if has_header
        else None
    )
    src_col = (
        next((header.index(k) for k in ("source", "reporter") if k in header), None)
        if has_header
        else None
    )

    if len(body) > max_rows:
        raise ReportParseError(f"too many rows (max {max_rows})")

    now = utcnow()
    base_ref = default_raw_ref or filename or "csv_report"
    records: list[DiscoveryRecord] = []

    for row_idx, row in enumerate(body, start=2 if has_header else 1):
        if len(row) <= col:
            continue
        target = row[col].strip()
        if not target:
            continue
        row_ref = (
            row[ref_col].strip()
            if ref_col is not None and len(row) > ref_col and row[ref_col].strip()
            else f"{base_ref}#row={row_idx}"
        )
        row_source = (
            _sanitize_source_label(row[src_col], default=source)
            if src_col is not None and len(row) > src_col and row[src_col].strip()
            else source
        )
        records.append(
            DiscoveryRecord(
                raw_target=target,
                source=row_source,
                method="public_report_csv",
                observed_at=now,
                raw_ref=row_ref[:2048],
                fetch_status=FetchStatus.OK.value,
                confidence=ConfidenceLevel.PUBLIC_REPORT.value,
            )
        )
    return records


def _parse_json_records(
    text: str,
    *,
    source: str,
    filename: str | None,
    default_raw_ref: str | None,
    max_rows: int,
) -> list[DiscoveryRecord]:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as e:
        raise ReportParseError(f"invalid JSON report: {e}") from e

    if isinstance(payload, dict):
        items = (
            payload.get("items")
            or payload.get("domains")
            or payload.get("urls")
            or payload.get("records")
        )
    else:
        items = payload

    if not isinstance(items, list):
        raise ReportParseError(
            "JSON report must be a list or contain an 'items'/'domains'/'urls' list"
        )
    if len(items) > max_rows:
        raise ReportParseError(f"too many items (max {max_rows})")

    now = utcnow()
    base_ref = default_raw_ref or filename or "json_report"
    records: list[DiscoveryRecord] = []

    for idx, item in enumerate(items, start=1):
        if isinstance(item, str):
            target = item.strip()
            ref = f"{base_ref}#item={idx}"
            rec_source = source
        elif isinstance(item, dict):
            target = str(
                item.get("url") or item.get("domain") or item.get("host") or ""
            ).strip()
            ref = str(item.get("raw_ref") or item.get("reference") or f"{base_ref}#item={idx}")
            rec_source = (
                _sanitize_source_label(str(item.get("source")), default=source)
                if item.get("source")
                else source
            )
        else:
            continue
        if not target:
            continue
        records.append(
            DiscoveryRecord(
                raw_target=target,
                source=rec_source,
                method="public_report_json",
                observed_at=now,
                raw_ref=ref[:2048],
                fetch_status=FetchStatus.OK.value,
                confidence=ConfidenceLevel.PUBLIC_REPORT.value,
            )
        )
    return records


def _parse_txt_records(
    text: str,
    *,
    source: str,
    filename: str | None,
    default_raw_ref: str | None,
    max_rows: int,
) -> list[DiscoveryRecord]:
    now = utcnow()
    base_ref = default_raw_ref or filename or "text_report"
    seen: set[str] = set()
    records: list[DiscoveryRecord] = []

    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        matches = _URL_OR_DOMAIN_RE.findall(line)
        candidates = matches if matches else [line]
        for token in candidates:
            cleaned = token.strip().rstrip(".,;:!?)\"'")
            if not cleaned or cleaned.lower() in seen:
                continue
            seen.add(cleaned.lower())
            records.append(
                DiscoveryRecord(
                    raw_target=cleaned,
                    source=source,
                    method="public_report_txt",
                    observed_at=now,
                    raw_ref=f"{base_ref}#line={line_no}"[:2048],
                    fetch_status=FetchStatus.OK.value,
                    confidence=ConfidenceLevel.PUBLIC_REPORT.value,
                )
            )
            if len(records) > max_rows:
                raise ReportParseError(f"too many entries (max {max_rows})")
    return records


def parse_public_report(
    data: bytes,
    *,
    source: str = "public_report",
    filename: str | None = None,
    default_raw_ref: str | None = None,
    fmt: str = "auto",
) -> list[DiscoveryRecord]:
    """Parse file laporan publik (CSV/TXT/JSON) menjadi list DiscoveryRecord ber-provenance."""
    st = get_settings()
    if len(data) > st.csv_max_bytes:
        raise ReportParseError("file too large")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise ReportParseError("file must be UTF-8") from e

    clean_source = _sanitize_source_label(source)
    detected = _detect_format(filename, text, fmt)

    if detected == "csv":
        return _parse_csv_records(
            text,
            source=clean_source,
            filename=filename,
            default_raw_ref=default_raw_ref,
            max_rows=st.csv_max_rows,
        )
    if detected == "json":
        return _parse_json_records(
            text,
            source=clean_source,
            filename=filename,
            default_raw_ref=default_raw_ref,
            max_rows=st.csv_max_rows,
        )
    return _parse_txt_records(
        text,
        source=clean_source,
        filename=filename,
        default_raw_ref=default_raw_ref,
        max_rows=st.csv_max_rows,
    )


def build_community_records(
    targets: list[str],
    *,
    reporter: str | None = None,
    reference_url: str | None = None,
    notes: str | None = None,
) -> list[DiscoveryRecord]:
    """Susun DiscoveryRecord dari submission komunitas dengan provenance jelas."""
    now = utcnow()
    ref_parts: list[str] = []
    if reporter and reporter.strip():
        ref_parts.append(f"reporter={reporter.strip()[:80]}")
    if reference_url and reference_url.strip():
        ref_parts.append(f"ref={reference_url.strip()[:500]}")
    if notes and notes.strip():
        ref_parts.append(f"notes={notes.strip()[:300]}")
    raw_ref = " | ".join(ref_parts) if ref_parts else "community_submission"

    records: list[DiscoveryRecord] = []
    for raw in targets:
        cleaned = (raw or "").strip()
        if not cleaned:
            continue
        records.append(
            DiscoveryRecord(
                raw_target=cleaned,
                source="community",
                method="community_submission",
                observed_at=now,
                raw_ref=raw_ref[:2048],
                fetch_status=FetchStatus.OK.value,
                confidence=ConfidenceLevel.COMMUNITY.value,
                metadata={
                    "reporter": reporter.strip()[:80] if reporter and reporter.strip() else None,
                    "reference_url": (
                        reference_url.strip()[:500]
                        if reference_url and reference_url.strip()
                        else None
                    ),
                },
            )
        )
    return records
