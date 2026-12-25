"""Globale Einstellungen aus Umgebungsvariablen (.env)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _int(name: str, default: int) -> int:
    value = _env(name)
    return int(value) if value else default


def _float(name: str, default: float) -> float:
    value = _env(name).replace(",", ".")
    try:
        return min(1.0, max(0.0, float(value))) if value else default
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    """Alle Einstellungen des Servers. Werte kommen aus der Umgebung."""

    public_host: str = field(default_factory=lambda: _env("INLAY_PUBLIC_HOST"))
    stream_token: str = field(default_factory=lambda: _env("INLAY_STREAM_TOKEN"))
    admin_token: str = field(default_factory=lambda: _env("INLAY_ADMIN_TOKEN"))
    tenants_dir: Path = field(
        default_factory=lambda: Path(_env("INLAY_TENANTS_DIR", "tenants"))
    )
    data_dir: Path = field(default_factory=lambda: Path(_env("INLAY_DATA_DIR", "data")))
    retention_days: int = field(default_factory=lambda: _int("INLAY_RETENTION_DAYS", 30))
    max_call_minutes: int = field(default_factory=lambda: _int("INLAY_MAX_CALL_MINUTES", 15))

    telnyx_api_key: str = field(default_factory=lambda: _env("TELNYX_API_KEY"))
    telnyx_public_key: str = field(default_factory=lambda: _env("TELNYX_PUBLIC_KEY"))

    stt_provider: str = field(default_factory=lambda: _env("STT_PROVIDER", "soniox").lower())
    soniox_api_key: str = field(default_factory=lambda: _env("SONIOX_API_KEY"))
    deepgram_api_key: str = field(default_factory=lambda: _env("DEEPGRAM_API_KEY"))

    anthropic_api_key: str = field(default_factory=lambda: _env("ANTHROPIC_API_KEY"))
    anthropic_model: str = field(
        default_factory=lambda: _env("ANTHROPIC_MODEL", "claude-haiku-5-5")
    )

    elevenlabs_api_key: str = field(default_factory=lambda: _env("ELEVENLABS_API_KEY"))
    elevenlabs_voice_id: str = field(default_factory=lambda: _env("ELEVENLABS_VOICE_ID"))
    elevenlabs_model: str = field(
        default_factory=lambda: _env("ELEVENLABS_MODEL", "eleven_v4_turbo")
    )
    # Niedrigere Stabilität = lebendiger, mehr Betonung (ElevenLabs empfiehlt 0,3 bis 0,5
    # für Gespräche). Höher = gleichmäßiger, aber eher monoton.
    elevenlabs_stability: float = field(
        default_factory=lambda: _float("ELEVENLABS_STABILITY", 0.4))
    elevenlabs_similarity: float = field(
        default_factory=lambda: _float("ELEVENLABS_SIMILARITY", 0.75))

    google_service_account_file: str = field(
        default_factory=lambda: _env("GOOGLE_SERVICE_ACCOUNT_FILE")
    )
    idle_seconds: int = field(default_factory=lambda: _int("INLAY_IDLE_SECONDS", 8))

    smtp_host: str = field(default_factory=lambda: _env("SMTP_HOST"))
    smtp_port: int = field(default_factory=lambda: _int("SMTP_PORT", 587))
    smtp_user: str = field(default_factory=lambda: _env("SMTP_USER"))
    smtp_password: str = field(default_factory=lambda: _env("SMTP_PASSWORD"))
    smtp_from: str = field(default_factory=lambda: _env("SMTP_FROM"))

    def missing_for_calls(self) -> list[str]:
        """Namen der Variablen, ohne die keine echten Anrufe möglich sind."""
        required = {
            "INLAY_PUBLIC_HOST": self.public_host,
            "INLAY_STREAM_TOKEN": self.stream_token,
            "TELNYX_API_KEY": self.telnyx_api_key,
            "ANTHROPIC_API_KEY": self.anthropic_api_key,
            "ELEVENLABS_API_KEY": self.elevenlabs_api_key,
            "ELEVENLABS_VOICE_ID": self.elevenlabs_voice_id,
        }
        if self.stt_provider == "deepgram":
            required["DEEPGRAM_API_KEY"] = self.deepgram_api_key
        else:
            required["SONIOX_API_KEY"] = self.soniox_api_key
        return [name for name, value in required.items() if not value]


def load_settings() -> Settings:
    return Settings()
