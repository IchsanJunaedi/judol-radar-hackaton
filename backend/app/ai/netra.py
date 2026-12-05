"""Klien Netra (OpenAI-compatible) untuk ringkasan & catatan penutup dossier."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import Settings, get_settings


@dataclass
class NetraResult:
    ok: bool
    content: str = ""
    model: str = ""
    ai_used_label: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0


class NetraClient:
    def __init__(self, settings: Settings | None = None) -> None:
        self._st = settings or get_settings()

    @property
    def is_configured(self) -> bool:
        return bool(self._st.netra_api_key.get_secret_value().strip())

    def _chat(self, system: str, user: str, *, max_tokens: int = 900) -> NetraResult:
        if not self.is_configured:
            return NetraResult(ok=False)
        base = self._st.netra_base_url.rstrip("/")
        model = self._st.netra_model
        headers = {
            "Authorization": f"Bearer {self._st.netra_api_key.get_secret_value().strip()}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": max_tokens,
            "temperature": 0.2,
        }
        try:
            with httpx.Client(timeout=45.0) as client:
                r = client.post(f"{base}/chat/completions", headers=headers, json=payload)
                r.raise_for_status()
                data = r.json()
            choice = (data.get("choices") or [{}])[0]
            content = (choice.get("message") or {}).get("content") or ""
            usage = data.get("usage") or {}
            label = f"{model} via api.netra.sh"
            return NetraResult(
                ok=bool(content.strip()),
                content=content.strip(),
                model=model,
                ai_used_label=label,
                prompt_tokens=int(usage.get("prompt_tokens") or 0),
                completion_tokens=int(usage.get("completion_tokens") or 0),
            )
        except Exception:
            return NetraResult(ok=False)

    def summarize_dossier(self, compact_ev: dict[str, Any]) -> NetraResult:
        system = (
            "Kamu menyusun ringkasan faktual dossier Hackathon 303 (judol). "
            "Hanya fakta dari JSON; tidak mengarang bukti atau PAY yang tidak ada. Bahasa Indonesia."
        )
        user = "Data bukti:\n" + json.dumps(compact_ev, ensure_ascii=False)
        return self._chat(system, user, max_tokens=700)

    def closing_note(
        self,
        *,
        seed_domain: str,
        claim_codes: list[str],
        payment_map: dict | None,
        act_present: bool,
    ) -> NetraResult:
        system = (
            "Tulis 2–4 kalimat catatan penutup integritas dossier (Bahasa Indonesia): "
            "apa yang diambil pasif, apa yang tidak diklaim, tanpa mengarang."
        )
        user = json.dumps(
            {
                "seed_domain": seed_domain,
                "item_codes": claim_codes,
                "payment_map": payment_map,
                "act_claimed": act_present,
            },
            ensure_ascii=False,
        )
        return self._chat(system, user, max_tokens=350)
