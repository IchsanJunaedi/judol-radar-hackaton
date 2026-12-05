"""Identitas akun uji tim (satu kredensial untuk semua capture PAY)."""

from __future__ import annotations

from dataclasses import dataclass

from app.core.config import Settings, get_settings


@dataclass
class DummyIdentity:
    username: str
    password: str
    email: str
    phone: str
    full_name: str


def get_team_test_identity(settings: Settings | None = None) -> DummyIdentity:
    st = settings or get_settings()
    user = st.hackathon_test_username.strip()
    phone = st.hackathon_test_phone.strip()
    pwd = st.hackathon_test_password.get_secret_value()
    email = st.hackathon_test_email.strip() or f"{user}@mailinator.com"
    name = st.hackathon_test_full_name.strip() or "Uji Hackathon 303"
    return DummyIdentity(
        username=user,
        password=pwd,
        email=email,
        phone=phone,
        full_name=name,
    )
