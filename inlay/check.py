"""Prüft, ob alles für echte Anrufe bereit ist: Variablen, Betriebe, Schlüssel.

    uv run inlay check

Jeder Dienst wird mit einer kostenlosen Leseanfrage getestet (kein Anruf, keine Kosten).
"""

from __future__ import annotations

import asyncio
import smtplib
from dataclasses import dataclass

import httpx
from dotenv import load_dotenv

from .config import Settings, load_settings
from .tenants import TenantError, TenantRegistry


@dataclass
class Result:
    name: str
    ok: bool | None  # None = übersprungen
    detail: str = ""

    def line(self) -> str:
        mark = {True: "OK  ", False: "FEHL", None: "--  "}[self.ok]
        return f"[{mark}] {self.name}" + (f": {self.detail}" if self.detail else "")


async def _get(client: httpx.AsyncClient, name: str, url: str, headers: dict) -> Result:
    try:
        response = await client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        return Result(name, False, f"nicht erreichbar ({exc.__class__.__name__})")
    if response.status_code in (401, 403):
        return Result(name, False, "Schlüssel ungültig")
    if response.status_code >= 400:
        return Result(name, False, f"Antwort {response.status_code}")
    return Result(name, True)


async def check_telnyx(settings: Settings, registry: TenantRegistry | None,
                       client: httpx.AsyncClient) -> list[Result]:
    if not settings.telnyx_api_key:
        return [Result("Telnyx", None, "TELNYX_API_KEY fehlt")]
    headers = {"Authorization": f"Bearer {settings.telnyx_api_key}"}
    try:
        response = await client.get("https://api.telnyx.com/v2/phone_numbers",
                                    headers=headers, params={"page[size]": 250})
    except httpx.HTTPError as exc:
        return [Result("Telnyx", False, f"nicht erreichbar ({exc.__class__.__name__})")]
    if response.status_code in (401, 403):
        return [Result("Telnyx", False, "Schlüssel ungültig")]
    if response.status_code >= 400:
        return [Result("Telnyx", False, f"Antwort {response.status_code}")]
    owned = {item.get("phone_number") for item in response.json().get("data", [])}
    results = [Result("Telnyx", True, f"{len(owned)} Nummer(n) im Konto")]
    if registry is not None:
        for tenant in registry.all():
            for number in tenant.telefonnummern:
                results.append(Result(
                    f"Nummer {number} ({tenant.id})", number in owned,
                    "" if number in owned else "gehört nicht zu diesem Telnyx-Konto",
                ))
    return results


async def check_services(settings: Settings, client: httpx.AsyncClient) -> list[Result]:
    jobs = []
    if settings.stt_provider == "deepgram":
        jobs.append(("Deepgram", settings.deepgram_api_key, "https://api.deepgram.com/v1/projects",
                     {"Authorization": f"Token {settings.deepgram_api_key}"}))
    else:
        jobs.append(("Soniox", settings.soniox_api_key, "https://api.soniox.com/v1/models",
                     {"Authorization": f"Bearer {settings.soniox_api_key}"}))
    jobs.append(("Anthropic", settings.anthropic_api_key,
                 f"https://api.anthropic.com/v1/models/{settings.anthropic_model}",
                 {"x-api-key": settings.anthropic_api_key, "anthropic-version": "2023-06-01"}))
    if settings.elevenlabs_voice_id:
        jobs.append(("ElevenLabs + Stimme", settings.elevenlabs_api_key,
                     f"https://api.elevenlabs.io/v1/voices/{settings.elevenlabs_voice_id}",
                     {"xi-api-key": settings.elevenlabs_api_key}))
    else:
        jobs.append(("ElevenLabs", "", "", {}))
    results = []
    for name, key, url, headers in jobs:
        if not key or not url:
            results.append(Result(name, None, "Schlüssel oder Stimmen-ID fehlt"))
        else:
            results.append(await _get(client, name, url, headers))
    return results


async def check_calendars(settings: Settings, registry: TenantRegistry | None,
                          client: httpx.AsyncClient) -> list[Result]:
    if registry is None:
        return []
    tenants = [t for t in registry.all() if t.kalender]
    if not tenants:
        return []
    if not settings.google_service_account_file:
        return [Result("Google-Kalender", False,
                       "Betriebe mit Kalender, aber GOOGLE_SERVICE_ACCOUNT_FILE fehlt")]
    from datetime import timedelta

    from .calendar_google import CalendarError, GoogleCalendar, ServiceAccountAuth

    try:
        auth = ServiceAccountAuth.from_file(settings.google_service_account_file, client)
    except (OSError, ValueError, CalendarError) as exc:
        return [Result("Google-Dienstkonto", False, str(exc))]
    calendar = GoogleCalendar(auth, client)
    results = []
    for tenant in tenants:
        now = tenant.now()
        try:
            await calendar.busy(tenant.kalender.kalender_id, now, now + timedelta(days=1))
            results.append(Result(f"Kalender {tenant.id}", True))
        except (CalendarError, httpx.HTTPError) as exc:
            results.append(Result(
                f"Kalender {tenant.id}", False,
                f"{exc}. Ist der Kalender für {auth.email} freigegeben?",
            ))
    return results


def check_smtp(settings: Settings) -> Result:
    if not settings.smtp_host:
        return Result("E-Mail (SMTP)", None, "SMTP_HOST fehlt, Zusammenfassungen nur per Webhook")
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
            smtp.starttls()
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
        return Result("E-Mail (SMTP)", True)
    except Exception as exc:
        return Result("E-Mail (SMTP)", False, str(exc)[:120])


async def run_checks(settings: Settings, client: httpx.AsyncClient,
                     smtp: bool = True) -> list[Result]:
    results = []
    missing = settings.missing_for_calls()
    results.append(Result("Pflicht-Variablen", not missing,
                          "fehlen: " + ", ".join(missing) if missing else ""))
    registry = None
    try:
        registry = TenantRegistry.load(settings.tenants_dir)
        results.append(Result("Betriebe", len(registry) > 0, f"{len(registry)} geladen"))
    except TenantError as exc:
        results.append(Result("Betriebe", False, str(exc)))
    results += await check_telnyx(settings, registry, client)
    results += await check_services(settings, client)
    results += await check_calendars(settings, registry, client)
    if smtp:
        results.append(await asyncio.to_thread(check_smtp, settings))
    return results


def main() -> None:
    load_dotenv()
    settings = load_settings()

    async def _run():
        async with httpx.AsyncClient(timeout=15) as client:
            return await run_checks(settings, client)

    results = asyncio.run(_run())
    for result in results:
        print(result.line())
    failed = [r for r in results if r.ok is False]
    print()
    print("Alles bereit für echte Anrufe." if not failed and all(r.ok for r in results[:2])
          else f"{len(failed)} Punkt(e) noch offen.")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
