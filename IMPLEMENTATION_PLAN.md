# IMPLEMENTATION PLAN

Centang hanya setelah test lolos dijalankan.

## MVP Scope (disederhanakan)
| Spec | Keputusan MVP |
|---|---|
| Celery + Redis | Tunda; awal pakai worker async + tabel job di PostgreSQL (`SKIP LOCKED`). Tambah Celery di Phase 8 bila perlu. |
| Auth multi-user | Login sederhana (token), 3 role; tanpa OAuth. |
| Search engine | Hanya jika ada API gratis berkuota jelas; scraping SERP tanpa izin ditolak. Mulai dari adapter lain. |
| Komdigi | Hanya jika ada sumber publik yang sah; kalau tidak, input manual/impor CSV. |
| AI classifier | Opsional, ditunda; rule-based dulu. |
| Graph | NetworkX in-memory dari tabel `infra_edge`; tanpa graph DB. |
| Subdomain leads | Dari crt.sh & SAN saja. |
| Submission | Export CSV/TXT per batch ≤ config; submit manual. |
| Ad intelligence | Pasif, dari DOM/iframe/redirect hasil crawl yang sama. |

## Phase 1 — Foundation (backend selesai; 65 test lolos)
- [x] Struktur proyek, `uv` + Python 3.12 (pinned, terisolasi), ruff, pytest
- [x] Config via `.env` (secret = `SecretStr`, `.env` di-gitignore; batas batch/jeda sebagai setting)
- [x] Normalisasi URL/domain (IDNA, PSL offline, defang) + unit test
- [x] Model DB + Alembic migration awal (users, candidates, observations, audit_log, jobs)
- [x] Auth: token individual, hash SHA-256, tampil sekali, create/revoke/rotate, RBAC 3 role, audit
- [x] Intake: dedup atomik (`ON CONFLICT`), provenance, CSV import, job analisis — test termasuk race 8 thread
- [x] State machine status (ACCEPTED terkunci tanpa konfirmasi panitia)
- [x] Job queue PostgreSQL `SKIP LOCKED` (priority, retry+backoff, lease reclaim, dedup_key) — test 6 worker paralel
- [x] FastAPI: health, users, candidates (intake/list/detail/csv), stats, jobs/stats
- [ ] Frontend Next.js skeleton (ditunda — tidak dalam prioritas Phase 1 yang ditetapkan)
- [x] docker-compose (`docker-compose.yml` + `backend/Dockerfile`: PostgreSQL 16, migrate, API, worker non-root; config tervalidasi via `docker compose config`)
- [x] Dokumentasi: `README.md`

## Phase 2 — Discovery (selesai; 21 unit/mock test + 1 live smoke test crt.sh lolos; DB integration test menunggu PostgreSQL lokal)
- [x] Interface `DiscoverySource` + registry + rate limiter + quota handling
- [x] crt.sh adapter · OTX adapter (API key gratis) · URLhaus adapter
- [x] Community submission + impor CSV/laporan publik
- [x] Search adapter (bila API gratis tersedia)
- [x] Test dengan fixture/mock + 1 smoke test live

## Phase 3 — Crawler (selesai; 63 test lolos termasuk Chromium Playwright nyata)
- [x] `safe_fetch` SSRF + test lengkap (private IP, rebinding, redirect ke internal)
- [x] HTTP crawler (retry, timeout, size cap) · robots.txt
- [x] Parser/Link/Iframe extractor · Redirect tracker
- [x] Playwright engine (limit resource, route guard) + screenshot
- [x] Frontier + dedup crawl + depth limit
- [x] Ad intelligence pasif

## Phase 4 — Infrastructure Intelligence (selesai; 8 unit/mock test lolos; migrasi `infra_edge` siap)
- [x] DNS · RDAP · ASN · TLS/SAN · crt.sh subdomain
- [x] `infra_edge` + NetworkX graph
- [x] Expansion controller (depth/fan-out/budget/skip-list CDN & shared hosting)

## Phase 5 — Classification & Evidence (selesai; 4 unit/mock test lolos; migrasi `crawl_runs`/`evidence` siap)
- [x] Keyword/rules ID+EN (slot gacor, togel, deposit pulsa, dll.) + struktur halaman
- [x] Deteksi FP (berita/edukasi/forum/review/penayang iklan)
- [x] Risk score + alasan terstruktur · Evidence recorder

## Phase 6 — Human Verification (selesai; 5 test lolos termasuk render `/dashboard` di Chromium Playwright; migrasi `reviews` siap)
- [x] Dashboard list/detail/evidence viewer · Approve/Reject(+alasan)/Investigate
- [x] Review history + audit · locking

## Phase 7 — Submission (selesai; 4 unit/API test lolos; migrasi `submission_batches`/`submission_items` siap)
- [x] Queue, batch (config), dedup, export, history, response tracking, konfirmasi panitia → ACCEPTED/REJECTED

## Phase 8 — Optimization (selesai; 6 test concurrency/retry/monitoring/E2E/load lolos; total 145 offline test + 1 live smoke test lolos)
- [x] Concurrency, monitoring, retry reliability, load test (worker pool PostgreSQL `SKIP LOCKED`, Celery tidak diperlukan untuk beban MVP M1 16GB)

## Risiko Teknis
| Risiko | Mitigasi |
|---|---|
| Python 3.14 terpasang → wheel native/Playwright mungkin belum siap | Pakai Python 3.12 via `uv`/pyenv |
| Redis belum terpasang | Container via Docker; atau tunda Celery |
| SSRF/DNS rebinding | Connect ke IP tervalidasi, uji eksplisit |
| Situs judol sering ganti domain, anti-bot, geoblocking Indonesia | Rate rendah, retry, catat fetch_status; tidak bypass |
| Konten berbahaya (malware/phishing) saat render | Isolasi container, tanpa download, tanpa izin |
| Kuota API gratis kecil (OTX, dll.) | Rate limiter, cache, graceful degradation |
| Scraping SERP melanggar ToS | Hanya API sah |
| False positive (berita/review) | Rules FP + human review |
| Beban M1 16GB: Playwright + Postgres + Next | Batasi 2–3 browser page bersamaan |
| Aturan kompetisi berubah | Semua batas via config |

## Dependency berpotensi berbayar/berbatas
- Search API (Google CSE ~100 query/hari gratis; Bing API sudah dihentikan; Brave/SerpAPI berbayar/kuota kecil) → opsional.
- AlienVault OTX: gratis, perlu API key, ada rate limit.
- URLhaus (abuse.ch): gratis, kini perlu Auth-Key gratis.
- crt.sh: gratis, tanpa SLA, sering lambat/timeout.
- RDAP: gratis, rate limit per registry. ASN: Team Cymru DNS / RIPEstat gratis.
- Komdigi: tidak ada API resmi yang diketahui; jangan scrape tanpa kepastian.
- Lisensi: FastAPI/SQLAlchemy/httpx/BS4/NetworkX/Next (MIT/BSD), Playwright (Apache-2.0), dnspython (ISC), PostgreSQL (PostgreSQL License), Redis ≥7.4 (RSALv2/SSPL — pertimbangkan Valkey/BSD).
