# Workflow dossier (template operasional)

Satu perintah: `uv run python -m app.cli build-dossier <seed_domain> [--workflow ...]`

## 1. `cluster_max` — klaster besar, cap 20 tanpa PAY/ACT

**Kapan:** seed punya banyak peer di DB (mis. `dragon222slot*`), target cap 20 cepat.

```bash
uv run python -m app.cli build-dossier dragon222slot28.com --workflow cluster_max
```

- Auto 12 peer dari `judol_db`
- PAY & aduan **tidak** dijalankan
- Pack klaim otomatis → maks 20 poin; section ACT tidak muncul tanpa tiket

**Target klaim tipikal:** EVID_*, LINK_ALT, KLASTER_SIG2/3/10/DOSSIER, ADS_NETWORK

## 2. `pay_rail` — default (peer + capture deposit)

**Kapan:** situs login/deposit stabil (mis. harta138).

```bash
uv run python -m app.cli build-dossier harta138naga.com --workflow pay_rail
```

- Peer DB + PAY otomatis (akun uji tim di `.env`)
- Pack memprioritaskan PAY_* jika ada bukti

## 3. `single_seed` — satu domain saja

**Kapan:** domain di /review tanpa keluarga di DB.

```bash
uv run python -m app.cli build-dossier contoh-domain.com --workflow single_seed
```

- **Tanpa** auto-peer
- Fokus EVID_* + PAY (jika bisa) + ADS/LEGAL

## ACT / aduan (manual, opsional)

Tidak di-auto-generate. Setelah ada `ref_id`:

```bash
uv run python -m app.cli capture-aduan --domain <seed> --email brotherhome15@gmail.com
uv run python -m app.cli build-dossier <seed> --abuse-tickets data/evidence/aduan_capture/<seed>/aduan_evidence.json
```

## Identitas tim (.env)

```env
HACKATHON_TEAM_NAME=gpt tolong berikan nama tim yang niche
HACKATHON_SUBMISSION_CONTACT=brotherhome15@gmail.com
```

