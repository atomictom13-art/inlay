"""Werkzeuge, die Claude während des Gesprächs aufrufen darf.

Jedes Werkzeug prüft seine Eingaben selbst. Claude kann damit nur die hier
definierten Aktionen auslösen, nichts anderes.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from loguru import logger
from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.frames.frames import EndWorkerFrame

from .calendar_google import CalendarError, free_slots, is_bookable, spread
from .calls import REQUEST_KINDS, CallRecord, Request
from .prompt import format_day
from .tenants import Tenant

TransferFn = Callable[[str], Awaitable[bool]]
EndFn = Callable[[], Awaitable[None]]

_PHONE_CHARS = re.compile(r"[^\d+]")


def clean_phone(value: str) -> str:
    digits = _PHONE_CHARS.sub("", value or "")
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    return digits


def clean_details(value: Any) -> dict[str, str]:
    """Antworten auf die Pflichtfragen des Betriebs, als kurze Texte."""
    if not isinstance(value, dict):
        return {}
    out = {}
    for key, val in list(value.items())[:20]:
        key, val = str(key).strip()[:60], str(val if val is not None else "").strip()[:500]
        if key and val:
            out[key] = val
    return out


@dataclass
class CallTools:
    """Werkzeuge für genau einen Anruf."""

    tenant: Tenant
    record: CallRecord
    transfer: TransferFn | None = None
    end_call: EndFn | None = None
    calendar: Any = None  # GoogleCalendar oder ein Objekt mit busy() und create_event()
    now_fn: Callable[[], datetime] | None = field(default=None, repr=False)

    def _now(self) -> datetime:
        return self.now_fn() if self.now_fn else self.tenant.now()

    @property
    def calendar_enabled(self) -> bool:
        return self.calendar is not None and self.tenant.kalender is not None

    # --- Logik (ohne Pipecat, gut testbar) -------------------------------------------

    async def capture_request(self, args: dict[str, Any]) -> dict[str, Any]:
        art = str(args.get("art") or "sonstiges").lower()
        if art not in REQUEST_KINDS:
            art = "sonstiges"
        name = str(args.get("name") or "").strip()
        beschreibung = str(args.get("beschreibung") or "").strip()
        telefon = clean_phone(str(args.get("telefon") or "")) or clean_phone(self.record.anrufer)

        details = clean_details(args.get("details"))
        missing = [k for k, v in (("name", name), ("beschreibung", beschreibung)) if not v]
        if len(re.sub(r"\D", "", telefon)) < 6:
            missing.append("telefon")
        questions = self.tenant.abfragen.get(art, [])
        if questions and not details:
            missing.append("details (" + "; ".join(questions) + ")")
        if missing:
            return {
                "ok": False,
                "fehlt": missing,
                "hinweis": "Frag freundlich nach den fehlenden Angaben und versuch es erneut.",
            }

        request = Request(
            art=art,
            name=name,
            telefon=telefon,
            beschreibung=beschreibung,
            wunschtermin=str(args.get("wunschtermin") or "").strip(),
            details=details,
        )
        self.record.add_request(request)
        logger.info(f"[{self.tenant.id}] Anliegen erfasst: {request.label} von {name}")
        return {
            "ok": True,
            "hinweis": "Gespeichert. Sag dem Anrufer, dass das Team sich meldet. "
            "Sag nicht, dass ein Termin fest gebucht ist.",
        }

    async def handover(self, args: dict[str, Any]) -> dict[str, Any]:
        if not self.tenant.uebergabe_nummer:
            return {"ok": False, "hinweis": "Keine Weiterleitung eingerichtet. "
                    "Biete einen Rückruf an."}
        if not self.tenant.can_transfer():
            return {"ok": False, "hinweis": "Gerade ist niemand erreichbar (geschlossen). "
                    "Biete einen Rückruf an."}
        if self.transfer is None:
            return {"ok": False, "hinweis": "Weiterleitung technisch nicht möglich. "
                    "Biete einen Rückruf an."}
        ok = await self.transfer(self.tenant.uebergabe_nummer)
        if ok:
            self.record.uebergeben_an = self.tenant.uebergabe_nummer
            logger.info(f"[{self.tenant.id}] Weitergeleitet: {args.get('grund', '')}")
            return {"ok": True, "hinweis": "Der Anruf wird jetzt verbunden. Sag nichts mehr."}
        return {"ok": False, "hinweis": "Weiterleitung hat nicht geklappt. "
                "Entschuldige dich und biete einen Rückruf an."}

    async def _busy_for_day(self, day: date):
        start = datetime.combine(day, datetime.min.time(), self.tenant.tz)
        return await self.calendar.busy(self.tenant.kalender.kalender_id, start,
                                        start + timedelta(days=1))

    async def check_slots(self, args: dict[str, Any]) -> dict[str, Any]:
        if not self.calendar_enabled:
            return {"ok": False, "hinweis": "Kein Kalender. Nimm einen Terminwunsch auf."}
        cfg = self.tenant.kalender
        try:
            day = date.fromisoformat(str(args.get("datum", "")).strip())
        except ValueError:
            return {"ok": False, "hinweis": "Datum bitte als JJJJ-MM-TT angeben."}
        now = self._now()
        if day < now.date():
            return {"ok": False, "hinweis": "Dieser Tag liegt in der Vergangenheit."}
        try:
            for offset in range(7):
                current = day + timedelta(days=offset)
                if (current - now.date()).days > cfg.max_tage_voraus:
                    break
                slots = free_slots(self.tenant, cfg, current,
                                   await self._busy_for_day(current), now)
                if slots:
                    return {
                        "ok": True,
                        "datum": current.isoformat(),
                        "tag": format_day(current),
                        "gewuenschter_tag_voll": offset > 0,
                        "freie_zeiten": [f"{s.start:%H:%M}" for s in spread(slots)],
                        "dauer_minuten": cfg.termin_dauer_minuten,
                        "hinweis": "Schlag zwei oder drei dieser Zeiten vor."
                        + (" Der Wunschtag ist voll, sag das." if offset > 0 else ""),
                    }
        except CalendarError as exc:
            logger.error(f"[{self.tenant.id}] Kalender: {exc}")
            return {"ok": False, "hinweis": "Kalender gerade nicht erreichbar. "
                    "Nimm einen Terminwunsch mit anliegen_erfassen auf."}
        return {"ok": False, "hinweis": "In diesem Zeitraum ist nichts frei. "
                "Nimm einen Terminwunsch mit anliegen_erfassen auf."}

    async def book(self, args: dict[str, Any]) -> dict[str, Any]:
        if not self.calendar_enabled:
            return {"ok": False, "hinweis": "Kein Kalender. Nimm einen Terminwunsch auf."}
        cfg = self.tenant.kalender
        name = str(args.get("name") or "").strip()
        anliegen = str(args.get("anliegen") or "").strip()
        telefon = clean_phone(str(args.get("telefon") or "")) or clean_phone(self.record.anrufer)
        missing = [k for k, v in (("name", name), ("anliegen", anliegen)) if not v]
        if len(re.sub(r"\D", "", telefon)) < 6:
            missing.append("telefon")
        try:
            start = datetime.strptime(str(args.get("start", "")).strip(), "%Y-%m-%d %H:%M")
            start = start.replace(tzinfo=self.tenant.tz)
        except ValueError:
            missing.append("start (JJJJ-MM-TT HH:MM)")
        if missing:
            return {"ok": False, "fehlt": missing, "hinweis": "Frag nach und versuch es erneut."}

        if not cfg.buchen:
            return await self.capture_request({
                "art": "terminwunsch", "name": name, "telefon": telefon,
                "beschreibung": anliegen, "wunschtermin": f"{format_day(start.date())} "
                f"{start:%H:%M} Uhr",
            })
        try:
            if not is_bookable(self.tenant, cfg, start, await self._busy_for_day(start.date()),
                               self._now()):
                return {"ok": False, "hinweis": "Diese Zeit ist nicht (mehr) frei. "
                        "Prüf mit freie_termine_pruefen neu."}
            end = start + timedelta(minutes=cfg.termin_dauer_minuten)
            await self.calendar.create_event(
                cfg.kalender_id, start, end,
                summary=f"{name}: {anliegen}"[:120],
                description=f"Telefon: {telefon}\nAnliegen: {anliegen}\nGebucht über INLAY.",
            )
        except CalendarError as exc:
            logger.error(f"[{self.tenant.id}] Kalender: {exc}")
            return {"ok": False, "hinweis": "Buchen hat nicht geklappt. "
                    "Nimm einen Terminwunsch mit anliegen_erfassen auf."}
        when = f"{format_day(start.date())} um {start:%H:%M} Uhr"
        self.record.add_request(Request(art="termin", name=name, telefon=telefon,
                                        beschreibung=anliegen, wunschtermin=when))
        logger.info(f"[{self.tenant.id}] Termin gebucht: {when}")
        return {"ok": True, "hinweis": f"Fest gebucht: {when}. Bestätige das dem Anrufer."}

    async def finish(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.end_call is not None:
            await self.end_call()
        return {"ok": True}

    # --- Pipecat-Anbindung ------------------------------------------------------------

    def schemas(self) -> list[FunctionSchema]:
        async def _capture(params):
            await params.result_callback(await self.capture_request(params.arguments))

        async def _handover(params):
            await params.result_callback(await self.handover(params.arguments))

        async def _check_slots(params):
            await params.result_callback(await self.check_slots(params.arguments))

        async def _book(params):
            await params.result_callback(await self.book(params.arguments))

        async def _finish(params):
            await params.result_callback(await self.finish(params.arguments))
            # Nach der Verabschiedung sauber auflegen (offene Audioausgabe wird noch gespielt).
            await params.llm.push_frame(EndWorkerFrame(reason="gespraech_beendet"))

        tools = [
            FunctionSchema(
                name="anliegen_erfassen",
                description=(
                    "Speichert ein Anliegen des Anrufers für das Team: Rückrufbitte, "
                    "Terminwunsch, Bestellung, Reservierung oder Sonstiges. Erst aufrufen, "
                    "wenn Name, Rückrufnummer und Anliegen bekannt sind."
                ),
                properties={
                    "art": {"type": "string", "enum": REQUEST_KINDS},
                    "name": {"type": "string", "description": "Name des Anrufers"},
                    "telefon": {
                        "type": "string",
                        "description": "Rückrufnummer, z. B. +49 170 1234567",
                    },
                    "beschreibung": {
                        "type": "string",
                        "description": "Worum es geht, in einem oder zwei Sätzen",
                    },
                    "wunschtermin": {
                        "type": "string",
                        "description": "Gewünschter Tag oder Zeitraum, falls genannt",
                    },
                    "details": {
                        "type": "object",
                        "description": "Antworten auf die Zusatzfragen des Betriebs, "
                        "z. B. {\"Personenzahl\": \"4\"}",
                        "additionalProperties": {"type": "string"},
                    },
                },
                required=["art", "name", "telefon", "beschreibung"],
                handler=_capture,
            ),
            FunctionSchema(
                name="gespraech_beenden",
                description="Legt auf, nachdem du dich verabschiedet hast.",
                properties={},
                required=[],
                handler=_finish,
            ),
        ]
        if self.calendar_enabled:
            tools[1:1] = [
                FunctionSchema(
                    name="freie_termine_pruefen",
                    description=(
                        "Zeigt freie Termine an einem Tag. Findet der Tag nichts, kommen die "
                        "nächsten freien Tage. Immer vor termin_buchen nutzen."
                    ),
                    properties={"datum": {"type": "string", "description": "JJJJ-MM-TT"}},
                    required=["datum"],
                    handler=_check_slots,
                ),
                FunctionSchema(
                    name="termin_buchen",
                    description=(
                        "Trägt einen Termin fest in den Kalender ein. Nur nach ausdrücklicher "
                        "Zusage des Anrufers zu Tag und Uhrzeit."
                    ),
                    properties={
                        "start": {"type": "string", "description": "JJJJ-MM-TT HH:MM"},
                        "name": {"type": "string"},
                        "telefon": {"type": "string"},
                        "anliegen": {"type": "string", "description": "Worum es geht"},
                    },
                    required=["start", "name", "telefon", "anliegen"],
                    handler=_book,
                ),
            ]
        if self.tenant.uebergabe_nummer:
            tools.insert(len(tools) - 1, FunctionSchema(
                name="an_mitarbeiter_uebergeben",
                description=(
                    "Verbindet den Anrufer mit einem Mitarbeiter. Nur nutzen, wenn der "
                    "Anrufer das ausdrücklich will oder das Anliegen dringend ist."
                ),
                properties={"grund": {"type": "string", "description": "Kurzer Grund"}},
                required=["grund"],
                handler=_handover,
            ))
        return tools
