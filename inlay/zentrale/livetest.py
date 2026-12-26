"""Live-Test in der Steuerzentrale: mit dem Telefon-Agenten sprechen wie am echten Telefon.

Gleicher Systemprompt und gleiche Werkzeuge wie beim Anruf (Anliegen erfassen, auflegen),
nur über den Browser statt über Telnyx. Dazu ein Anzeige-Werkzeug ``warenkorb``, damit man
bei Bestellungen live sieht, was der Agent verstanden hat. Gespeichert wird nichts.

Außerdem: aus einer freien Beschreibung ("Wir sind ein Blumenladen in ...") einen
Betrieb entwerfen, sofort testen und auf Wunsch als Kunden speichern.
"""

from __future__ import annotations

import array
import asyncio
import io
import json
import random
import re
import sys
import time
import wave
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
  kurz und locker wie ein echter Mitarbeiter, z. B. "Blumen Lotus, guten Tag! Sie sprechen
  mit unserem KI-Assistenten. Was kann ich für Sie tun?"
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


class VoiceError(ZentraleError):
    """Fehler von ElevenLabs. ``art`` sagt, was zu tun ist:
    stimme (Voice-ID falsch oder nur mit Bezahlpaket), guthaben, schluessel, recht,
    ausgelastet, sonst."""

    def __init__(self, text: str, art: str = "sonst"):
        super().__init__(text)
        self.art = art


# Standardstimme von ElevenLabs („Sarah“), gibt es in jedem Konto, auch im Gratis-Paket.
# Spricht mit eleven_flash_v2_5 auch Deutsch. Wird genommen, wenn die eigene Stimme nicht geht.
DEFAULT_VOICE_ID = "EXAVITQu4vr4xnSDxMaL"
DEFAULT_VOICE_NAME = "Sarah (Standardstimme)"
# Merkt sich eine kaputte Voice-ID, damit nicht jeder Satz erst scheitert.
_BROKEN_VOICES: dict[str, tuple[float, str]] = {}
BROKEN_FOR = 600.0


def _eleven_error(response: httpx.Response, what: str) -> VoiceError:
    """Fehler von ElevenLabs in einen Satz übersetzen, mit dem man etwas anfangen kann."""
    try:
        detail = response.json().get("detail") or {}
    except ValueError:
        detail = {}
    if isinstance(detail, str):
        detail = {"message": detail}
    status = str(detail.get("status") or "")
    message = str(detail.get("message") or "")[:200]
    low = (status + " " + message).lower()
    code = response.status_code
    if "quota" in low or "credits" in low or "character limit" in low:
        art, text = "guthaben", ("Dein ElevenLabs-Guthaben ist aufgebraucht oder dein Abo ist "
                                 "abgelaufen.")
    elif code == 401 and "permission" in low:
        art, text = "recht", (f"Dem ElevenLabs-Schlüssel fehlt das Recht „{what}“.")
    elif code == 401:
        art, text = "schluessel", "Der ElevenLabs-Schlüssel ist ungültig oder gelöscht."
    elif code == 404 or "voice_not_found" in low or "voice" in low and code == 400:
        art, text = "stimme", "Diese Voice-ID gibt es in deinem ElevenLabs-Konto nicht."
    elif code == 402 or "paid" in low or "library" in low or "subscription" in low:
        art, text = "stimme", ("Diese Stimme geht nur mit bezahltem ElevenLabs-Abo "
                               "(Stimme aus der Voice Library).")
    elif code == 429:
        art, text = "ausgelastet", "ElevenLabs ist gerade ausgelastet."
    elif code in (400, 422) and ("model" in low or "language" in low or not low.strip()):
        art, text = "modell", "Das eingestellte ElevenLabs-Modell geht mit diesem Konto nicht."
    else:
        art, text = "sonst", f"ElevenLabs antwortet mit Fehler {code}."
    if message and message.lower() not in text.lower():
        text += f" (ElevenLabs: {message})"
    logger.warning(f"ElevenLabs {what}: {code} {status} {message}")
    return VoiceError(text, art)


async def speak(settings: Settings, text: str, voice_id: str = "",
                info: dict | None = None, telefon: bool = False) -> bytes:
    """Text als MP3 mit der ElevenLabs-Stimme des Betriebs (wie am Telefon).

    Geht die eigene Stimme nicht (falsche Voice-ID, Stimme nur mit Abo), spricht die
    Standardstimme. ``info["ersatz"]`` sagt dann, warum.

    ``telefon=True`` liefert stattdessen WAV, das klingt wie am echten Telefon: 8 kHz wie
    eine Telefonleitung, dazu ein ganz leises Raumrauschen statt Tonstudio-Stille.
    """
    if not settings.elevenlabs_api_key:
        raise VoiceError("ELEVENLABS_API_KEY fehlt auf dem Server.", "schluessel")
    voice = voice_id or settings.elevenlabs_voice_id or DEFAULT_VOICE_ID
    info = info if info is not None else {}
    broken = _BROKEN_VOICES.get(voice)
    if broken and time.monotonic() - broken[0] < BROKEN_FOR:
        info["ersatz"] = broken[1]
        voice = DEFAULT_VOICE_ID
    try:
        try:
            return await _speak(settings, text, voice, telefon)
        except VoiceError as exc:
            if exc.art != "stimme" or voice == DEFAULT_VOICE_ID:
                raise
            _BROKEN_VOICES[voice] = (time.monotonic(), str(exc))
            info["ersatz"] = str(exc)
            return await _speak(settings, text, DEFAULT_VOICE_ID, telefon)
    except httpx.HTTPError as exc:
        logger.warning(f"ElevenLabs nicht erreichbar: {exc!r}")
        raise VoiceError(f"ElevenLabs ist nicht erreichbar ({exc.__class__.__name__}). "
                         "Bitte gleich nochmal versuchen.") from exc


# Fällt das eingestellte Modell aus (zum Beispiel weil das Konto es nicht hat), nimm dieses.
FALLBACK_MODEL = "eleven_flash_v2_5"
_BROKEN_MODELS: set[str] = set()


async def _speak(settings: Settings, text: str, voice: str, telefon: bool = False) -> bytes:
    model = settings.elevenlabs_model or FALLBACK_MODEL
    if model in _BROKEN_MODELS:
        model = FALLBACK_MODEL
    try:
        return await _speak_with(settings, text, voice, model, telefon)
    except VoiceError as exc:
        # Ein Modellproblem (400/422, nicht Stimme/Schlüssel/Guthaben): mit dem sicheren Modell
        if exc.art != "modell" or model == FALLBACK_MODEL:
            raise
        logger.warning(f"ElevenLabs-Modell {model} geht nicht, nehme {FALLBACK_MODEL}: {exc}")
        _BROKEN_MODELS.add(model)
        return await _speak_with(settings, text, voice, FALLBACK_MODEL, telefon)


PHONE_RATE = 8000  # Abtastrate einer normalen Telefonleitung


async def _speak_with(settings: Settings, text: str, voice: str, model: str,
                      telefon: bool = False) -> bytes:
    fmt = f"pcm_{PHONE_RATE}" if telefon else "mp3_44100_128"
    async with httpx.AsyncClient(timeout=30) as client:
        for attempt in range(3):
            response = await client.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{voice}",
                params={"output_format": fmt},
                headers={"xi-api-key": settings.elevenlabs_api_key},
                json={"text": text[:2000], "model_id": model, "language_code": "de",
                      "voice_settings": {"stability": settings.elevenlabs_stability,
                                         "similarity_boost": settings.elevenlabs_similarity}},
            )
            # Kleine ElevenLabs-Pakete erlauben nur wenige Anfragen gleichzeitig: kurz warten.
            if response.status_code != 429 or attempt == 2:
                break
            await asyncio.sleep(0.4 * (attempt + 1))
    if telefon and response.status_code in (400, 403, 422) and "format" in response.text.lower():
        # Das Konto darf dieses Format nicht: dann eben ohne Telefonklang.
        return await _speak_with(settings, text, voice, model, False)
    if response.status_code >= 400:
        raise _eleven_error(response, "Text to Speech")
    return phone_sound(response.content) if telefon else response.content


def phone_sound(pcm: bytes, rate: int = PHONE_RATE, seed: int | None = None) -> bytes:
    """Macht aus roher Stimme (16 Bit, mono) ein WAV, das nach Telefon klingt statt Studio.

    Die Telefonleitung (8 kHz) nimmt schon die Höhen weg. Dazu kommen ein ganz leiser
    Raumhall und ein leises, dunkles Grundrauschen, wie in einem echten Laden.
    """
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) // 2 * 2])
    if sys.byteorder != "little":
        samples.byteswap()
    rng = random.Random(seed)
    echo = int(rate * 0.018)  # kurze Reflexion, wie ein kleiner Raum
    pad = int(rate * 0.12)  # etwas Rauschen davor und danach, wie eine offene Leitung
    out = array.array("h", bytes(2 * (len(samples) + 2 * pad)))
    noise = 0.0
    for i in range(len(out)):
        j = i - pad
        dry = samples[j] if 0 <= j < len(samples) else 0
        wet = samples[j - echo] if 0 <= j - echo < len(samples) else 0
        noise = noise * 0.97 + rng.uniform(-1, 1) * 14  # dunkles, leises Rauschen
        value = dry * 0.92 + wet * 0.1 + noise
        out[i] = max(-32768, min(32767, int(value)))
    if sys.byteorder != "little":
        out.byteswap()
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(out.tobytes())
    return buffer.getvalue()


# ------------------------------------------------------------ Eigene Stimme bauen
# ElevenLabs Voice Design: aus einer Beschreibung entstehen drei neue Stimmen zur Auswahl.
# Die Beschreibungen sind auf Englisch, weil Voice Design damit am besten klappt.
_NATURAL = ("Native German speaker with a natural standard German accent, talking on the "
            "phone, relaxed and casual like a real person at work, not a narrator or "
            "announcer, natural pace, slightly informal, warm.")
VOICE_PRESETS = {
    "giulia": ("Giulia, freundlich, Anfang 30",
               "A warm, cheerful woman in her early thirties who works the phone at a busy "
               "local pizzeria, always smiling. " + _NATURAL),
    "marco": ("Marco, locker, Mitte 40",
              "A friendly, easygoing man in his mid forties, the owner of a small family "
              "restaurant, slightly deep voice, confident and welcoming. " + _NATURAL),
    "lena": ("Lena, ruhig, Empfang",
             "A calm, kind woman in her late twenties working at the front desk of a small "
             "local business, clear and patient, professional but never stiff. " + _NATURAL),
    "jonas": ("Jonas, jung, gut gelaunt",
              "An upbeat young man in his mid twenties who takes orders on the phone at a "
              "takeaway shop, energetic, quick and friendly. " + _NATURAL),
}
DESIGN_TEXT = ("Ja, hallo, guten Tag! Ja, klar, das kriegen wir hin. Moment, ich schau kurz "
               "nach. Okay, also morgen gegen halb drei wär noch was frei. Passt Ihnen das? "
               "Super, dann trag ich Sie ein. Und wie war nochmal Ihr Name?")
DESIGN_MODELS = ("eleven_ttv_v4", "eleven_multilingual_ttv_v2")


async def design_voices(settings: Settings, preset: str = "giulia",
                        description: str = "") -> list[dict]:
    """Erzeugt drei neue Stimmen. Gibt je Stimme eine ID und eine Hörprobe zurück."""
    if not settings.elevenlabs_api_key:
        raise VoiceError("ELEVENLABS_API_KEY fehlt auf dem Server.", "schluessel")
    description = " ".join(description.split())[:900]
    if description:
        if len(description) < 20:
            raise ZentraleError("Bitte beschreib die Stimme etwas genauer (mindestens 20 Zeichen).")
        description += " " + _NATURAL
    else:
        description = VOICE_PRESETS.get(preset, VOICE_PRESETS["giulia"])[1]
    response = None
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            for model in DESIGN_MODELS:
                response = await client.post(
                    "https://api.elevenlabs.io/v1/text-to-voice/design",
                    params={"output_format": "mp3_22050_32"},
                    headers={"xi-api-key": settings.elevenlabs_api_key},
                    json={"voice_description": description, "model_id": model,
                          "text": DESIGN_TEXT},
                )
                # Neues Modell nicht freigeschaltet? Dann das bewährte.
                low = response.text.lower()
                if response.status_code not in (400, 403, 422) or "model" not in low:
                    break
    except httpx.HTTPError as exc:
        raise VoiceError("ElevenLabs ist gerade nicht erreichbar. Bitte gleich nochmal.") from exc
    if response.status_code >= 400:
        raise _eleven_error(response, "Voice Design")
    previews = response.json().get("previews") or []
    result = []
    for preview in previews[:3]:
        if not preview.get("generated_voice_id"):
            continue
        kind = preview.get("media_type") or "audio/mpeg"
        result.append({"id": str(preview["generated_voice_id"]),
                       "audio": f"data:{kind};base64,{preview.get('audio_base_64') or ''}"})
    return result


async def save_designed_voice(settings: Settings, generated_id: str, name: str,
                              description: str) -> str:
    """Speichert eine entworfene Stimme im ElevenLabs-Konto. Gibt die neue Voice-ID zurück."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,80}", generated_id or ""):
        raise ZentraleError("Diese Stimme gibt es nicht mehr. Bitte neu erzeugen.")
    name = re.sub(r"[^\w .-]", "", name or "")[:40].strip() or "INLAY Stimme"
    description = (description or "Stimme für INLAY, erstellt im Live-Test.").strip()
    if len(description) < 20:
        description = f"{description}: Stimme für INLAY, erstellt im Live-Test."
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                "https://api.elevenlabs.io/v1/text-to-voice",
                headers={"xi-api-key": settings.elevenlabs_api_key},
                json={"voice_name": name, "voice_description": description[:900],
                      "generated_voice_id": generated_id},
            )
    except httpx.HTTPError as exc:
        raise VoiceError("ElevenLabs ist gerade nicht erreichbar. Bitte gleich nochmal.") from exc
    if response.status_code >= 400:
        low = response.text.lower()
        if "quota" not in low and ("voice_limit" in low or ("limit" in low and "voice" in low)):
            raise VoiceError("In deinem ElevenLabs-Konto ist kein Platz mehr für eine neue "
                             "Stimme (Gratis: 3). Lösch auf elevenlabs.io unter „Voices“ → "
                             "„My Voices“ eine alte Stimme und versuch es nochmal.", "guthaben")
        raise _eleven_error(response, "Voice Design")
    voice_id = str(response.json().get("voice_id") or "")
    if not voice_id:
        raise VoiceError("ElevenLabs hat keine Voice-ID zurückgegeben. Bitte nochmal versuchen.")
    return voice_id


# ------------------------------------------------------------ Stimme wählen
# Gute, lockere deutsche Stimmen aus der ElevenLabs-Bibliothek plus die eigenen Stimmen.
_WORDS = {"female": "Frau", "male": "Mann", "neutral": "neutral", "young": "jung",
          "middle_aged": "mittleres Alter", "middle aged": "mittleres Alter", "old": "älter",
          "casual": "locker", "relaxed": "entspannt", "friendly": "freundlich", "warm": "warm",
          "calm": "ruhig", "confident": "selbstbewusst", "upbeat": "gut gelaunt",
          "natural": "natürlich", "pleasant": "angenehm", "soft": "sanft", "deep": "tief",
          "cheerful": "fröhlich", "energetic": "energisch", "professional": "professionell",
          "conversational": "Gespräch", "social_media": "Social Media",
          "narrative_story": "Erzähler", "informative_educational": "Erklärer",
          "entertainment_tv": "Unterhaltung", "advertisement": "Werbung",
          "characters_animation": "Figur", "standard": "Hochdeutsch"}
# Erzähler, Werbung und Figuren klingen nach Studio: die lassen wir weg.
_SKIP_USE = {"narrative_story", "advertisement", "characters_animation", "entertainment_tv",
             "informative_educational"}
_LIKE = {"casual", "relaxed", "friendly", "warm", "natural", "pleasant", "calm", "upbeat",
         "cheerful", "conversational"}
_CATALOG: dict = {"at": 0.0, "data": None}
CATALOG_FOR = 3600.0


def _de(word: str) -> str:
    return _WORDS.get((word or "").lower(), word or "")


def _pick(voices: list[dict], count: int) -> list[dict]:
    good = []
    for v in voices:
        if v.get("category") == "famous" or v.get("use_case") in _SKIP_USE:
            continue
        if not v.get("preview_url") or not v.get("voice_id") or not v.get("public_owner_id"):
            continue
        score = (2 if (v.get("descriptive") or "").lower() in _LIKE else 0) + (
            1 if v.get("use_case") == "conversational" else 0)
        good.append((score, v))
    good.sort(key=lambda item: -item[0])  # sortiert schon nach Beliebtheit, das bleibt
    picked = []
    for _, v in good[:count]:
        bits = [_de(v.get("gender", "")), _de(v.get("age", "")), _de(v.get("descriptive", ""))]
        picked.append({
            "id": str(v["voice_id"]), "owner": str(v["public_owner_id"]),
            "name": str(v.get("name") or "Stimme").split(" - ")[0].strip()[:30],
            "info": ", ".join(b for b in bits if b),
            "preview": str(v["preview_url"]), "gratis": bool(v.get("free_users_allowed", True)),
            "geschlecht": v.get("gender") or "",
        })
    return picked


# Standardstimmen von ElevenLabs: gehen in jedem Paket (auch gratis) und brauchen nur das
# Recht „Text to Speech“. Mit v4 Turbo sprechen sie gut Deutsch.
PREMADE_VOICES = [
    ("cjVigY5qzO86Huf0OWal", "Eric", "male", "Mann, ruhig, vertrauenswürdig"),
    ("iP95p4xoKVk53GoZ742B", "Chris", "male", "Mann, locker, bodenständig"),
    ("TX3LPaxmHKxFdv7VPQ9g", "Liam", "male", "Mann, jung, gut gelaunt"),
    ("bIHbv24MWmeRgasZH58o", "Will", "male", "Mann, entspannt, freundlich"),
    ("nPczCjzI2devNBz1zQrb", "Brian", "male", "Mann, tief, angenehm"),
    ("EXAVITQu4vr4xnSDxMaL", "Sarah", "female", "Frau, sanft, freundlich"),
    ("cgSgspJ2msm6clMCkdW9", "Jessica", "female", "Frau, jung, verspielt"),
    ("FGY2WhTYpPnrIDTdsKH5", "Laura", "female", "Frau, jung, locker"),
    ("Xb7hH8MSUJpSbSDYk0k2", "Alice", "female", "Frau, klar, sympathisch"),
    ("XrExE9yKIg1WjnnlVkGX", "Matilda", "female", "Frau, warm, freundlich"),
]


def premade_voices() -> list[dict]:
    return [{"id": vid, "name": name, "geschlecht": gender, "info": info, "preview": "",
             "gratis": True, "standard": True} for vid, name, gender, info in PREMADE_VOICES]


async def voice_catalog(settings: Settings) -> dict:
    """Stimmen zur Auswahl: Standardstimmen (gehen immer), eigene und gute deutsche Stimmen
    aus der Bibliothek. Fehlt ein Recht am Schlüssel, fehlt nur dieser Teil."""
    if not settings.elevenlabs_api_key:
        raise VoiceError("ELEVENLABS_API_KEY fehlt auf dem Server.", "schluessel")
    headers = {"xi-api-key": settings.elevenlabs_api_key}
    now = time.monotonic()
    library = _CATALOG["data"] if _CATALOG["data"] and now - _CATALOG["at"] < CATALOG_FOR else None
    own: list[dict] = []
    hint = ""
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            if library is None:
                found: list[dict] = []
                for gender in ("female", "male"):
                    response = await client.get(
                        "https://api.elevenlabs.io/v1/shared-voices", headers=headers,
                        params={"language": "de", "gender": gender, "page_size": 60,
                                "sort": "usage_character_count_1y"})
                    if response.status_code >= 400:
                        logger.info(f"Stimmen-Bibliothek: {response.status_code} "
                                    f"{response.text[:200]}")
                        found = []
                        hint = ("Mehr deutsche Stimmen gibt es, wenn dein ElevenLabs-Schlüssel "
                                "bei „Voices“ das Recht „Write“ hat.")
                        break
                    found += _pick(response.json().get("voices") or [], 6)
                library = found
                if found:
                    _CATALOG.update(at=now, data=found)
            response = await client.get("https://api.elevenlabs.io/v2/voices", headers=headers,
                                        params={"page_size": 50})
            if response.status_code < 400:
                for v in response.json().get("voices") or []:
                    if v.get("category") in ("generated", "cloned", "professional"):
                        own.append({"id": str(v.get("voice_id") or ""),
                                    "name": str(v.get("name") or "Stimme")[:30],
                                    "preview": str(v.get("preview_url") or ""),
                                    "info": "deine Stimme"})
    except httpx.HTTPError as exc:
        logger.warning(f"Stimmenliste: ElevenLabs nicht erreichbar: {exc!r}")
        library = library or []
        hint = "ElevenLabs war gerade nicht erreichbar, darum nur die Standardstimmen."
    match = re.match(r"Abo: (\w+)", await _subscription(settings))
    tier = match.group(1).lower() if match else ""
    return {"standard": premade_voices(), "stimmen": library or [],
            "eigene": [v for v in own if v["id"]], "abo": tier,
            "gratis": tier in ("", "free"), "hinweis": hint}


async def search_voices(settings: Settings, query: str) -> list[dict]:
    """Sucht Stimmen in der ElevenLabs-Bibliothek nach Name, z. B. „Markus“ oder „Tony“."""
    query = " ".join(str(query or "").split())[:40]
    if len(query) < 2:
        raise ZentraleError("Bitte mindestens 2 Buchstaben eingeben.")
    if not settings.elevenlabs_api_key:
        raise VoiceError("ELEVENLABS_API_KEY fehlt auf dem Server.", "schluessel")
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(
                "https://api.elevenlabs.io/v1/shared-voices",
                headers={"xi-api-key": settings.elevenlabs_api_key},
                params={"search": query, "page_size": 30, "sort": "usage_character_count_1y"})
    except httpx.HTTPError as exc:
        raise VoiceError("ElevenLabs ist gerade nicht erreichbar. Bitte gleich nochmal.") from exc
    if response.status_code in (401, 403):
        raise VoiceError("Zum Suchen braucht dein ElevenLabs-Schlüssel bei „Voices“ das Recht "
                         "„Write“ (elevenlabs.io → Developers → API Keys → Stift).", "recht")
    if response.status_code >= 400:
        raise _eleven_error(response, "Voices")
    voices = response.json().get("voices") or []
    # Deutsche Stimmen zuerst, dann der Rest
    voices.sort(key=lambda v: 0 if (v.get("language") or "") == "de" else 1)
    found = []
    for v in voices:
        if v.get("category") == "famous" or not v.get("voice_id") or not v.get("public_owner_id"):
            continue
        bits = [_de(v.get("gender", "")), _de(v.get("age", "")), _de(v.get("descriptive", "")),
                "Deutsch" if v.get("language") == "de" else (v.get("language") or "")]
        found.append({"id": str(v["voice_id"]), "owner": str(v["public_owner_id"]),
                      "name": str(v.get("name") or "Stimme").split(" - ")[0].strip()[:30],
                      "info": ", ".join(b for b in bits if b),
                      "preview": str(v.get("preview_url") or ""),
                      "gratis": bool(v.get("free_users_allowed", True)),
                      "geschlecht": v.get("gender") or ""})
        if len(found) >= 10:
            break
    return found


async def add_library_voice(settings: Settings, owner: str, voice_id: str, name: str) -> str:
    """Holt eine Stimme aus der Bibliothek ins eigene Konto. Gibt ihre Voice-ID zurück."""
    if not (re.fullmatch(r"[A-Za-z0-9]{6,80}", owner or "")
            and re.fullmatch(r"[A-Za-z0-9]{6,40}", voice_id or "")):
        raise ZentraleError("Diese Stimme gibt es nicht. Bitte die Liste neu laden.")
    name = re.sub(r"[^\w .-]", "", name or "")[:40].strip() or "INLAY Stimme"
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"https://api.elevenlabs.io/v1/voices/add/{owner}/{voice_id}",
                headers={"xi-api-key": settings.elevenlabs_api_key},
                json={"new_name": name})
    except httpx.HTTPError as exc:
        raise VoiceError("ElevenLabs ist gerade nicht erreichbar. Bitte gleich nochmal.") from exc
    low = response.text.lower()
    if response.status_code >= 400 and "already" in low:
        return voice_id  # schon im Konto
    if response.status_code >= 400:
        if "quota" not in low and ("voice_limit" in low or ("limit" in low and "voice" in low)):
            raise VoiceError("In deinem ElevenLabs-Konto ist kein Platz mehr für eine neue "
                             "Stimme (Gratis: 3). Lösch auf elevenlabs.io unter „Voices“ → "
                             "„My Voices“ eine alte Stimme und versuch es nochmal.", "guthaben")
        raise _eleven_error(response, "Voices")
    return str(response.json().get("voice_id") or voice_id)


async def _subscription(settings: Settings) -> str:
    """Abo und Restguthaben, wenn der Schlüssel das lesen darf. Sonst leer."""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get("https://api.elevenlabs.io/v1/user/subscription",
                                        headers={"xi-api-key": settings.elevenlabs_api_key})
        if response.status_code >= 400:
            return ""
        data = response.json()
        used, limit = int(data.get("character_count") or 0), int(data.get("character_limit") or 0)
        tier = str(data.get("tier") or "?")
        status = str(data.get("status") or "")
        text = f"Abo: {tier}"
        if status and status not in ("active", "free"):
            text += f" ({status})"
        if limit:
            text += f", noch {max(0, limit - used):,} von {limit:,} Zeichen frei".replace(",", ".")
        return text
    except (httpx.HTTPError, ValueError, TypeError):
        return ""


HOW_TO_FIX = {
    "stimme": ("So reparierst du es: elevenlabs.io → links „Voices“ → deine Stimme → „…“ → "
               "„Copy voice ID“. Dann auf render.com → dein Dienst → „Environment“ → "
               "ELEVENLABS_VOICE_ID ersetzen → „Save Changes“. Bis dahin spricht die "
               "Standardstimme."),
    "guthaben": ("So reparierst du es: elevenlabs.io → unten links dein Name → "
                 "„Subscription“. Dort Abo verlängern oder ins Gratis-Paket wechseln "
                 "(10.000 Zeichen im Monat). Bis dahin spricht die Browser-Stimme."),
    "schluessel": ("So reparierst du es: elevenlabs.io → links „Developers“ → „API Keys“ → "
                   "„Create Key“ (Rechte: Text to Speech und Speech to Text). Den Schlüssel "
                   "auf render.com → dein Dienst → „Environment“ bei ELEVENLABS_API_KEY "
                   "einfügen → „Save Changes“."),
    "recht": ("So reparierst du es: elevenlabs.io → „Developers“ → „API Keys“ → beim Schlüssel "
              "auf den Stift → „Text to Speech“ und „Speech to Text“ auf „Access“ stellen."),
}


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
    _BROKEN_VOICES.clear()  # beim Test die eigene Stimme immer frisch probieren
    _BROKEN_MODELS.clear()
    info: dict = {}
    own = settings.elevenlabs_voice_id
    try:
        await speak(settings, "Test.", info=info)
        ms = round((time.monotonic() - started) * 1000)
        if info.get("ersatz"):
            text = (f"{info['ersatz']} Ich nutze deshalb {DEFAULT_VOICE_NAME}. "
                    f"{HOW_TO_FIX['stimme']}")
            result["stimme"] = {"ok": True, "warn": True, "text": text}
        elif not own:
            result["stimme"] = {"ok": True, "warn": True, "text": (
                f"Keine ELEVENLABS_VOICE_ID gesetzt, es spricht {DEFAULT_VOICE_NAME} ({ms} ms).")}
        else:
            result["stimme"] = {"ok": True, "text": f"Deine ElevenLabs-Stimme funktioniert "
                                f"({ms} ms, Voice-ID …{own[-4:]})."}
    except VoiceError as exc:
        fix = HOW_TO_FIX.get(exc.art, "")
        result["stimme"] = {"ok": False, "text": f"{exc} {fix}".strip()}
    except ZentraleError as exc:
        result["stimme"] = {"ok": False, "text": str(exc)}
    if result["stimme"]["ok"]:
        model = settings.elevenlabs_model or FALLBACK_MODEL
        if model in _BROKEN_MODELS:
            result["stimme"]["text"] += (f" Das Modell {model} geht mit deinem Konto nicht, "
                                         f"ich nutze {FALLBACK_MODEL}.")
        else:
            result["stimme"]["text"] += f" Modell: {model}."
    if settings.elevenlabs_api_key:
        sub = await _subscription(settings)
        if sub:
            result["stimme"]["text"] += f" {sub}."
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
