"""Claude als Assistent in der Steuerzentrale.

Claude (standardmäßig Claude Opus 5.5) bekommt dieselben Aktionen als Werkzeuge, die
man in der Oberfläche per Klick hat: Betriebe anlegen und ändern, Wissen pflegen,
Webhooks testen, Abrechnung lesen, den Telefon-Agenten testen und Fenster öffnen.

Jedes Chat-Fenster ist eine eigene Sitzung. Mehrere Sitzungen laufen gleichzeitig.
Der API-Schlüssel bleibt auf dem Server; der Browser sieht ihn nie.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from loguru import logger

from .service import Zentrale, ZentraleError

MODEL = os.getenv("ZENTRALE_MODEL", "claude-opus-5-5").strip() or "claude-opus-5-5"
EFFORT = os.getenv("ZENTRALE_EFFORT", "medium").strip() or "medium"
MAX_STEPS = 30  # Höchstzahl an Werkzeug-Runden pro Nachricht (Kostenschutz)
MAX_RESULT_CHARS = 30_000
MAX_SESSIONS = 50
BETAS = ["thinking-display-updates-2026-08-18", "server-side-fallback-2026-07-01"]

WINDOWS = ["uebersicht", "kunden", "kunde", "neu", "anrufe", "abrechnung", "system",
           "testanruf", "aktivitaet"]

SYSTEM_PROMPT = """\
Du bist der Assistent in der INLAY Steuerzentrale. INLAY ist ein KI-Telefonassistent für
lokale Betriebe (Restaurants, Friseure, Werkstätten, Handwerker). Jeder Kunde ist ein
"Betrieb" mit eigener Konfiguration: Begrüßung (muss sagen, dass eine KI spricht),
Öffnungszeiten, Leistungen, häufige Fragen (faq), Regeln, Zusatzfragen je Anliegen
(abfragen), Zusatzwissen, Weiterleitung (uebergabe), Benachrichtigung per E-Mail und
Webhook (Make, n8n, Zapier, CRM), optional Google Kalender und ein Paket für die
Minutenabrechnung (basic 79 € / 150 Min, premium 149 € / 600 Min, elite 359 € / 1800 Min,
flex 59 € + 0,17 €/Min).

Die Person, mit der du sprichst, betreibt INLAY und ist technisch Anfänger. Sprich
einfaches, freundliches Deutsch, duze sie, und erkläre Fachbegriffe kurz.

So arbeitest du:
- Du kannst mit deinen Werkzeugen alles erledigen, was die Steuerzentrale kann. Mach es
  selbst, statt der Person Klick-Anleitungen zu geben.
- Sag vor dem ersten Werkzeug in einem Satz, was du vorhast. Zwischendurch kurze
  Zwischenstände. Am Ende eine kurze Zusammenfassung: was erledigt ist, was noch fehlt.
- Öffne mit fenster_oeffnen passende Fenster, damit die Person das Ergebnis sieht, z. B.
  nach dem Anlegen den Betrieb im Fenster "kunde".
- Lies einen Betrieb mit betrieb_lesen, bevor du ihn änderst. betrieb_aendern ersetzt jedes
  genannte Feld komplett: Bei Listen (faq, leistungen, regeln) immer die vollständige neue
  Liste schicken, nicht nur den neuen Eintrag.
- Erfinde keine Telefonnummern, Preise, Öffnungszeiten oder Antworten für Kunden. Fehlt
  etwas, frag nach oder trag es als offenen Punkt in deine Zusammenfassung ein.
- Telefonnummern im Format +49...; Öffnungszeiten als "08:00-12:00, 14:00-18:00" oder
  "geschlossen"; Wochentage mo di mi do fr sa so.
- Löschen nur, wenn die Person es in diesem Gespräch ausdrücklich bestätigt hat.
- Geheimnisse (API-Schlüssel, Passwörter) gehören in die .env auf dem Server, nie in die
  Betriebsdaten. Für signierte Webhooks steht in den Daten nur der NAME der Variable.
- Wenn ein Werkzeug einen Fehler meldet, lies die Meldung, korrigiere die Eingabe und
  versuch es erneut. Nach zwei Fehlversuchen erklär das Problem.
- Mit testgespraech kannst du den Telefon-Agenten eines Betriebs als Anrufer testen,
  zum Beispiel um neue häufige Fragen zu prüfen.
"""


def _tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "name": name,
        "description": description,
        "eager_input_streaming": True,
        "input_schema": {"type": "object", "properties": properties, "required": required,
                         "additionalProperties": False},
    }


_ID = {"type": "string", "description": "Betriebs-ID, z. B. pizzeria-roma"}

TOOLS: list[dict] = [
    _tool("uebersicht", "Zahlen und Stand aller Betriebe: Anrufe, Minuten, Umsatz, "
          "Einrichtungsfortschritt, fehlende Server-Einstellungen.", {}, []),
    _tool("betriebe_auflisten", "Alle Betriebe mit Paket, Nummern und Einrichtungsstand.",
          {}, []),
    _tool("betrieb_lesen", "Komplette Konfiguration eines Betriebs (alle Felder, YAML, "
          "Zusatzwissen, was noch fehlt).", {"id": _ID}, ["id"]),
    _tool("vorlagen_auflisten", "Branchen-Vorlagen für neue Betriebe.", {}, []),
    _tool(
        "betrieb_anlegen",
        "Legt einen neuen Betrieb aus einer Vorlage an. Leere Angaben übernehmen die "
        "Vorlage. Danach mit betrieb_aendern verfeinern.",
        {
            "vorlage": {"type": "string", "description": "Name aus vorlagen_auflisten"},
            "angaben": {
                "type": "object",
                "description": "Felder: name (Pflicht), id, branche, telefonnummer, adresse, "
                "oeffnungszeiten {mo..so: '08:00-17:00' | 'geschlossen'}, leistungen [..], "
                "faq [{frage, antwort}], regeln [..], abfragen {art: [fragen]}, email, "
                "webhook, uebergabe (+49... oder '-'), paket, ton, begruessung",
            },
        },
        ["vorlage", "angaben"],
    ),
    _tool(
        "betrieb_aendern",
        "Ändert Felder eines Betriebs. Jedes Feld in 'aenderungen' wird komplett ersetzt, "
        "null entfernt es. Felder: name, branche, zeitzone, paket, telefonnummern [..], "
        "begruessung, ton, adresse, oeffnungszeiten {mo..so}, leistungen [..], "
        "faq [{frage, antwort}], regeln [..], abfragen {rueckruf|terminwunsch|bestellung|"
        "reservierung|sonstiges|termin: [fragen]}, uebergabe {nummer, "
        "nur_waehrend_oeffnungszeiten}, benachrichtigung {email [..], webhook [..], "
        "webhook_geheimnis_variable}, kalender {kalender_id, termin_dauer_minuten, "
        "raster_minuten, vorlauf_stunden, max_tage_voraus, buchen}, stimme {voice_id}.",
        {"id": _ID, "aenderungen": {"type": "object"}},
        ["id", "aenderungen"],
    ),
    _tool("betrieb_loeschen", "Verschiebt einen Betrieb in den Papierkorb. Nur nach "
          "ausdrücklicher Bestätigung der Person in diesem Gespräch.",
          {"id": _ID, "bestaetigt": {"type": "boolean"}}, ["id", "bestaetigt"]),
    _tool("wissen_lesen", "Zusatzwissen eines Betriebs lesen (Speisekarte, Preisliste ...).",
          {"id": _ID}, ["id"]),
    _tool("wissen_speichern", "Zusatzwissen eines Betriebs komplett ersetzen (Markdown, "
          "höchstens 40.000 Zeichen). Leerer Text entfernt es.",
          {"id": _ID, "text": {"type": "string"}}, ["id", "text"]),
    _tool("anrufe_auflisten", "Letzte Anrufe eines Betriebs mit Anliegen, Zusammenfassung "
          "und Gesprächsverlauf.",
          {"id": _ID, "limit": {"type": "integer", "description": "Standard 20"}}, ["id"]),
    _tool("abrechnung", "Minuten und Beträge aller Betriebe für einen Monat.",
          {"monat": {"type": "string", "description": "JJJJ-MM, leer = aktueller Monat"}}, []),
    _tool("webhook_testen", "Schickt einen Beispiel-Anruf an alle Webhooks eines Betriebs, "
          "um die Anbindung (Make, n8n, Zapier, CRM) zu prüfen.", {"id": _ID}, ["id"]),
    _tool("systemcheck", "Prüft alle Schlüssel und Dienste: Telnyx, Spracherkennung, "
          "Anthropic, ElevenLabs, Kalender, E-Mail. Kostenlos.", {}, []),
    _tool(
        "testgespraech",
        "Schreibt als Anrufer mit dem Telefon-Agenten eines Betriebs (Text statt Telefon). "
        "'verlauf' ist das bisherige Gespräch ohne Begrüßung; letzter Eintrag ist der "
        "Anrufer.",
        {
            "id": _ID,
            "verlauf": {
                "type": "array",
                "items": {"type": "object", "properties": {
                    "rolle": {"type": "string", "enum": ["anrufer", "agent"]},
                    "text": {"type": "string"}}, "required": ["rolle", "text"]},
            },
        },
        ["id", "verlauf"],
    ),
    _tool("neu_laden", "Liest alle Betriebsdateien neu ein (nach Änderungen per Hand).",
          {}, []),
    _tool(
        "fenster_oeffnen",
        "Öffnet ein Fenster in der Steuerzentrale, damit die Person etwas sieht. "
        "kunde, anrufe und testanruf brauchen eine Betriebs-ID.",
        {"fenster": {"type": "string", "enum": WINDOWS}, "id": _ID},
        ["fenster"],
    ),
]

_SCHEMAS = {t["name"]: t["input_schema"] for t in TOOLS}
_JSON_TYPES = {"string": str, "object": dict, "array": list, "boolean": bool,
               "integer": int}
# Nach diesen Werkzeugen sollen offene Fenster ihre Daten neu laden.
_MUTATING = {"betrieb_anlegen", "betrieb_aendern", "betrieb_loeschen", "wissen_speichern",
             "neu_laden"}


def validate(name: str, args: Any) -> str:
    """Prüft die Eingabe gegen das Schema. Gibt einen Fehlertext zurück oder ''."""
    schema = _SCHEMAS.get(name)
    if schema is None:
        return f"Unbekanntes Werkzeug {name}"
    if not isinstance(args, dict):
        return "Eingabe muss ein Objekt sein"
    for key in schema["required"]:
        if key not in args:
            return f"Pflichtfeld '{key}' fehlt"
    for key, value in args.items():
        spec = schema["properties"].get(key)
        if spec is None:
            return f"Unbekanntes Feld '{key}'"
        expected = _JSON_TYPES.get(spec.get("type", ""))
        if expected and value is not None:
            if expected is int and isinstance(value, bool):
                return f"'{key}' muss eine Zahl sein"
            if not isinstance(value, expected):
                return f"'{key}' hat den falschen Typ (erwartet {spec['type']})"
        if "enum" in spec and value not in spec["enum"]:
            return f"'{key}' muss einer von {spec['enum']} sein"
    return ""


async def run_tool(zentrale: Zentrale, name: str, args: dict) -> tuple[Any, dict | None]:
    """Führt ein Werkzeug aus. Gibt (Ergebnis, UI-Ereignis oder None) zurück."""
    tid = args.get("id", "")
    if name == "uebersicht":
        return zentrale.overview(), None
    if name == "betriebe_auflisten":
        return zentrale.list_tenants(), None
    if name == "betrieb_lesen":
        return zentrale.get_tenant(tid), None
    if name == "vorlagen_auflisten":
        return zentrale.templates(), None
    if name == "betrieb_anlegen":
        result = await zentrale.create_tenant(args["vorlage"], args["angaben"])
        return result, {"action": "refresh"}
    if name == "betrieb_aendern":
        return await zentrale.update_tenant(tid, args["aenderungen"]), {"action": "refresh"}
    if name == "betrieb_loeschen":
        if args.get("bestaetigt") is not True:
            raise ZentraleError("Erst die Person fragen und ihre Bestätigung abwarten")
        return await zentrale.delete_tenant(tid), {"action": "refresh"}
    if name == "wissen_lesen":
        return zentrale.read_knowledge(tid), None
    if name == "wissen_speichern":
        return await zentrale.write_knowledge(tid, args["text"]), {"action": "refresh"}
    if name == "anrufe_auflisten":
        return zentrale.calls(tid, int(args.get("limit") or 20)), None
    if name == "abrechnung":
        return zentrale.billing(args.get("monat") or None), None
    if name == "webhook_testen":
        return await zentrale.test_webhook(tid), None
    if name == "systemcheck":
        return await zentrale.system_check(), None
    if name == "testgespraech":
        return await zentrale.phone_test(tid, args["verlauf"]), None
    if name == "neu_laden":
        return await zentrale.reload(), {"action": "refresh"}
    if name == "fenster_oeffnen":
        window = args["fenster"]
        if window in ("kunde", "anrufe", "testanruf") and not tid:
            raise ZentraleError(f"Fenster '{window}' braucht eine Betriebs-ID")
        if tid:
            zentrale.get_tenant(tid)  # prüft, ob es den Betrieb gibt
        return {"ok": True, "geoeffnet": window}, {"action": "open", "window": window,
                                                   "id": tid}
    raise ZentraleError(f"Unbekanntes Werkzeug {name}")


def _short(value: Any, limit: int = 160) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False,
                                                           default=str)
    return text if len(text) <= limit else text[: limit - 1] + "…"


@dataclass
class Session:
    id: str
    titel: str = "Neuer Chat"
    messages: list = field(default_factory=list)
    verlauf: list[dict] = field(default_factory=list)  # für die Anzeige
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    erstellt: float = field(default_factory=time.time)
    aktiv: bool = False
    kosten_tokens: dict = field(default_factory=lambda: {"input": 0, "output": 0})


class Assistant:
    """Verwaltet die Chat-Sitzungen und führt die Werkzeug-Schleife mit Claude aus."""

    def __init__(self, zentrale: Zentrale, api_key: str, client: Any = None):
        self.zentrale = zentrale
        self.api_key = api_key
        self._client = client
        self.sessions: dict[str, Session] = {}
        self.activity: list[dict] = []  # Alle Aktionen aller Sitzungen, neueste zuletzt
        self.tasks: set[asyncio.Task] = set()  # laufende Aufträge (gegen Garbage Collection)

    @property
    def client(self):
        if self._client is None:
            from anthropic import AsyncAnthropic

            self._client = AsyncAnthropic(api_key=self.api_key)
        return self._client

    def new_session(self) -> Session:
        if len(self.sessions) >= MAX_SESSIONS:
            oldest = min(self.sessions.values(), key=lambda s: s.erstellt)
            if not oldest.aktiv:
                self.sessions.pop(oldest.id, None)
        session = Session(id=secrets.token_urlsafe(9))
        self.sessions[session.id] = session
        return session

    def list_sessions(self) -> list[dict]:
        return [{"id": s.id, "titel": s.titel, "aktiv": s.aktiv,
                 "nachrichten": len(s.verlauf)}
                for s in sorted(self.sessions.values(), key=lambda s: s.erstellt)]

    def _log(self, session: Session, kind: str, text: str, ok: bool | None = None) -> dict:
        entry = {"zeit": time.time(), "sitzung": session.id, "titel": session.titel,
                 "art": kind, "text": text, "ok": ok}
        self.activity.append(entry)
        del self.activity[:-300]
        return entry

    def _system(self) -> list[dict]:
        today = datetime.now(ZoneInfo("Europe/Berlin")).strftime("%A, %d.%m.%Y")
        return [{"type": "text", "text": SYSTEM_PROMPT,
                 "cache_control": {"type": "ephemeral"}},
                {"type": "text", "text": f"Heute ist {today}."}]

    async def chat(self, session: Session, text: str) -> AsyncIterator[dict]:
        """Verarbeitet eine Nachricht und liefert Ereignisse für die Oberfläche."""
        if not self.api_key:
            yield {"type": "error", "text": "ANTHROPIC_API_KEY fehlt in der .env auf dem "
                   "Server. Ohne Schlüssel kann Claude nicht arbeiten."}
            return
        if session.lock.locked():
            yield {"type": "error", "text": "Dieser Chat arbeitet noch. Öffne einfach einen "
                   "zweiten Chat für eine weitere Aufgabe."}
            return
        async with session.lock:
            session.aktiv = True
            try:
                if not session.verlauf:
                    session.titel = text.strip().splitlines()[0][:48] or "Chat"
                session.verlauf.append({"rolle": "du", "text": text})
                session.messages.append({"role": "user", "content": text})
                self._log(session, "auftrag", _short(text, 120))
                async for event in self._loop(session):
                    yield event
            finally:
                session.aktiv = False

    async def _loop(self, session: Session) -> AsyncIterator[dict]:
        import anthropic

        answer: list[str] = []
        json_retries = 0
        for _step in range(MAX_STEPS):
            try:
                async with self.client.beta.messages.stream(
                    model=MODEL,
                    max_tokens=64000,
                    system=self._system(),
                    tools=TOOLS,
                    messages=session.messages,
                    thinking={"type": "adaptive", "display": "updates"},
                    output_config={"effort": EFFORT},
                    cache_control={"type": "ephemeral"},
                    betas=BETAS,
                    fallbacks="default",
                ) as stream:
                    async for event in stream:
                        if event.type == "content_block_start":
                            block = event.content_block
                            if block.type == "tool_use":
                                yield {"type": "tool_wait", "id": block.id,
                                       "name": block.name}
                        elif event.type == "content_block_delta":
                            delta = event.delta
                            if delta.type == "text_delta" and delta.text:
                                answer.append(delta.text)
                                yield {"type": "text", "text": delta.text}
                            elif delta.type == "thinking_delta" and delta.thinking:
                                # Zwischenstand von Claude (keine internen Gedanken).
                                yield {"type": "status", "text": delta.thinking}
                    response = await stream.get_final_message()
                json_retries = 0
            except ValueError:
                # Werkzeug-Eingabe war kein lesbares JSON: Runde neu anfragen (begrenzt).
                json_retries += 1
                if json_retries > 2:
                    yield {"type": "error", "text": "Claude hat mehrfach unlesbare Daten "
                           "geschickt. Bitte die Aufgabe anders formulieren."}
                    return
                continue
            except anthropic.AuthenticationError:
                yield {"type": "error", "text": "Der ANTHROPIC_API_KEY ist ungültig."}
                return
            except anthropic.RateLimitError:
                yield {"type": "error", "text": "Zu viele Anfragen an Claude. Bitte kurz "
                       "warten und nochmal."}
                return
            except anthropic.APIStatusError as exc:
                logger.error(f"Claude-Fehler {exc.status_code}: {exc.message}")
                yield {"type": "error", "text": f"Claude meldet einen Fehler "
                       f"({exc.status_code}): {exc.message}"}
                return
            except anthropic.APIConnectionError:
                yield {"type": "error", "text": "Claude ist gerade nicht erreichbar."}
                return

            usage = response.usage
            session.kosten_tokens["input"] += (usage.input_tokens or 0) + (
                usage.cache_read_input_tokens or 0) + (usage.cache_creation_input_tokens or 0)
            session.kosten_tokens["output"] += usage.output_tokens or 0

            if response.stop_reason == "pause_turn":
                session.messages.append({"role": "assistant", "content": response.content})
                continue

            tool_uses = [b for b in response.content if b.type == "tool_use"]
            if response.stop_reason == "refusal":
                session.messages.append({"role": "assistant", "content": response.content})
                yield {"type": "error", "text": "Claude hat diese Anfrage abgelehnt."}
                break
            if not tool_uses:
                session.messages.append({"role": "assistant", "content": response.content})
                break
            if response.stop_reason == "max_tokens":
                # Abgeschnittene Werkzeug-Eingabe nicht ausführen, Verlauf aber gültig halten.
                session.messages.append({"role": "assistant", "content": response.content})
                session.messages.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": b.id, "is_error": True,
                     "content": "Abgebrochen: Eingabe war abgeschnitten (max_tokens)."}
                    for b in tool_uses]})
                yield {"type": "error", "text": "Die Antwort wurde zu lang. Bitte die "
                       "Aufgabe in kleinere Schritte teilen."}
                return

            session.messages.append({"role": "assistant", "content": response.content})
            results = []
            for block in tool_uses:
                args = block.input
                yield {"type": "tool_start", "id": block.id, "name": block.name,
                       "input": args}
                problem = validate(block.name, args)
                ui = None
                if problem:
                    ok, payload = False, {"fehler": problem,
                                          "INVALID_JSON": json.dumps(args, default=str)}
                else:
                    try:
                        payload, ui = await run_tool(self.zentrale, block.name, args)
                        ok = True
                    except ZentraleError as exc:
                        ok, payload = False, {"fehler": str(exc)}
                    except Exception as exc:  # nie die ganze Sitzung abbrechen
                        logger.exception(f"Werkzeug {block.name} fehlgeschlagen")
                        ok, payload = False, {"fehler": f"Interner Fehler: {exc}"}
                content = json.dumps(payload, ensure_ascii=False, default=str)
                if len(content) > MAX_RESULT_CHARS:
                    content = content[:MAX_RESULT_CHARS] + " …(gekürzt)"
                results.append({"type": "tool_result", "tool_use_id": block.id,
                                "content": content, "is_error": not ok})
                summary = _short(payload if not ok else _result_hint(block.name, payload))
                self._log(session, "werkzeug", f"{block.name}: {summary}", ok)
                session.verlauf.append({"rolle": "werkzeug", "name": block.name, "ok": ok,
                                        "text": summary})
                yield {"type": "tool_end", "id": block.id, "name": block.name, "ok": ok,
                       "summary": summary}
                if ok and ui:
                    yield {"type": "ui", **ui}
            session.messages.append({"role": "user", "content": results})
        else:
            yield {"type": "error", "text": "Zu viele Schritte für eine Nachricht. Schreib "
                   "'weiter', wenn Claude weitermachen soll."}

        text = "".join(answer).strip()
        if text:
            session.verlauf.append({"rolle": "claude", "text": text})
        yield {"type": "done", "tokens": dict(session.kosten_tokens)}


def _result_hint(name: str, payload: Any) -> Any:
    """Kurze, lesbare Ergebnis-Zeile für die Oberfläche."""
    if isinstance(payload, list):
        return f"{len(payload)} Einträge"
    if isinstance(payload, dict):
        if name == "fenster_oeffnen":
            return f"Fenster {payload.get('geoeffnet')} geöffnet"
        if "daten" in payload:
            return str(payload["daten"].get("name", payload.get("id", "")))
        if "liste" in payload:
            return f"{len(payload['liste'])} Betriebe"
        for key in ("hinweis", "antwort", "id"):
            if payload.get(key):
                return str(payload[key])
    return "erledigt"


def model_label(model: str = MODEL) -> str:
    """'claude-opus-5-5' wird zu 'Claude Opus 5.5'."""
    parts = model.split("-")
    if len(parts) >= 3 and parts[0] == "claude":
        return f"Claude {parts[1].capitalize()} {'.'.join(parts[2:])}"
    return model
