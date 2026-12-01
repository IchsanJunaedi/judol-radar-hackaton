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
- [ ] docker-compose (ditunda — PostgreSQL lokal via Homebrew dipakai)
- [x] Dokumentasi: `README.md`

## Phase 2 — Discovery
- [ ] Interface `DiscoverySource` + registry + rate limiter + quota handling
- [ ] crt.sh adapter · OTX adapter (API key gratis) · URLhaus adapter
- [ ] Community submission + impor CSV/laporan publik
- [ ] Search adapter (bila API gratis tersedia)
- [ ] Test dengan fixture/mock + 1 smoke test live

## Phase 3 — Crawler
- [ ] `safe_fetch` SSRF + test lengkap (private IP, rebinding, redirect ke internal)
- [ ] HTTP crawler (retry, timeout, size cap) · robots.txt
- [ ] Parser/Link/Iframe extractor · Redirect tracker
- [ ] Playwright engine (limit resource, route guard) + screenshot
- [ ] Frontier + dedup crawl + depth limit
- [ ] Ad intelligence pasif

## Phase 4 — Infrastructure Intelligence
- [ ] DNS · RDAP · ASN · TLS/SAN · crt.sh subdomain
- [ ] `infra_edge` + NetworkX graph
- [ ] Expansion controller (depth/fan-out/budget/skip-list CDN & shared hosting)

## Phase 5 — Classification & Evidence
- [ ] Keyword/rules ID+EN (slot gacor, togel, deposit pulsa, dll.) + struktur halaman
- [ ] Deteksi FP (berita/edukasi/forum/review/penayang iklan)
- [ ] Risk score + alasan terstruktur · Evidence recorder

## Phase 6 — Human Verification
- [ ] Dashboard list/detail/evidence viewer · Approve/Reject(+alasan)/Investigate
- [ ] Review history + audit · locking

## Phase 7 — Submission
- [ ] Queue, batch (config), dedup, export, history, response tracking, konfirmasi panitia → ACCEPTED/REJECTED

## Phase 8 — Optimization
- [ ] Concurrency, monitoring, retry reliability, load test, Celery bila perlu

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
