"""Google-Kalender: freie Zeiten finden und Termine eintragen.

Anmeldung über ein Google-Dienstkonto (Service Account). Der Betrieb gibt seinen
Kalender für die E-Mail-Adresse des Dienstkontos frei ("Änderungen an Terminen
vornehmen"). Ein Dienstkonto reicht für alle Kunden.
"""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from .tenants import CalendarConfig, Tenant

SCOPE = "https://www.googleapis.com/auth/calendar"
API = "https://www.googleapis.com/calendar/v3"


class CalendarError(RuntimeError):
    pass


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class ServiceAccountAuth:
    """Holt Zugriffstokens per signiertem JWT (ohne zusätzliche Google-Bibliothek)."""

    def __init__(self, info: dict, client: httpx.AsyncClient):
        for key in ("client_email", "private_key", "token_uri"):
            if not info.get(key):
                raise CalendarError(f"Dienstkonto-Datei ohne '{key}'")
        self.email = info["client_email"]
        self._key = serialization.load_pem_private_key(info["private_key"].encode(), None)
        self._token_uri = info["token_uri"]
        self._client = client
        self._token = ""
        self._expires = 0.0

    @classmethod
    def from_file(cls, path: str | Path, client: httpx.AsyncClient) -> ServiceAccountAuth:
        return cls(json.loads(Path(path).read_text("utf-8")), client)

    def _assertion(self, now: int) -> str:
        header = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
        claims = _b64(json.dumps({
            "iss": self.email, "scope": SCOPE, "aud": self._token_uri,
            "iat": now, "exp": now + 3600,
        }).encode())
        signing_input = f"{header}.{claims}".encode()
        signature = self._key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
        return f"{header}.{claims}.{_b64(signature)}"

    async def token(self) -> str:
        if self._token and time.time() < self._expires - 60:
            return self._token
        now = int(time.time())
        response = await self._client.post(self._token_uri, data={
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": self._assertion(now),
        })
        if response.status_code != 200:
            raise CalendarError(f"Google-Anmeldung fehlgeschlagen: {response.status_code} "
                                f"{response.text[:200]}")
        data = response.json()
        self._token = data["access_token"]
        self._expires = now + int(data.get("expires_in", 3600))
        return self._token


class GoogleCalendar:
    def __init__(self, auth: ServiceAccountAuth, client: httpx.AsyncClient):
        self._auth = auth
        self._client = client

    async def _headers(self) -> dict:
        return {"Authorization": f"Bearer {await self._auth.token()}"}

    async def busy(self, calendar_id: str, start: datetime, end: datetime
                   ) -> list[tuple[datetime, datetime]]:
        response = await self._client.post(f"{API}/freeBusy", headers=await self._headers(),
                                           json={
            "timeMin": start.isoformat(), "timeMax": end.isoformat(),
            "items": [{"id": calendar_id}],
        })
        if response.status_code != 200:
            raise CalendarError(f"Kalender nicht lesbar: {response.status_code} "
                                f"{response.text[:200]}")
        cal = response.json().get("calendars", {}).get(calendar_id, {})
        if cal.get("errors"):
            raise CalendarError(f"Kalender nicht freigegeben oder unbekannt: {cal['errors']}")
        return [
            (datetime.fromisoformat(b["start"].replace("Z", "+00:00")),
             datetime.fromisoformat(b["end"].replace("Z", "+00:00")))
            for b in cal.get("busy", [])
        ]

    async def create_event(self, calendar_id: str, start: datetime, end: datetime,
                           summary: str, description: str) -> str:
        response = await self._client.post(
            f"{API}/calendars/{quote(calendar_id, safe='')}/events",
            headers=await self._headers(),
            json={
                "summary": summary,
                "description": description,
                "start": {"dateTime": start.isoformat()},
                "end": {"dateTime": end.isoformat()},
            },
        )
        if response.status_code not in (200, 201):
            raise CalendarError(f"Termin nicht eingetragen: {response.status_code} "
                                f"{response.text[:200]}")
        return str(response.json().get("id", ""))


# --- Freie Zeiten berechnen (reine Logik, ohne Netzwerk) ---------------------------------


@dataclass(frozen=True)
class Slot:
    start: datetime
    end: datetime


def candidate_slots(tenant: Tenant, cfg: CalendarConfig, day: date) -> list[Slot]:
    """Alle Termine eines Tages im Raster, die ganz in die Öffnungszeiten passen."""
    from .tenants import WEEKDAYS

    spans = tenant.oeffnungszeiten.get(WEEKDAYS[day.weekday()], [])
    duration = timedelta(minutes=cfg.termin_dauer_minuten)
    step = timedelta(minutes=cfg.raster_minuten)
    slots = []
    for span in spans:
        start = datetime.combine(day, span.start, tenant.tz)
        end_of_span = datetime.combine(day, span.end, tenant.tz)
        while start + duration <= end_of_span:
            slots.append(Slot(start, start + duration))
            start += step
    return slots


def free_slots(
    tenant: Tenant,
    cfg: CalendarConfig,
    day: date,
    busy: list[tuple[datetime, datetime]],
    now: datetime,
) -> list[Slot]:
    earliest = now + timedelta(hours=cfg.vorlauf_stunden)
    latest = now + timedelta(days=cfg.max_tage_voraus)
    out = []
    for slot in candidate_slots(tenant, cfg, day):
        if slot.start < earliest or slot.start > latest:
            continue
        if any(slot.start < b_end and b_start < slot.end for b_start, b_end in busy):
            continue
        out.append(slot)
    return out


def is_bookable(tenant: Tenant, cfg: CalendarConfig, start: datetime,
                busy: list[tuple[datetime, datetime]], now: datetime) -> bool:
    return any(s.start == start for s in free_slots(tenant, cfg, start.date(), busy, now))


def spread(slots: list[Slot], limit: int = 5) -> list[Slot]:
    """Wählt wenige, über den Tag verteilte Vorschläge aus (am Telefon nicht 16 vorlesen)."""
    if len(slots) <= limit:
        return slots
    step = (len(slots) - 1) / (limit - 1)
    return [slots[round(i * step)] for i in range(limit)]
