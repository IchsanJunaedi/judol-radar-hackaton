# CLAUDE.md — Aturan Permanen JUDOL RADAR

Baca `PROJECT_BRIEF.md`, `ARCHITECTURE.md`, `IMPLEMENTATION_PLAN.md` sebelum bekerja.

## Aturan Kerja
- Kerjakan per fase & per modul kecil. Jangan implementasi semuanya sekaligus.
- Tidak boleh mengklaim fitur berfungsi tanpa test yang benar-benar dijalankan; laporkan output test apa adanya (termasuk yang gagal).
- Keputusan arsitektur yang ambigu: jelaskan trade-off + rekomendasi sebelum implementasi.
- Update checklist di `IMPLEMENTATION_PLAN.md` hanya setelah test lolos.

## Aturan Domain (tidak boleh dilanggar)
1. `ACCEPTED` hanya via aksi eksplisit "catat konfirmasi panitia" — tidak pernah otomatis dari Approve. Approve → `REVIEWED`.
2. Jangan pakai kata "valid/terbukti judol" di UI/log; gunakan "kandidat", "diduga".
3. Risk score = prioritas, bukan bukti. Kesamaan IP/ASN/NS/cert = lead, bukan kesimpulan.
4. URLhaus/OTX = threat intel umum, bukan sumber khusus judol; confidence rendah untuk judol.
5. Setiap record discovery wajib provenance (source, method, timestamp, raw_ref, fetch_status).
6. Batas batch (20) dan jeda (3 dtk) lewat konfigurasi, bukan hardcode; tandai "belum diverifikasi".
7. Tidak ada otomasi pengiriman form kompetisi. MVP = export + manual.
8. Tidak ada klik iklan otomatis; ad analysis pasif.
9. Core sistem tidak bergantung pada API berbayar; API berbayar opsional (mis. `TWITTERAPI_IO_KEY`) hanya diaktifkan lewat `.env` dengan rate limiter & kuota harian ketat (tidak masuk rotasi otomatis).

## Aturan Keamanan Crawler
- Semua fetch melalui `safe_fetch` (SSRF guard): resolve DNS → validasi semua IP (blok loopback, private, link-local, multicast, reserved, metadata 169.254.169.254, IPv6 setara) → connect ke IP tervalidasi (cegah DNS rebinding) → validasi ulang tiap redirect.
- Batasi: scheme http/https, port 80/443 (default), depth, ukuran respons, timeout, redirect count, rate per host.
- Playwright: context terisolasi, tanpa download/permission, route interception yang menerapkan guard yang sama, batas halaman bersamaan, proses terpisah.
- Hormati robots.txt secara default (konfigurasi), User-Agent jelas.
- Dilarang eksploit, brute force, bypass auth, akses data privat.

## Konvensi Kode
- Python 3.12 (hindari 3.14 untuk dependency native), type hints, `ruff` + `pytest`.
- Source adapter mengimplementasikan interface `DiscoverySource`; tambah sumber = tambah file, tanpa ubah core.
- Normalisasi domain tunggal di `core/normalize.py` (IDNA/punycode, lowercase, strip www bila sesuai, registrable domain via PSL).
- Semua perubahan status lewat state machine terpusat + audit log.
- Secret hanya di `.env` (tidak di-commit).
- Test: unit untuk logika murni; integration dengan DB uji; jaringan eksternal di-mock pada CI.
