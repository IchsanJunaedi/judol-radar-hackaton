"""Poin & metadata item_code Hackathon 303 (shared builder + packer)."""

ITEM_POINTS: dict[str, tuple[int, str, str]] = {
    "EVID_BASIC": (1, "AUTO", "Domain aktif, screenshot ber-timestamp, ringkasan"),
    "EVID_ACTIVE": (1, "AUTO", "Header HTTP, DNS A/NS, RDAP, TLS, arsip publik"),
    "EVID_KEYWORD": (1, "AUTO", "Elemen judol terverifikasi di HTML mentah"),
    "EVID_FINGERPRINT": (1, "AUTO", "CDN/hosting, registrar, TLS, favicon mmh3, pelacak"),
    "LINK_ALT": (2, "AUTO", "Halaman link alternatif / mirror terdokumentasi"),
    "KLASTER_SIG1": (1, "AUTO", "Satu sinyal klaster (favicon/tracker/tautan langsung)"),
    "KLASTER_SIG2": (2, "AUTO", ">=2 sinyal dari >=2 kelas independen"),
    "KLASTER_3": (3, "AUTO", ">=3 domain dengan >=2 kelas sinyal independen"),
    "KLASTER_10": (3, "AUTO", ">=10 domain terverifikasi lintas kelas sinyal"),
    "KLASTER_DOSSIER": (3, "SEMI", "Timeline rotasi domain RDAP, peta sinyal klaster, arsip"),
    "PAY_BANK": (4, "SEMI", "Rekening bank deposit terpampang publik"),
    "PAY_EWALLET": (4, "SEMI", "E-wallet deposit terpampang publik"),
    "PAY_QRIS": (4, "SEMI", "QRIS merchant / NMID terpampang publik"),
    "PAY_VA": (4, "AUTO", "Prefix VA menandakan payment gateway"),
    "PAY_MAP": (4, "SEMI", "Peta pembayaran lengkap"),
    "ADS_NETWORK": (3, "AUTO", "Tracker iklan (GA/GTM/AdSense/Meta Pixel) teridentifikasi"),
    "ADS_REDIRECT": (3, "AUTO", "Rantai redirect iklan/afiliasi terdokumentasi (>=3 hop)"),
    "ADS_AUDIT": (3, "AUTO", "Audit pelacak: GA, GTM, AdSense/Pixel, affiliate"),
    "ADS_STORE": (3, "AUTO", "APK atau Play Store listing teridentifikasi"),
    "LEGAL_CLAIM": (2, "AUTO", "Klaim lisensi/regulator/badge 18+ terdokumentasi"),
    "LEGAL_INCONSISTENT": (3, "SEMI", "Inkonsistensi klaim legal terbukti"),
    "ACT_TICKET": (3, "SEMI", "Laporan abuse terkirim dengan nomor tiket resmi"),
    "ACT_ADUAN": (3, "SEMI", "Aduan Komdigi/aduankonten terkirim dengan nomor aduan"),
    "ACT_ACK": (4, "SEMI", "Abuse desk membalas resmi (ref_id balasan)"),
    "ACT_AD": (5, "JURI", "Iklan dicabut, app di-remove, atau PG suspend"),
    "ACT_NXDOMAIN": (5, "AUTO", "Domain NXDOMAIN/5xx permanen setelah tindakan"),
    "ACT_BLOCK": (5, "AUTO", "Blokir terverifikasi dari jejaring Indonesia"),
    "ACT_MULTIRAIL": (5, "SEMI", "Laporan abuse ke >=2 jalur resmi dengan ref ID"),
    "ACT_FULL": (5, "JURI", "Klaster >=10 + payment rail + >=2 takedown + dossier reproducible"),
}

POINTS_CAP_PER_CLUSTER = 20

