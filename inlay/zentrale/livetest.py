"""Live-Test in der Steuerzentrale: mit dem Telefon-Agenten sprechen wie am echten Telefon.

Gleicher Systemprompt und gleiche Werkzeuge wie beim Anruf (Anliegen erfassen, auflegen),
nur über den Browser statt über Telnyx. Dazu ein Anzeige-Werkzeug ``warenkorb``, damit man
bei Bestellungen live sieht, was der Agent verstanden hat. Gespeichert wird nichts.

Außerdem: aus einer freien Beschreibung ("Wir sind ein Blumenladen in ...") einen
Betrieb entwerfen, sofort testen und auf Wunsch als Kunden speichern.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx
from loguru import logger

from ..calls import CallRecord
from ..config import Settings
from ..prompt import build_system_prompt
from ..speech import speakable
from ..tenants import Tenant, TenantError, parse_tenant
from .service import ZentraleError

MAX_ROUNDS = 5
# Am Telefon antwortet der Agent kurz. Weniger Tokens = schneller fertig.
MAX_TOKENS = 500

LIVE_NOTE = """\

# Live-Test
Dies ist ein Testgespräch im Browser. Verhalte dich genau wie am Telefon. Zusätzlich gibt
es das Werkzeug warenkorb: Rufe es bei jeder Bestellung auf, sobald sich etwas ändert,
mit allen Positionen und Preisen aus der Speisekarte oder Preisliste. So sieht der
Betreiber live, was du verstanden hast. Der Anrufer hört davon nichts."""

CART_TOOL = {
    "name": "warenkorb",
    "description": "Zeigt die aktuelle Bestellung an (nur Anzeige, der Anrufer hört nichts). "
    "Immer die vollständige Liste schicken.",
    "input_schema": {
        "type": "object",
        "properties": {
            "positionen": {
                "type": "array",
                "items": {"type": "object", "properties": {
                    "name": {"type": "string"},
                    "menge": {"type": "integer"},
                    "einzelpreis": {"type": "number", "description": "Euro, z. B. 9.5"},
                    "hinweis": {"type": "string", "description": "z. B. ohne Zwiebeln"},
                }, "required": ["name", "menge"]},
            },
            "art": {"type": "string", "enum": ["abholung", "lieferung", "offen"]},
            "uhrzeit": {"type": "string"},
        },
        "required": ["positionen"],
    },
}


def _tool_defs(tools) -> list[dict]:
    defs = [{"name": s.name, "description": s.description,
             "input_schema": {"type": "object", "properties": s.properties,
                              "required": s.required}}
            for s in tools.schemas()]
    return [*defs, CART_TOOL]


def _clean_cart(args: dict) -> dict:
    items = []
    for item in (args.get("positionen") or [])[:40]:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        try:
            qty = max(1, min(99, int(item.get("menge") or 1)))
            price = float(item.get("einzelpreis") or 0)
        except (TypeError, ValueError):
            qty, price = 1, 0.0
        items.append({"name": str(item["name"])[:80], "menge": qty,
                      "einzelpreis": round(max(0.0, price), 2),
                      "hinweis": str(item.get("hinweis") or "")[:120]})
    return {"positionen": items, "lieferart": str(args.get("art") or "offen"),
            "uhrzeit": str(args.get("uhrzeit") or "")[:40],
            "summe": round(sum(i["menge"] * i["einzelpreis"] for i in items), 2)}


_ABBREV = {"z", "b", "ca", "bzw", "nr", "str", "usw", "etc", "dr", "hr", "fr", "inkl", "evtl",
           "ggf", "tel", "min", "std", "u", "d", "h", "o", "v", "s", "mo", "di", "mi", "do", "sa",
           "so"}
_SENTENCE_END = re.compile(r"[.!?…:;](?=\s)")
MIN_SENTENCE = 12


def _split_ready(buffer: str) -> tuple[list[str], str]:
    """Fertige Sätze vorne aus dem Puffer lösen. Der Rest wartet auf mehr Text."""
    out: list[str] = []
    start = 0
    for match in _SENTENCE_END.finditer(buffer):
        end = match.end()
        piece = buffer[start:end].strip()
        if len(piece) < MIN_SENTENCE:
            continue
        if match.group() == ".":
            before = buffer[start:match.start()].rstrip()
            word = re.split(r"\s", before)[-1].lower() if before else ""
            if word.isdigit() or word.rstrip(".") in _ABBREV:
                continue
        out.append(piece)
        start = end
    return out, buffer[start:]


async def stream_turn(settings: Settings, tenant: Tenant, verlauf: list[dict],
                      client: Any = None) -> AsyncIterator[dict]:
    """Eine Antwort des Telefon-Agenten, Satz für Satz, sobald Claude ihn geschrieben hat.

    Liefert Ereignisse ``{"typ": "satz", "text": ...}`` (sofort vorlesbar),
    ``{"typ": "ereignis", ...}`` (Warenkorb, Anliegen, Weiterleitung, Auflegen) und am Ende
    ``{"typ": "fertig", ...}`` mit dem ganzen Text. So kann der Browser schon den ersten
    Satz sprechen, während Claude noch schreibt.
    """
    from ..tools import CallTools

    if not settings.anthropic_api_key and client is None:
        raise ZentraleError("ANTHROPIC_API_KEY fehlt in der .env")
    if client is None:
        from anthropic import AsyncAnthropic

        client = AsyncAnthropic(api_key=settings.anthropic_api_key)

    record = CallRecord(call_id="live-test", tenant_id=tenant.id, tenant_name=tenant.name,
                        anrufer="+491700000000")
    events: list[dict] = []
    ended = False

    async def transfer(number: str) -> bool:
        events.append({"art": "weiterleitung", "nummer": number})
        return True

    async def end_call() -> None:
        nonlocal ended
        ended = True
        events.append({"art": "aufgelegt"})

    tools = CallTools(tenant=tenant, record=record, transfer=transfer, end_call=end_call)
    handlers = {"anliegen_erfassen": tools.capture_request,
                "an_mitarbeiter_uebergeben": tools.handover,
                "gespraech_beenden": tools.finish}

    messages = _messages(tenant, verlauf)

    # Systemprompt und Werkzeuge bleiben im Gespräch gleich: zwischenspeichern spart Zeit und Geld.
    prompt = build_system_prompt(tenant, caller=record.anrufer) + LIVE_NOTE
    system = [{"type": "text", "text": prompt, "cache_control": {"type": "ephemeral"}}]
    started = time.monotonic()
    first_ms: int | None = None
    spoken: list[str] = []
    sent = 0
    for _ in range(MAX_ROUNDS):
        buffer = ""
        async with client.messages.stream(
            model=settings.anthropic_model, max_tokens=MAX_TOKENS, system=system,
            tools=_tool_defs(tools), messages=messages,
        ) as stream:
            async for event in stream:
                if getattr(event, "type", "") != "text":
                    continue
                buffer += event.text
                ready, buffer = _split_ready(buffer)
                for sentence in ready:
                    if first_ms is None:
                        first_ms = round((time.monotonic() - started) * 1000)
                    yield {"typ": "satz", "text": speakable(sentence)}
            response = await stream.get_final_message()
        if buffer.strip():
            if first_ms is None:
                first_ms = round((time.monotonic() - started) * 1000)
            yield {"typ": "satz", "text": speakable(buffer.strip())}
        messages.append({"role": "assistant", "content": response.content})
        spoken += [b.text.strip() for b in response.content
                   if b.type == "text" and b.text.strip()]
        calls = [b for b in response.content if b.type == "tool_use"]
        if not calls or ended:
            break
        results = []
        for call in calls:
            if call.name == "warenkorb":
                cart = _clean_cart(call.input if isinstance(call.input, dict) else {})
                events.append({"art": "warenkorb", **cart})
                result: Any = {"ok": True, "summe": cart["summe"]}
            elif call.name in handlers:
                before = len(record.anliegen)
                result = await handlers[call.name](call.input)
                events.extend(_request_event(req) for req in record.anliegen[before:])
            else:
                result = {"ok": False, "fehler": "Werkzeug gibt es im Test nicht"}
            results.append({"type": "tool_result", "tool_use_id": call.id,
                            "content": json.dumps(result, ensure_ascii=False, default=str)})
        messages.append({"role": "user", "content": results})
        for event in events[sent:]:
            yield {"typ": "ereignis", "ereignis": event}
        sent = len(events)

    for event in events[sent:]:
        yield {"typ": "ereignis", "ereignis": event}
    text = " ".join(spoken)
    yield {"typ": "fertig", "antwort": speakable(text), "roh": text, "beendet": ended,
           "dauer_ms": round((time.monotonic() - started) * 1000),
           "erste_ms": first_ms if first_ms is not None else 0}


def _request_event(req) -> dict:
    return {"art": "anliegen", "typ": req.label, "name": req.name, "telefon": req.telefon,
            "beschreibung": req.beschreibung, "wunschtermin": req.wunschtermin,
            "details": req.details}


def _messages(tenant: Tenant, verlauf: list[dict]) -> list[dict]:
    messages: list[dict] = [{"role": "user", "content": "(Anruf wird angenommen)"},
                            {"role": "assistant", "content": tenant.begruessung}]
    for turn in verlauf[-40:]:
        role = "user" if turn.get("rolle") == "anrufer" else "assistant"
        text = str(turn.get("text", "")).strip()[:2000]
        if not text:
            continue
        if turn.get("unterbrochen") and role == "assistant":
            text += " … [vom Anrufer unterbrochen, der Rest wurde nicht gehört]"
        if messages[-1]["role"] == role:
            messages[-1]["content"] += "\n" + text
        else:
            messages.append({"role": role, "content": text})
    if messages[-1]["role"] != "user":
        raise ZentraleError("Bitte zuerst etwas als Anrufer sagen")
    return messages


def check_verlauf(tenant: Tenant, verlauf: list[dict]) -> None:
    """Fehler im Verlauf früh melden, bevor der Stream startet."""
    _messages(tenant, verlauf)


async def run_turn(settings: Settings, tenant: Tenant, verlauf: list[dict],
                   client: Any = None) -> dict:
    """Wie :func:`stream_turn`, aber die ganze Antwort auf einmal (Rückfall ohne Streaming)."""
    events: list[dict] = []
    done: dict = {}
    async for item in stream_turn(settings, tenant, verlauf, client):
        if item["typ"] == "ereignis":
            events.append(item["ereignis"])
        elif item["typ"] == "fertig":
            done = item
    return {"antwort": done["antwort"], "roh": done["roh"], "ereignisse": events,
            "beendet": done["beendet"], "dauer_ms": done["dauer_ms"],
            "erste_ms": done["erste_ms"]}


DRAFT_PROMPT = """\
Baue aus der Beschreibung unten die Konfiguration für den KI-Telefonassistenten INLAY.
Antworte NUR mit einem JSON-Objekt mit diesen Feldern:
- id: kurz, klein, mit Bindestrichen (z. B. "blumen-lotus")
- name, branche, adresse (leer lassen, wenn unbekannt)
- telefonnummern: ["+4930000000999"] (Platzhalter, die echte Nummer kommt später)
- begruessung: freundlich, nennt den Namen und MUSS sagen, dass eine KI spricht,
  z. B. "Guten Tag, Blumen Lotus, hier spricht der digitale Assistent, ich bin eine KI. ..."
- ton: wie der Agent klingen soll
- oeffnungszeiten: {"mo": "09:00-18:00", ..., "so": "geschlossen"} für alle 7 Tage
- leistungen: Liste
- faq: Liste von {"frage", "antwort"} (5 bis 10, nur mit Infos aus der Beschreibung;
  wo etwas fehlt, lieber weglassen)
- regeln: Liste, was der Agent tun und lassen soll (aus der Beschreibung)
- abfragen: {"bestellung"|"reservierung"|"terminwunsch"|"rueckruf"|"sonstiges": [Fragen]}
- wissen: Markdown mit Preisliste oder Speisekarte, falls die Beschreibung so etwas
  enthält. Speisekarte als Zeilen "- Name: Beschreibung – 9,50 €" unter "## Kategorie".
- paket: "basic"
Erfinde keine Preise, Adressen oder Telefonnummern, die nicht in der Beschreibung stehen.
Fehlen Öffnungszeiten, nimm übliche Zeiten für die Branche.

Beschreibung:
"""


def _first_json(text: str) -> dict:
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise ZentraleError("Claude hat keinen Entwurf geliefert. Bitte nochmal versuchen.")
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise ZentraleError("Der Entwurf war unlesbar. Bitte nochmal versuchen.") from exc
    if not isinstance(data, dict):
        raise ZentraleError("Der Entwurf war unlesbar. Bitte nochmal versuchen.")
    return data


async def draft_tenant(settings: Settings, beschreibung: str, model: str,
                       client: Any = None) -> dict:
    """Entwirft einen Betrieb aus einer freien Beschreibung und prüft ihn."""
    text = (beschreibung or "").strip()
    if len(text) < 15:
        raise ZentraleError("Beschreib das Unternehmen in ein paar Sätzen: Name, Branche, "
                            "was der Agent tun soll.")
    if client is None:
        if not settings.anthropic_api_key:
            raise ZentraleError("ANTHROPIC_API_KEY fehlt in der .env")
        from anthropic import AsyncAnthropic

        client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    response = await client.messages.create(
        model=model, max_tokens=8000, output_config={"effort": "low"},
        messages=[{"role": "user", "content": DRAFT_PROMPT + text[:12000]}],
    )
    data = _first_json(" ".join(b.text for b in response.content if b.type == "text"))
    data.setdefault("telefonnummern", ["+4930000000999"])
    data["paket"] = data.get("paket") or "basic"
    try:
        parse_tenant(data, source="Entwurf")
    except TenantError as exc:
        raise ZentraleError(f"Entwurf nicht gültig: {exc}") from exc
    return data


def tenant_from_draft(data: dict) -> Tenant:
    try:
        return parse_tenant(dict(data), source="Entwurf")
    except TenantError as exc:
        raise ZentraleError(str(exc)) from exc


def _eleven_error(response: httpx.Response, what: str) -> ZentraleError:
    """Fehler von ElevenLabs in einen Satz übersetzen, mit dem man etwas anfangen kann."""
    try:
        detail = response.json().get("detail") or {}
    except ValueError:
        detail = {}
    if isinstance(detail, str):
        detail = {"message": detail}
    status = str(detail.get("status") or "")
    message = str(detail.get("message") or "")[:200]
    code = response.status_code
    if "quota" in status:
        text = "Das ElevenLabs-Guthaben ist aufgebraucht."
    elif code == 401 and "permission" in (status + message).lower():
        text = (f"Dem ElevenLabs-Schlüssel fehlt die Berechtigung für {what}. In ElevenLabs "
                "unter API Keys den Schlüssel bearbeiten und das Recht freigeben.")
    elif code == 401:
        text = "Der ElevenLabs-Schlüssel ist ungültig. Bitte ELEVENLABS_API_KEY auf Render prüfen."
    elif code == 404 or "voice_not_found" in status:
        text = "Die Stimme (ELEVENLABS_VOICE_ID) gibt es nicht. Bitte die Voice-ID prüfen."
    elif "quota" in status or "credits" in message.lower():
        text = "Das ElevenLabs-Guthaben ist aufgebraucht."
    elif code == 402 or "paid" in status or "library" in message.lower():
        text = ("Diese Stimme geht per API nur mit bezahltem ElevenLabs-Paket (Stimmen aus der "
                "Voice Library). Nimm eine Standardstimme oder ein bezahltes Paket.")
    elif code == 429:
        text = "ElevenLabs ist gerade ausgelastet (zu viele Anfragen gleichzeitig)."
    else:
        text = f"ElevenLabs antwortet {code}"
    if message and message not in text:
        text += f" ({message})"
    logger.warning(f"ElevenLabs {what}: {code} {status} {message}")
    return ZentraleError(text)


async def speak(settings: Settings, text: str, voice_id: str = "") -> bytes:
    """Text als MP3 mit der ElevenLabs-Stimme des Betriebs (wie am Telefon)."""
    voice = voice_id or settings.elevenlabs_voice_id
    if not settings.elevenlabs_api_key or not voice:
        raise ZentraleError("ELEVENLABS_API_KEY oder ELEVENLABS_VOICE_ID fehlt")
    try:
        return await _speak(settings, text, voice)
    except httpx.HTTPError as exc:
        logger.warning(f"ElevenLabs nicht erreichbar: {exc!r}")
        raise ZentraleError(f"ElevenLabs ist nicht erreichbar ({exc.__class__.__name__}). "
                            "Bitte gleich nochmal versuchen.") from exc


async def _speak(settings: Settings, text: str, voice: str) -> bytes:
    async with httpx.AsyncClient(timeout=30) as client:
        for attempt in range(3):
            response = await client.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{voice}",
                params={"output_format": "mp3_44100_128"},
                headers={"xi-api-key": settings.elevenlabs_api_key},
                json={"text": text[:2000], "model_id": settings.elevenlabs_model,
                      "language_code": "de"},
            )
            # Kleine ElevenLabs-Pakete erlauben nur wenige Anfragen gleichzeitig: kurz warten.
            if response.status_code != 429 or attempt == 2:
                break
            await asyncio.sleep(0.4 * (attempt + 1))
    if response.status_code >= 400:
        raise _eleven_error(response, "Text to Speech")
    return response.content


async def check(settings: Settings, client: Any = None) -> dict:
    """Prüft Claude und die Stimme mit je einer winzigen Anfrage. Für „Verbindung testen“."""
    result: dict[str, dict] = {}
    started = time.monotonic()
    try:
        if not settings.anthropic_api_key and client is None:
            raise ZentraleError("ANTHROPIC_API_KEY fehlt auf dem Server (Render → Environment).")
        if client is None:
            from anthropic import AsyncAnthropic

            client = AsyncAnthropic(api_key=settings.anthropic_api_key)
        await client.messages.create(model=settings.anthropic_model, max_tokens=5,
                                     messages=[{"role": "user", "content": "Sag nur: ok"}])
        result["claude"] = {"ok": True, "text": f"Claude antwortet ({settings.anthropic_model}, "
                            f"{round((time.monotonic() - started) * 1000)} ms)"}
    except ZentraleError as exc:
        result["claude"] = {"ok": False, "text": str(exc)}
    except Exception as exc:  # noqa: BLE001 - jede Fehlermeldung soll sichtbar werden
        result["claude"] = {"ok": False, "text": _claude_error(exc, settings)}
    started = time.monotonic()
    try:
        audio = await speak(settings, "Test.")
        result["stimme"] = {"ok": bool(audio), "text": "ElevenLabs-Stimme funktioniert "
                            f"({round((time.monotonic() - started) * 1000)} ms)"}
    except ZentraleError as exc:
        result["stimme"] = {"ok": False, "text": str(exc)}
    result["hoeren"] = {"ok": bool(settings.elevenlabs_api_key),
                        "text": "Spracherkennung für Handys bereit" if settings.elevenlabs_api_key
                        else "ELEVENLABS_API_KEY fehlt: am Handy geht nur Tippen"}
    return result


def _claude_error(exc: Exception, settings: Settings) -> str:
    code = getattr(exc, "status_code", None)
    logger.warning(f"Live-Test Claude-Fehler ({settings.anthropic_model}): {exc!r}")
    if code == 401:
        return "Der Anthropic-Schlüssel ist ungültig. Bitte ANTHROPIC_API_KEY auf Render prüfen."
    if code == 404:
        return (f"Das Modell „{settings.anthropic_model}“ gibt es für diesen Schlüssel nicht. "
                "ANTHROPIC_MODEL auf Render prüfen oder löschen.")
    if code in (402, 403) or "credit" in str(exc).lower():
        return ("Beim Anthropic-Konto fehlt Guthaben oder die Freigabe "
                "(console.anthropic.com → Billing).")
    if code == 429:
        return "Anthropic-Limit erreicht. Kurz warten und nochmal versuchen."
    return f"Claude-Fehler: {str(exc)[:200]}"


MAX_AUDIO = 10 * 1024 * 1024
AUDIO_TYPES = {"audio/webm": "webm", "audio/mp4": "m4a", "audio/aac": "aac", "audio/ogg": "ogg",
               "audio/mpeg": "mp3", "audio/wav": "wav", "audio/x-m4a": "m4a"}


async def transcribe(settings: Settings, audio: bytes, content_type: str = "audio/webm") -> str:
    """Aufnahme aus dem Browser in Text (ElevenLabs Scribe). Für Handys ohne Live-Erkennung."""
    if not settings.elevenlabs_api_key:
        raise ZentraleError("ELEVENLABS_API_KEY fehlt, ohne ihn geht Sprechen nur in Chrome")
    if not audio:
        raise ZentraleError("Die Aufnahme war leer. Bitte nochmal sprechen.")
    if len(audio) > MAX_AUDIO:
        raise ZentraleError("Die Aufnahme ist zu lang. Bitte kürzer sprechen.")
    kind = content_type.split(";")[0].strip().lower()
    ext = AUDIO_TYPES.get(kind, "webm")
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                "https://api.elevenlabs.io/v1/speech-to-text",
                headers={"xi-api-key": settings.elevenlabs_api_key},
                data={"model_id": "scribe_v2", "language_code": "de",
                      "tag_audio_events": "false"},
                files={"file": (f"aufnahme.{ext}", audio, kind or "audio/webm")},
            )
    except httpx.HTTPError as exc:
        raise ZentraleError("Die Spracherkennung ist gerade nicht erreichbar. "
                            "Bitte nochmal sprechen.") from exc
    if response.status_code >= 400:
        raise _eleven_error(response, "Speech to Text")
    return str(response.json().get("text") or "").strip()
