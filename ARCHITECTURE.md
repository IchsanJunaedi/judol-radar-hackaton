# ARCHITECTURE

## Gambaran
```mermaid
flowchart LR
  subgraph Discovery
    S1[Search adapter]-->DQ
    S2[Public reports]-->DQ
    S3[OTX/URLhaus]-->DQ
    S4[crt.sh]-->DQ
    S5[Community submit]-->DQ
    S6[Crawl links / Infra leads]-->DQ
  end
  DQ[Intake: normalize + dedup + provenance]-->DB[(PostgreSQL)]
  DQ-->CQ[Redis/Celery queue]
  CQ-->CR[Crawler: SafeFetch + httpx + Playwright]
  CR-->AD[Ad Intelligence]
  CR-->INF[Infrastructure Intel + NetworkX graph]
  CR-->CL[Classifier + risk score + FP check]
  INF-->|lead terbatas|DQ
  CR-->EV[Evidence store: files + DB]
  CL-->EV
  EV-->API[FastAPI]
  DB-->API
  API-->UI[Next.js dashboard]
  UI-->|Approve/Reject/Investigate|API
  API-->SUB[Submission manager: queue, batch, export]
```

## Modul (backend `app/`)
| Modul | Tanggung jawab | Bergantung pada |
|---|---|---|
| `core/` | config, normalisasi domain, state machine status, audit | — |
| `db/` | model SQLAlchemy, session, migrasi (Alembic) | core |
| `intake/` | terima kandidat, normalisasi, dedup, simpan provenance | core, db |
| `discovery/` | adapter sumber (`DiscoverySource`), scheduler | intake |
| `crawler/` | `safe_fetch` (SSRF), http, playwright, parser, link/iframe extractor, redirect, screenshot, frontier | core |
| `ads/` | deteksi iklan pasif, klasifikasi URL iklan vs analytics/CDN | crawler |
| `infra/` | DNS, RDAP, ASN, TLS, CT, graph, expansion controller | crawler(safe), intake |
| `classify/` | rules, keyword, struktur halaman, FP, risk score, AI opsional | crawler output |
| `evidence/` | rekam & simpan evidence (DB + filesystem) | semua analisis |
| `review/` | approve/reject/investigate, alasan penolakan, history | db, core |
| `submission/` | queue, batch, export, tracking, locking | review |
| `auth/` | user, role (admin/reviewer/submitter), audit | db |
| `api/` | router FastAPI | semua |
| `workers/` | task Celery | crawler, infra, classify |

## State Machine
`DISCOVERED → ANALYZED → EVIDENCE_READY → REVIEWED(approved) → SUBMITTED → PENDING → ACCEPTED | REJECTED`
- Reject reviewer: `REJECTED` internal dengan `rejection_reason` + `rejected_by=reviewer`; `REJECTED` panitia ditandai `decided_by=committee`. Dua asal dibedakan lewat field `decision_source`.
- `ACCEPTED` hanya via endpoint konfirmasi panitia (role submitter/admin, wajib catatan/bukti).
- Setiap transisi: validasi legal-transition + tulis audit log.

## Keamanan Crawler
`safe_fetch(url)`: parse → cek scheme/port → resolve (A/AAAA) → tolak jika ada IP non-publik → connect pada IP terpilih (Host header & SNI tetap domain) → batas ukuran/timeout → tiap redirect diulang dari awal (maks N). Playwright: `page.route("**/*")` memanggil validator yang sama; context tanpa izin/download; max concurrent pages; crawler berjalan sebagai worker terpisah (container, non-root, tanpa akses jaringan internal).

## Multi-user & Konkurensi
- Queue locking: `SELECT … FOR UPDATE SKIP LOCKED` + kolom `locked_by/locked_until` pada candidate review & submission item.
- Dedup: unique constraint pada `registrable_domain` / `normalized_host`; sumber berbeda hanya menambah baris `observation`.
- Sinkronisasi status: polling/SSE dari API; optimistic concurrency (`version`).

## Data Model Ringkas
`candidate`(id, host, registrable_domain, status, risk_score, version) · `observation`(candidate_id, source, method, ts, raw_ref, fetch_status) · `crawl_run` · `evidence`(candidate_id, kind, path/json, ts) · `infra_edge`(src, dst, type, ts, source) · `review`(candidate, user, decision, reason, ts) · `submission_batch`/`submission_item` · `audit_log` · `user`.

## Pembagian Frontend
Next.js: Dashboard metrics, Candidate list (filter/sort), Evidence viewer (screenshot, teks, redirect, DNS/TLS, graph), Review actions, Submission queue/export, Audit log.
