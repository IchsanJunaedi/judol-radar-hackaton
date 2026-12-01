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
uv run uvicorn app.main:app --reload           # http://localhost:8000/docs
uv run pytest                                  # test memakai DB judol_radar_test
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
