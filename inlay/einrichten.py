"""Die Datei .env Schritt für Schritt ausfüllen, ohne sie von Hand zu bearbeiten.

    uv run inlay einrichten

Fragt jeden Schlüssel einzeln ab, erzeugt die Passwörter (Tokens) selbst, behält Werte,
die schon in der .env stehen, und schreibt die Datei so, dass nur du sie lesen kannst.
Schlüssel werden beim Eintippen nicht angezeigt.
"""

from __future__ import annotations

import getpass
import os
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ENV_FILE = Path(".env")
CADDY_FILE = Path("Caddyfile")
CADDY_PLACEHOLDER = "inlay.deine-domain.de"
TEMPLATE_FILE = Path(".env.example")


@dataclass(frozen=True)
class Question:
    key: str
    text: str
    secret: bool = False
    optional: bool = False
    generate: bool = False  # wird automatisch erzeugt, wenn leer


QUESTIONS = [
    Question("INLAY_PUBLIC_HOST",
             "Deine Domain für INLAY, ohne https:// (z. B. inlay.meinefirma.de)"),
    Question("INLAY_STREAM_TOKEN", "Passwort für die Audioverbindung", secret=True, generate=True),
    Question("INLAY_ADMIN_TOKEN", "Passwort für Dashboard und Verwaltung", secret=True,
             generate=True),
    Question("TELNYX_API_KEY", "Telnyx: API Key (Keys & Credentials > API Keys)", secret=True),
    Question("TELNYX_PUBLIC_KEY", "Telnyx: Public Key (Keys & Credentials > Public Key)"),
    Question("SONIOX_API_KEY", "Soniox: API Key", secret=True),
    Question("ANTHROPIC_API_KEY", "Anthropic: API Key (console.anthropic.com > API Keys)",
             secret=True),
    Question("ELEVENLABS_API_KEY", "ElevenLabs: API Key", secret=True),
    Question("ELEVENLABS_VOICE_ID", "ElevenLabs: ID der Stimme (Voice Library > Stimme > ID)"),
    Question("SMTP_HOST", "E-Mail-Versand: SMTP-Server (z. B. smtp.ionos.de)", optional=True),
    Question("SMTP_PORT", "E-Mail-Versand: Port (meist 587)", optional=True),
    Question("SMTP_USER", "E-Mail-Versand: Benutzer (meist die E-Mail-Adresse)", optional=True),
    Question("SMTP_PASSWORD", "E-Mail-Versand: Passwort", secret=True, optional=True),
    Question("SMTP_FROM", "E-Mail-Versand: Absender, z. B. INLAY <anrufe@meinefirma.de>",
             optional=True),
    Question("GOOGLE_SERVICE_ACCOUNT_FILE",
             "Google Kalender: Pfad zur JSON-Datei (leer lassen, wenn kein Kalender)",
             optional=True),
]


def parse_env(text: str) -> dict[str, str]:
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def render_env(template: str, values: dict[str, str]) -> str:
    """Setzt Werte in die Vorlage ein. Kommentare und Reihenfolge bleiben erhalten."""
    out, seen = [], set()
    for line in template.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in values:
                line = f"{key}={_quote(values[key])}"
                seen.add(key)
        out.append(line)
    extra = [f"{k}={_quote(v)}" for k, v in values.items() if k not in seen and v]
    if extra:
        out += ["", "# --- Weitere Werte ---", *extra]
    return "\n".join(out) + "\n"


def _quote(value: str) -> str:
    return f'"{value}"' if re.search(r"[\s#'\"]", value) else value


def _mask(value: str) -> str:
    return value[:4] + "…" if len(value) > 8 else "gesetzt"


def ask_all(values: dict[str, str], ask: Callable[[str], str],
            ask_secret: Callable[[str], str], out: Callable[[str], None]) -> dict[str, str]:
    values = dict(values)
    for q in QUESTIONS:
        current = values.get(q.key, "")
        if q.generate and not current:
            values[q.key] = secrets.token_hex(32)
            out(f"✓ {q.text}: automatisch erzeugt")
            continue
        hint = f" [{_mask(current) if q.secret else current}]" if current else ""
        hint += " (optional)" if q.optional and not current else ""
        answer = (ask_secret if q.secret else ask)(f"{q.text}{hint}: ").strip()
        if answer:
            values[q.key] = answer
        elif not current and not q.optional:
            out("  → leer gelassen, kannst du später nachtragen.")
    return values


def update_caddyfile(domain: str, caddy_file: Path = CADDY_FILE) -> bool:
    """Trägt die Domain in die Caddyfile ein, damit Caddy das HTTPS-Zertifikat holt."""
    if not domain or not caddy_file.exists():
        return False
    text = caddy_file.read_text("utf-8")
    if CADDY_PLACEHOLDER not in text:
        return False
    caddy_file.write_text(text.replace(CADDY_PLACEHOLDER, domain), encoding="utf-8")
    return True


def main(ask: Callable[[str], str] = input, ask_secret: Callable[[str], str] = getpass.getpass,
         out: Callable[[str], None] = print, env_file: Path = ENV_FILE,
         template_file: Path = TEMPLATE_FILE, caddy_file: Path = CADDY_FILE) -> int:
    if not template_file.exists():
        out(f"{template_file} nicht gefunden. Bitte im Ordner 'inlay' starten.")
        return 1
    template = template_file.read_text("utf-8")
    existing = parse_env(template)
    if env_file.exists():
        existing.update(parse_env(env_file.read_text("utf-8")))
        out(f"{env_file} gibt es schon. Enter behält den bisherigen Wert.\n")
    else:
        out("Neue .env wird angelegt. Enter überspringt eine Frage.\n")
    out("Schlüssel werden beim Eintippen oder Einfügen nicht angezeigt. Das ist normal.\n")
    values = ask_all(existing, ask, ask_secret, out)
    env_file.write_text(render_env(template, values), encoding="utf-8")
    try:
        os.chmod(env_file, 0o600)  # nur du darfst die Datei lesen
    except OSError:
        pass
    out(f"\nGespeichert in {env_file}.")
    domain = values.get("INLAY_PUBLIC_HOST", "").removeprefix("https://").strip("/")
    if update_caddyfile(domain, caddy_file):
        out(f"Domain {domain} in die Caddyfile eingetragen.")
    out("Nächster Schritt: uv run inlay check  (prüft alle Schlüssel)")
    return 0
