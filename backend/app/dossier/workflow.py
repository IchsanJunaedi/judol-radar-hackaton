"""Profil workflow dossier Hackathon 303 (klaster besar vs single seed vs PAY)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DossierWorkflowProfile:
    """Satu strategi build: apa yang dijalankan otomatis & urutan prioritas saat cap 20."""

    key: str
    title: str
    description: str
    auto_peers: bool
    auto_pay: bool
    auto_aduan: bool
    pack_to_cap: bool
    # Semakin kecil angka, semakin dulu dibuang jika total poin > cap
    drop_priority: tuple[str, ...]


# Urutan default buang (item terakhir dalam tuple = paling dilindungi setelah EVID_*)
_DROP_CLUSTER_FOCUS = (
    "LEGAL_CLAIM",
    "LEGAL_INCONSISTENT",
    "ADS_STORE",
    "ADS_AUDIT",
    "KLASTER_SIG1",
    "ADS_REDIRECT",
    "ADS_NETWORK",
    "LINK_ALT",
    "PAY_MAP",
    "KLASTER_DOSSIER",
    "PAY_VA",
    "PAY_EWALLET",
    "PAY_QRIS",
    "PAY_BANK",
    "KLASTER_SIG2",
    "KLASTER_3",
    "KLASTER_10",
    "ACT_TICKET",
    "ACT_ADUAN",
    "ACT_MULTIRAIL",
)

_DROP_PAY_FOCUS = (
    "LEGAL_CLAIM",
    "LEGAL_INCONSISTENT",
    "ADS_STORE",
    "KLASTER_SIG1",
    "ADS_REDIRECT",
    "LINK_ALT",
    "KLASTER_DOSSIER",
    "KLASTER_10",
    "KLASTER_3",
    "ADS_NETWORK",
    "ADS_AUDIT",
    "KLASTER_SIG2",
    "ACT_TICKET",
    "ACT_ADUAN",
    "ACT_MULTIRAIL",
    "PAY_MAP",
    "PAY_VA",
    "PAY_EWALLET",
    "PAY_QRIS",
    "PAY_BANK",
)

_DROP_SINGLE = (
    "KLASTER_SIG1",
    "KLASTER_SIG2",
    "KLASTER_3",
    "KLASTER_10",
    "KLASTER_DOSSIER",
    "LINK_ALT",
    "ADS_REDIRECT",
    "LEGAL_CLAIM",
    "ACT_TICKET",
    "ACT_ADUAN",
    "ACT_MULTIRAIL",
    "ADS_NETWORK",
    "PAY_VA",
    "PAY_EWALLET",
    "PAY_QRIS",
    "PAY_BANK",
)

WORKFLOW_PROFILES: dict[str, DossierWorkflowProfile] = {
    "cluster_max": DossierWorkflowProfile(
        key="cluster_max",
        title="Klaster besar + PAY (cap 20)",
        description=(
            "Auto 12 peer dari DB, OSINT+LINK_ALT+KLASTER_*+ADS+PAY (bisa di-skip pakai --no-pay). "
            "Pack otomatis sampai 20 poin dengan prioritas klaster."
        ),
        auto_peers=True,
        auto_pay=True,
        auto_aduan=False,
        pack_to_cap=True,
        drop_priority=_DROP_CLUSTER_FOCUS,
    ),
    "pay_rail": DossierWorkflowProfile(
        key="pay_rail",
        title="Rel pembayaran + klaster ringan",
        description="Peer DB + capture deposit (akun uji). Prioritas PAY_* di cap 20.",
        auto_peers=True,
        auto_pay=True,
        auto_aduan=False,
        pack_to_cap=True,
        drop_priority=_DROP_PAY_FOCUS,
    ),
    "single_seed": DossierWorkflowProfile(
        key="single_seed",
        title="Single seed (tanpa peer DB)",
        description="Hanya seed_domain; klaster minimal. Cocok domain satuan di /review.",
        auto_peers=False,
        auto_pay=True,
        auto_aduan=False,
        pack_to_cap=True,
        drop_priority=_DROP_SINGLE,
    ),
}


def resolve_workflow(name: str | None) -> DossierWorkflowProfile:
    key = (name or "pay_rail").strip().lower()
    return WORKFLOW_PROFILES.get(key, WORKFLOW_PROFILES["pay_rail"])

