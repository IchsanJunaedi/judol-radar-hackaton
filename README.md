# JUDOL RADAR

Lihat `PROJECT_BRIEF.md`, `ARCHITECTURE.md`, `IMPLEMENTATION_PLAN.md`, `CLAUDE.md`.

## Menjalankan lokal (backend)
Prasyarat: PostgreSQL 16 berjalan, `uv` terpasang (Python 3.12 dikelola uv, tidak menyentuh Python sistem).

```bash
cp .env.example .env            # isi API key (jangan di-commit)
createdb judol_radar && createdb judol_radar_test
cd backend
uv sync
uv run alembic upgrade head
uv run python -m app.cli create-admin <nama>   # token tampil sekali
uv run uvicorn app.main:app --reload           # http://localhost:8000/docs & /dashboard
uv run python -m app.cli run-worker            # jalankan worker analisis di terminal terpisah
uv run pytest --ignore=tests/test_discovery_live_smoke.py  # test memakai DB judol_radar_test
```

## Menjalankan via Docker Compose
Prasyarat: Docker Desktop berjalan.

```bash
cp .env.example .env            # isi API key jika ada
docker compose up -d --build    # menjalankan PostgreSQL, migrasi Alembic, API (:8000), dan worker
docker compose exec api uv run --no-sync python -m app.cli create-admin <nama>
```

## Auth
`Authorization: Bearer jr_...`. Role: `admin` (penuh), `reviewer` (intake, lihat, review), `submitter` (hanya kandidat yang disetujui internal). Admin mengelola user lewat `/api/users` (create, revoke, rotate-token).

## Keputusan & catatan Phase 1
- Dedup key = host kanonis (`www.` dibuang); subdomain berbeda = kandidat berbeda; `registrable_domain` disimpan untuk pengelompokan.
- IP literal, localhost, host tanpa public suffix ditolak.
- Token berentropi 256-bit → SHA-256 (bukan KDF lambat). Belum ada rate-limit login/brute-force guard (TODO Phase 8).
- Queue: lease 300 dtk, retry backoff eksponensial, job dengan lease habis diambil ulang.
- Approve belum diimplementasikan (Phase 6); state machine sudah menolak ACCEPTED tanpa konfirmasi panitia.
- Test DB di-`drop_all/create_all` tiap sesi (dijaga: URL harus berakhiran `_test`); skema dev memakai Alembic.

## Keputusan & catatan Phase 2 (Discovery)
- Semua adapter mengimplementasikan `DiscoverySource` (`app/discovery/base.py`) dan dikelola lewat `SourceRegistry` dengan token-bucket rate limiter + pelacak kuota harian/cooldown HTTP 429 (`app/discovery/rate_limit.py`, `app/discovery/registry.py`).
- Adapter bawaan (`app/discovery/sources/`): `crtsh` (tanpa API key), `otx` (`OTX_API_KEY`), `urlhaus` (`ABUSE_CH_AUTH_KEY`), serta search API resmi opsional `brave_search` (`BRAVE_SEARCH_API_KEY`) dan `google_cse` (`GOOGLE_CSE_API_KEY` + `GOOGLE_CSE_CX`). Tidak ada scraping SERP.
- OTX dan URLhaus diberi `confidence = low_general_threat_intel` (threat intel umum, bukan sumber khusus judol).
- Endpoint baru: `GET /api/discovery/sources`, `POST /api/discovery/run`, `POST /api/discovery/import-report` (CSV/TXT/JSON termasuk defang), dan `POST /api/community/submit` (akses `reviewer`/`admin`).
- Menjalankan test discovery:
  - Unit & fixture/mock (tanpa DB/jaringan): `uv run pytest tests/test_discovery_core.py tests/test_discovery_adapters.py tests/test_discovery_reports.py`
  - Live smoke test (`crt.sh`): `uv run pytest -m live tests/test_discovery_live_smoke.py`
  - Integration test dengan PostgreSQL uji: `uv run pytest tests/test_discovery_integration.py`

## Keputusan & catatan Phase 3 (Crawler & Passive Ad Intelligence)
- `safe_fetch` (`app/crawler/safe_fetch.py`): validasi scheme (`http`/`https`), port (`80`/`443`), resolve DNS A/AAAA lalu tolak jika ada satu pun IP non-publik (loopback, private, link-local, metadata `169.254.169.254`, CGNAT, multicast, reserved, IPv6/IPv4-mapped/6to4/Teredo), konek ke IP tervalidasi (pinned IP + `Host` header + `sni_hostname`) untuk cegah DNS rebinding, validasi ulang di tiap hop redirect, dan streaming size cap (`crawler_max_response_bytes`).
- `RobotsChecker` + `HttpCrawler` (`app/crawler/robots.py`, `app/crawler/http_crawler.py`): hormati `robots.txt` via `safe_fetch` (konfigurasi), rate limit per host, retry dengan exponential backoff hanya untuk error sementara.
- Parser/Redirect/Frontier (`app/crawler/parser.py`, `redirect.py`, `frontier.py`): ekstraksi teks, link, iframe, script, form, sinyal meta-refresh & JS redirect pasif, pelacakan perpindahan registrable domain, dan frontier BFS berbatas depth/total/per-host.
- `PlaywrightEngine` (`app/crawler/playwright_engine.py`): context terisolasi (`accept_downloads=False`, `permissions=[]`), `page.route("**/*")` memakai validator SSRF yang sama + blokir `media`/`font`, `Semaphore` batas halaman bersamaan, dan screenshot PNG ke `data/screenshots/`.
- `app/ads/analyzer.py`: analisis iklan **pasif saja** (tanpa klik otomatis); membedakan ad network vs analytics vs CDN vs landing-page lead eksternal serta menandai situs penayang iklan terpisah dari operator judol.
- Instalasi browser Playwright: `uv run playwright install chromium`.
- Menjalankan test Phase 3: `uv run pytest tests/test_safe_fetch.py tests/test_http_crawler.py tests/test_parser_frontier_ads.py tests/test_playwright_engine.py`

## Keputusan & catatan Phase 4 (Infrastructure Intelligence)
- Kolektor (`app/infra/`): `dns_collector.py` (`dnspython`: A/AAAA/CNAME/NS/MX + filter IP publik), `asn_collector.py` (Team Cymru DNS gratis, tolak IP non-publik), `rdap_collector.py` (RDAP via `safe_fetch`), `tls_collector.py` (pinned public IP + SNI + SHA-256 fingerprint + SANs), dan `subdomains.py` (gabungan `crt.sh` + TLS SAN).
- `InfraEdge` (`app/db/models.py` + migrasi Alembic `a1b2c3d4e5f6_add_infra_edge.py`) dan `InfraGraph` (`app/infra/graph.py`) berbasis `networkx.DiGraph` in-memory; setiap lead relasi selalu membawa catatan bahwa kesamaan infrastruktur = petunjuk investigasi, bukan kesimpulan kepemilikan/status judol.
- `ExpansionController` (`app/infra/expansion.py`): membatasi ekspansi BFS dengan `max_depth`, `max_fanout`, `budget`, serta skip-list ASN CDN/cloud besar (Cloudflare, Fastly, Akamai, AWS, Google, Azure, dll.), nameserver DNS bersama, dan sertifikat multi-tenant (`max_cert_san_fanout`).
- Menjalankan test Phase 4: `uv run pytest tests/test_infra_collectors.py tests/test_infra_graph_expansion.py`

## Keputusan & catatan Phase 5 (Classification & Evidence)
- `app/classify/` (`rules.py`, `fp_detector.py`, `scorer.py`): indikator ID+EN (slot gacor, togel, deposit pulsa/QRIS/e-wallet, online casino, sportsbook, dll.) + sinyal struktur halaman (form registrasi/bank/deposit, tautan CTA aksi, rantai redirect).
- Deteksi false positive (`fp_detector.py`) menurunkan skor secara terstruktur untuk 5 kategori non-operator: berita/media, edukasi/pemerintah (`.go.id`/`.ac.id`/`.edu`), forum diskusi, ulasan/riset keamanan, serta situs penayang iklan (berbeda dari operator).
- Risk score (0–100) hanya untuk prioritas investigasi (`low`/`medium`/`high`) dan tidak pernah menyebut "valid"/"terbukti judol".
- `EvidenceRecorder` (`app/evidence/recorder.py`) + tabel `crawl_runs` & `evidence` (migrasi `b2c3d4e5f6a7_add_crawl_run_and_evidence.py`): menyimpan `bundle.json`, `extracted_text.txt`, `relevant.html`, dan salinan screenshot ber-SHA-256, serta mentransisikan status kandidat lewat state machine (`DISCOVERED → ANALYZED → EVIDENCE_READY`) + audit log.
- Menjalankan test Phase 5: `uv run pytest tests/test_classify_and_evidence.py`

## Keputusan & catatan Phase 6 (Human Verification)
- `app/review/service.py` + tabel `reviews` & kolom lock/decision pada `candidates` (migrasi `c3d4e5f6a7b8_add_review_and_locks.py`):
  - Locking multi-reviewer (`locked_by_user_id`/`locked_until`, override khusus `admin`), optimistic concurrency (`expected_version`).
  - Aksi verifikasi: `approve` hanya transisi `EVIDENCE_READY → REVIEWED` (tidak pernah `ACCEPTED`), `reject` wajib alasan (`decision_source="reviewer"`), `investigate` menandai `needs_investigation=True`. Semua aksi tercatat di `reviews` dan `audit_log`.
  - Endpoint Phase 6 (`reviewer`/`admin`): `GET /api/candidates/{cid}/detail`, `GET /api/candidates/{cid}/screenshot` (path traversal guard), `GET /api/candidates/{cid}/reviews`, `POST /api/candidates/{cid}/lock`, `POST /api/candidates/{cid}/unlock`, `POST /api/candidates/{cid}/review`, `GET /api/metrics` (menyembunyikan `acceptance_rate` sebelum ada hasil resmi panitia), `GET /api/audit`, plus filter/sort pada `GET /api/candidates`.
  - Dashboard UI ringan tanpa dependency Node disajikan di `GET /dashboard` (`app/dashboard/index.html`) memakai REST API yang sama (siap ditambah/diganti Next.js saat Node tersedia).
- Menjalankan test Phase 6: `uv run pytest tests/test_review_and_dashboard.py`

## Keputusan & catatan Phase 7 (Submission)
- `app/submission/service.py` + tabel `submission_batches` & `submission_items` (migrasi `d4e5f6a7b8c9_add_submission_tables.py`, unique constraint pada `candidate_id` untuk dedup internal submission).
- Batas `submission_max_batch_size` (default 20) & `submission_batch_interval_seconds` (default 3 dtk) dibaca dari konfigurasi dan secara eksplisit ditandai belum diverifikasi ke ketentuan resmi panitia (`limits_verified=False`).
- MVP = export CSV/TXT manual (`GET /api/submissions/batches/{id}/export?fmt=csv|txt`), tanpa otomasi pengiriman form kompetisi.
- Konfirmasi panitia (`POST /api/submissions/items/{id}/confirm`, khusus role `submitter`/`admin`, wajib `evidence_note`) adalah satu-satunya jalur sah ke `ACCEPTED` atau `REJECTED` dengan `decision_source="committee"`.
- Menjalankan test Phase 7: `uv run pytest tests/test_submission.py`

## Keputusan & catatan Phase 8 (Optimization)
- Worker pool paralel (`app/workers/runner.py`) memakai PostgreSQL `SKIP LOCKED` (`python -m app.cli run-worker [N]`), tanpa menambah beban RAM Redis/Celery pada target lokal M1 16 GB.
- Retry reliability: `RetryPolicy` (exponential backoff berbatas + jitter), pembedaan `RetryableJobError` vs `PermanentJobError`, serta dead-letter replay `jobs.requeue_failed` (`POST /api/jobs/requeue-failed`, khusus admin).
- Monitoring & keamanan auth (`app/core/monitoring.py`): middleware pencatat latency p50/p95 & error rate (`GET /api/monitoring/runtime`, khusus admin), serta `AuthRateLimiter` brute-force guard (HTTP 429 + `Retry-After` setelah batas percobaan gagal) yang melengkapi TODO Phase 1.
- Pipeline E2E (`run_analysis_pipeline`) menghubungkan Phase 3 → 4 → 5 secara terpadu.
- Menjalankan test Phase 8: `uv run pytest tests/test_optimization_and_load.py`
