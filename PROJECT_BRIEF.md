# JUDOL RADAR — Project Brief

Platform OSINT & web intelligence untuk menemukan, mengumpulkan, menganalisis, dan memverifikasi domain yang **diduga** terkait perjudian online (judol), dalam konteks hackathon Anti-Judol (waktu & kuota domain terbatas).

Fokus utama: **mesin penemuan domain baru yang efektif** (bukan sekadar dashboard/DNS blocker). Kualitas & kebaruan > jumlah mentah.

## 1. Kemampuan Sistem
1. Menemukan kandidat domain dari banyak sumber.
2. Crawling otomatis (HTTP + browser render).
3. Analisis konten & indikator judol.
4. Memetakan hubungan domain ↔ IP/ASN/NS/sertifikat.
5. Menemukan kandidat baru dari analisis infrastruktur (terbatas).
6. Mengumpulkan evidence per kandidat.
7. Human-in-the-loop untuk keputusan akhir.
8. Mengelola kandidat yang disetujui di submission queue.

## 2. Prinsip
- Open-source / gratis dulu; core tidak bergantung API berbayar; API gratis/berbayar opsional harus punya kuota & rate limit ketat.
- Semua data punya provenance (source, method, timestamp, raw ref, fetch status).
- Hasil pencarian bukan bukti. Risk score hanya prioritas investigasi.
- Jangan pernah menyatakan VALID/ACCEPTED tanpa konfirmasi resmi panitia.
- Tidak ada fitur tanpa manfaat nyata bagi tujuan utama.

## 3. Domain Discovery Engine (modular adapter)
Sumber: (1) search engine via API/akses sah, (2) public reports, (3) sumber publik Komdigi bila sah diakses, (4) threat intel (AlienVault OTX, URLhaus — sebagai threat-intel umum, BUKAN sumber khusus judol), (5) Certificate Transparency (crt.sh), (6) public links, (7) community submissions, (8) hasil crawl situs lain.
Catat: URL/domain, source, timestamp, discovery method, raw reference, status pengambilan.

## 4. Ad Intelligence Engine
Identifikasi elemen iklan, iframe, URL tujuan, redirect, landing page; bedakan iklan vs analytics/CDN/script pihak ketiga. **Pasif saja**: tanpa klik massal, tanpa click fraud, tanpa biaya bagi pengiklan. Situs penayang iklan ≠ operator judol; landing page dianalisis terpisah.

## 5. Web Crawler Engine (buat sendiri: Python, Playwright, httpx)
Komponen: HTTP Crawler, Playwright Engine, DOM Analyzer, HTML Parser, Iframe Analyzer, Redirect Tracker, Link Extractor, Screenshot Engine, Page Content Analyzer, Crawl Queue Manager, Retry/Timeout Manager.
Keamanan: SSRF protection, validasi IP hasil DNS, blokir localhost/private/link-local/internal, validasi ulang tiap redirect, batas kedalaman, timeout & batas ukuran respons, rate limit, batas resource browser, isolasi proses. Dilarang: eksploit, brute force, bypass auth, akses data privat.

## 6. Infrastructure Intelligence Engine
Periksa: DNS A/AAAA/CNAME/NS/MX, IP, RDAP, ASN, hosting, TLS cert & SAN, CT, subdomain publik, HTTP headers, redirect chain, outbound links.
Graph: Domain → IP → ASN → Nameserver → Certificate → Related Domain (NetworkX).
**Kesamaan infrastruktur = petunjuk investigasi, BUKAN kesimpulan kepemilikan atau status judol.** Ekspansi rekursif dibatasi (depth, fan-out, budget, shared-hosting/CDN skip-list).

## 7. Classification Engine
Rule-based + keyword + struktur halaman + konten + (opsional) AI gratis + risk scoring + deteksi false positive. Indikator: slot, togel, casino, betting, deposit/withdraw, bonus member, registrasi, promosi. Bedakan operator vs berita, edukasi, forum, review, situs penayang iklan, situs yang membahas tanpa mengoperasikan.

## 8. Evidence Collection
Per kandidat: URL, screenshot, title, extracted text, HTML relevan, redirect chain, DNS, IP info, TLS, discovery source, risk score, reasons, timestamp, analysis history. Dapat dilihat reviewer di dashboard.

## 9. Human Verification Dashboard
Per kandidat: domain, source, risk score, screenshot, evidence, relasi infrastruktur, reasons, discovery timestamp, status analisis. Aksi: Approve, Reject (wajib alasan), Investigate, View Evidence.
Status: `DISCOVERED, ANALYZED, EVIDENCE_READY, REVIEWED, SUBMITTED, PENDING, ACCEPTED, REJECTED`.
`ACCEPTED` hanya dari konfirmasi panitia — Approve hanya → `REVIEWED` (approved internal).

## 10. Submission Manager
Queue, dedup internal, batch, export, history, timestamp, response tracking, pending, accept/reject berdasarkan konfirmasi panitia. Config (bukan aturan permanen, verifikasi ke ketentuan resmi): `max_batch_size=20`, `batch_interval_seconds=3`. **Tanpa otomasi pengiriman form** untuk MVP; export + submit manual.

## 11. Multi-user
Dua operator bersamaan (reviewer & submission operator); crawler tetap jalan. Perlu: roles, audit log, review history, queue locking, duplicate protection, status sync.

## 12. Metrics
Total discovered, unique candidates, analyzed, evidence ready, awaiting review, approved internal, rejected, submitted, pending, accepted (konfirmasi panitia), rejection rate, internal duplicate rate, source yield, false positive rate. Acceptance rate **tidak** ditampilkan sebelum ada hasil resmi.

## 13. Stack Awal
Backend: Python, FastAPI, SQLAlchemy. Crawler: Playwright, httpx, BeautifulSoup, dnspython. Infra: RDAP, OpenSSL, crt.sh, NetworkX. DB: PostgreSQL. Queue: Redis + Celery. Frontend: Next.js, React, TypeScript. Deploy: Docker Compose. Target: MacBook Air M1 16 GB, jalan lokal dulu. Semua dependency dievaluasi (lisensi, biaya, kompatibilitas, resource).

## 14. Fase
1 Foundation → 2 Discovery → 3 Crawler → 4 Infra Intel → 5 Classification & Evidence → 6 Human Verification → 7 Submission → 8 Optimization.
Tiap fase: implementasi, unit test, integration test (jika relevan), hasil uji, dokumentasi, checklist. Jangan klaim fitur berfungsi sebelum diuji.
