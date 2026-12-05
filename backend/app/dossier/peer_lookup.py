"""Cari domain peer satu brand dari database kandidat (VPS judol_db)."""

from __future__ import annotations

import re

from sqlalchemy import or_, select

from app.db.models import Candidate
from app.db.session import get_session_factory
from app.submission.dossier_collector import normalize_seed_domain


def _brand_tokens(seed: str) -> list[str]:
    """Derive beberapa pola LIKE dari hostname seed (mis. harta138naga -> harta138)."""
    stem = seed.split(".")[0]
    tokens: list[str] = []
    if len(stem) >= 5:
        tokens.append(stem)
    m = re.match(r"^([a-z]+\d+)", stem)
    if m:
        tokens.append(m.group(1))
    m2 = re.match(r"^([a-z]+?)(\d+.*)$", stem)
    if m2 and len(m2.group(1)) >= 4:
        tokens.append(m2.group(1) + m2.group(2)[:2])
    # brand alfanumerik panjang di tengah (dragon222slot28 -> dragon222)
    m3 = re.search(r"([a-z]+\d{2,})", stem)
    if m3:
        tokens.append(m3.group(1))
    # brand dasar sebelum pemisah+angka (agustoto-17 -> agustoto)
    m4 = re.match(r"^([a-z]{4,})[-_.]\d", stem)
    if m4:
        tokens.append(m4.group(1))
    # brand dasar tanpa angka ekor (jptotolink12 -> jptotolink, rajagacor10 -> rajagacor)
    m5 = re.match(r"^([a-z][a-z0-9_-]{3,}?)\d+$", stem)
    if m5 and len(m5.group(1)) >= 5:
        tokens.append(m5.group(1).rstrip("-_."))
    deduped: list[str] = []
    seen: set[str] = set()
    for t in tokens:
        t = t.lower()
        if t not in seen and len(t) >= 4:
            seen.add(t)
            deduped.append(t)
    return deduped


def discover_peer_domains(seed: str, *, limit: int = 40) -> list[str]:
    seed = normalize_seed_domain(seed)
    if not seed:
        return []
    tokens = _brand_tokens(seed)
    if not tokens:
        return []

    factory = get_session_factory()
    patterns = [f"%{t}%" for t in tokens]
    with factory() as db:
        stmt = (
            select(Candidate.host)
            .where(
                Candidate.host != seed,
                or_(*[Candidate.host.ilike(p) for p in patterns]),
            )
            .order_by(Candidate.risk_score.desc().nullslast(), Candidate.host.asc())
            .limit(max(limit * 2, 24))
        )
        hosts = [h for h in db.scalars(stmt) if h and h != seed]

    out: list[str] = []
    seen_hosts: set[str] = set()
    for h in hosts:
        if h in seen_hosts:
            continue
        seen_hosts.add(h)
        out.append(h)
        if len(out) >= limit:
            break
    return out
