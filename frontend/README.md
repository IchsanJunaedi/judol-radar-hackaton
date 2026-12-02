# JUDOL RADAR — Frontend (Next.js + React + TypeScript)

Frontend operator workbench untuk **JUDOL RADAR** yang terhubung ke backend FastAPI (`http://localhost:8000`) melalui Next.js API proxy rewrites.

## Menjalankan Aplikasi

Pastikan backend sudah aktif di `http://localhost:8000` (`docker compose up -d`), lalu jalankan:

```bash
cd frontend
npm install
npm run dev
```

Aplikasi berjalan di [http://localhost:3000](http://localhost:3000).

### Konfigurasi Proxy API (Bebas CORS)

`next.config.ts` otomatis mem-proxy `/api/:path*` → `${BACKEND_URL || "http://localhost:8000"}/api/:path*`.

Jika backend berjalan di host/port lain, atur variabel lingkungan `BACKEND_URL` sebelum menjalankan Next.js.

## Autentikasi & Role

Masukkan API Bearer Token (`jr_...`) pada layar login. Profil dan role dicek melalui `GET /api/users/me`:

- `admin`: Akses penuh ke semua halaman termasuk statistik job queue & manajemen pengguna.
- `reviewer`: Dashboard & Metrik, Discovery & Intake, Review & Evidence Viewer, dan Audit Log.
- `submitter`: Submission Queue & Export serta pencatatan konfirmasi resmi panitia.

## Halaman Utama

1. **Dashboard & Metrik (`/`)** — `GET /api/metrics`, `GET /api/jobs/stats`, `POST /api/jobs/requeue-failed`
2. **Discovery & Intake (`/discovery`)** — `GET /api/discovery/sources`, `POST /api/discovery/run`, `POST /api/discovery/import-report`, `POST /api/candidates`, `POST /api/candidates/import-csv`
3. **Review & Evidence Viewer (`/review`)** — `GET /api/candidates`, `GET /api/candidates/{id}/detail`, `GET /api/candidates/{id}/screenshot`, `POST /api/candidates/{id}/lock`, `POST /api/candidates/{id}/unlock`, `POST /api/candidates/{id}/review`
4. **Submission Queue & Export (`/submissions`)** — `GET /api/submissions/queue`, `POST /api/submissions/batches`, `GET /api/submissions/batches`, `GET /api/submissions/batches/{id}`, `GET /api/submissions/batches/{id}/export`, `POST /api/submissions/batches/{id}/pending`, `POST /api/submissions/items/{id}/confirm`
5. **Admin & Audit (`/admin`)** — `GET/POST /api/users`, `POST /api/users/{id}/revoke`, `POST /api/users/{id}/rotate-token`, `GET /api/audit`

## Prinsip Tampilan Domain

- Domain yang belum dikonfirmasi panitia selalu disebut **kandidat / diduga** (tidak pernah "valid" atau "terbukti judol").
- Tombol **Approve** reviewer hanya memindahkan status ke `REVIEWED` (persetujuan internal); status `ACCEPTED` hanya berasal dari pencatatan konfirmasi resmi panitia.
- **Acceptance Rate** hanya ditampilkan apabila sudah ada hasil resmi panitia (`official_results_available === true`).
