"""HTTP-Schnittstelle der Steuerzentrale unter ``/zentrale``.

Anmeldung mit dem ``INLAY_ADMIN_TOKEN`` aus der .env. Danach hält ein Cookie die
Anmeldung (12 Stunden). Ohne gültiges Cookie liefert jede Schnittstelle 401.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import re
import time
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from loguru import logger

from .agent import WINDOWS, Assistant, model_label
from .service import Zentrale, ZentraleError

STATIC = Path(__file__).parent / "static"
COOKIE = "inlay_zentrale"
SESSION_SECONDS = 12 * 3600


def _sign(secret: str, expires: int) -> str:
    mac = hmac.new(secret.encode(), f"zentrale:{expires}".encode(), hashlib.sha256)
    return f"{expires}.{mac.hexdigest()}"


def _valid(secret: str, cookie: str | None) -> bool:
    if not secret or not cookie or "." not in cookie:
        return False
    expires, _ = cookie.split(".", 1)
    if not expires.isdigit() or int(expires) < time.time():
        return False
    return hmac.compare_digest(_sign(secret, int(expires)), cookie)


def create_router(zentrale: Zentrale, assistant: Assistant, admin_token: str) -> APIRouter:
    router = APIRouter(prefix="/zentrale")

    def auth(request: Request) -> None:
        if not _valid(admin_token, request.cookies.get(COOKIE)):
            raise HTTPException(status_code=401, detail="Bitte anmelden")

    def guard(fn, *args):
        try:
            return fn(*args)
        except ZentraleError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    async def aguard(coro):
        try:
            return await coro
        except ZentraleError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ------------------------------------------------------------ Seiten
    @router.get("", include_in_schema=False)
    @router.get("/", include_in_schema=False)
    async def index():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})

    @router.get("/static/{name}", include_in_schema=False)
    async def static(name: str):
        path = (STATIC / name).resolve()
        if not path.is_relative_to(STATIC.resolve()) or not path.is_file():
            raise HTTPException(status_code=404)
        return FileResponse(path, headers={"Cache-Control": "no-cache"})

    # ------------------------------------------------------------ Anmeldung
    @router.post("/api/anmelden")
    async def login(request: Request, response: Response, data: Annotated[dict, Body()]):
        if not admin_token:
            raise HTTPException(status_code=503, detail="INLAY_ADMIN_TOKEN fehlt in der .env "
                                "auf dem Server (uv run inlay einrichten)")
        password = str(data.get("passwort", ""))
        if not hmac.compare_digest(password.encode(), admin_token.encode()):
            await asyncio.sleep(0.5)  # bremst Rateversuche
            raise HTTPException(status_code=401, detail="Falsches Passwort")
        expires = int(time.time()) + SESSION_SECONDS
        secure = request.url.scheme == "https" or \
            request.headers.get("x-forwarded-proto") == "https"
        response.set_cookie(COOKIE, _sign(admin_token, expires), max_age=SESSION_SECONDS,
                            httponly=True, samesite="strict", secure=secure,
                            path="/zentrale")
        return {"ok": True}

    @router.post("/api/abmelden")
    async def logout(response: Response):
        response.delete_cookie(COOKIE, path="/zentrale")
        return {"ok": True}

    @router.get("/api/ich", dependencies=[Depends(auth)])
    async def me():
        return {"ok": True, "modell": model_label(), "fenster": WINDOWS,
                "claude_bereit": bool(assistant.api_key),
                "stimme_bereit": bool(zentrale.settings.elevenlabs_api_key),
                "hoeren_bereit": bool(zentrale.settings.elevenlabs_api_key),
                **zentrale.options()}

    # ------------------------------------------------------------ Daten
    deps = [Depends(auth)]

    @router.get("/api/uebersicht", dependencies=deps)
    async def overview():
        return zentrale.overview()

    @router.get("/api/betriebe", dependencies=deps)
    async def tenants():
        return zentrale.list_tenants()

    @router.post("/api/betriebe", dependencies=deps)
    async def create(data: Annotated[dict, Body()]):
        return await aguard(zentrale.create_tenant(str(data.get("vorlage", "")),
                                                   data.get("angaben") or {}))

    @router.get("/api/betriebe/{tid}", dependencies=deps)
    async def tenant(tid: str):
        return guard(zentrale.get_tenant, tid)

    @router.patch("/api/betriebe/{tid}", dependencies=deps)
    async def update(tid: str, data: Annotated[dict, Body()]):
        return await aguard(zentrale.update_tenant(tid, data))

    @router.put("/api/betriebe/{tid}/yaml", dependencies=deps)
    async def save_yaml(tid: str, data: Annotated[dict, Body()]):
        return await aguard(zentrale.save_yaml(tid, str(data.get("yaml", ""))))

    @router.delete("/api/betriebe/{tid}", dependencies=deps)
    async def delete(tid: str):
        return await aguard(zentrale.delete_tenant(tid))

    @router.put("/api/betriebe/{tid}/wissen", dependencies=deps)
    async def knowledge(tid: str, data: Annotated[dict, Body()]):
        return await aguard(zentrale.write_knowledge(tid, str(data.get("text", ""))))

    @router.get("/api/betriebe/{tid}/anrufe", dependencies=deps)
    async def calls(tid: str, limit: int = 50):
        return guard(zentrale.calls, tid, limit)

    @router.post("/api/betriebe/{tid}/webhook-test", dependencies=deps)
    async def webhook_test(tid: str):
        return await aguard(zentrale.test_webhook(tid))

    @router.post("/api/betriebe/{tid}/testgespraech", dependencies=deps)
    async def phone_test(tid: str, data: Annotated[dict, Body()]):
        return await aguard(zentrale.phone_test(tid, list(data.get("verlauf") or [])))

    @router.get("/api/vorlagen", dependencies=deps)
    async def templates():
        return zentrale.templates()

    @router.get("/api/abrechnung", dependencies=deps)
    async def billing(monat: str = ""):
        return guard(zentrale.billing, monat or None)

    @router.get("/api/system", dependencies=deps)
    async def system():
        return await zentrale.system_check()

    @router.post("/api/neu-laden", dependencies=deps)
    async def reload():
        return await aguard(zentrale.reload())

    # ------------------------------------------------------------ Live-Test
    from . import livetest

    settings = zentrale.settings

    @router.post("/api/livetest", dependencies=deps)
    async def live_turn(data: Annotated[dict, Body()]):
        verlauf = list(data.get("verlauf") or [])
        if data.get("entwurf"):
            tenant = livetest.tenant_from_draft(data["entwurf"])
        else:
            tenant = zentrale.registry.by_id(str(data.get("id", "")))
            if tenant is None:
                raise HTTPException(status_code=400, detail="Bitte einen Betrieb wählen")
        try:
            return await livetest.run_turn(settings, tenant, verlauf)
        except ZentraleError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/livetest/stream", dependencies=deps)
    async def live_stream(data: Annotated[dict, Body()]):
        """Wie /api/livetest, aber Satz für Satz (Server-Sent Events)."""
        verlauf = list(data.get("verlauf") or [])
        if data.get("entwurf"):
            tenant = guard(livetest.tenant_from_draft, data["entwurf"])
        else:
            tenant = zentrale.registry.by_id(str(data.get("id", "")))
            if tenant is None:
                raise HTTPException(status_code=400, detail="Bitte einen Betrieb wählen")
        if not settings.anthropic_api_key:
            raise HTTPException(status_code=400, detail="ANTHROPIC_API_KEY fehlt in der .env")
        guard(livetest.check_verlauf, tenant, verlauf)

        async def events():
            try:
                async for item in livetest.stream_turn(settings, tenant, verlauf):
                    yield f"data: {json.dumps(item, ensure_ascii=False, default=str)}\n\n"
            except ZentraleError as exc:
                item = {"typ": "fehler", "text": str(exc)}
                yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"
            except Exception as exc:
                item = {"typ": "fehler", "text": livetest._claude_error(exc, settings)}
                yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache",
                                          "X-Accel-Buffering": "no"})

    @router.post("/api/livetest/pruefen", dependencies=deps)
    async def live_check():
        return await livetest.check(settings)

    @router.post("/api/entwurf", dependencies=deps)
    async def draft(data: Annotated[dict, Body()]):
        from .agent import MODEL

        return {"daten": await aguard(livetest.draft_tenant(
            settings, str(data.get("beschreibung", "")), MODEL))}

    @router.post("/api/entwurf/speichern", dependencies=deps)
    async def save_draft(data: Annotated[dict, Body()]):
        return await aguard(zentrale.create_from_data(dict(data.get("daten") or {})))

    @router.post("/api/beispiel", dependencies=deps)
    async def example():
        return await aguard(zentrale.load_example())

    @router.post("/api/stimme", dependencies=deps)
    async def voice(data: Annotated[dict, Body()]):
        tenant = zentrale.registry.by_id(str(data.get("id", "")))
        # Zum Ausprobieren kann der Live-Test eine andere Voice-ID mitschicken.
        trial = str(data.get("stimme") or "").strip()
        if trial and not re.fullmatch(r"[A-Za-z0-9]{8,40}", trial):
            raise HTTPException(status_code=400, detail="Die Voice-ID sieht nicht richtig aus "
                                "(nur Buchstaben und Zahlen, etwa 20 Zeichen).")
        info: dict = {}
        telefon = data.get("klang") == "telefon"
        audio = await aguard(livetest.speak(settings, str(data.get("text", "")),
                                            trial or (tenant.voice_id if tenant else ""), info,
                                            telefon=telefon))
        headers = {}
        if info.get("ersatz"):
            # Header dürfen nur ASCII: der Browser zeigt dann einen festen deutschen Hinweis.
            headers["X-Inlay-Ersatzstimme"] = "1"
        kind = "audio/wav" if audio[:4] == b"RIFF" else "audio/mpeg"
        return Response(audio, media_type=kind, headers=headers)

    @router.get("/api/stimme/vorlagen", dependencies=deps)
    async def voice_presets():
        return [{"id": key, "name": value[0]} for key, value in livetest.VOICE_PRESETS.items()]

    @router.post("/api/stimme/entwerfen", dependencies=deps)
    async def voice_design(data: Annotated[dict, Body()]):
        previews = await aguard(livetest.design_voices(
            settings, str(data.get("vorlage") or "giulia"), str(data.get("beschreibung") or "")))
        return {"stimmen": previews}

    @router.post("/api/stimme/speichern", dependencies=deps)
    async def voice_save(data: Annotated[dict, Body()]):
        preset = livetest.VOICE_PRESETS.get(str(data.get("vorlage") or ""))
        name = str(data.get("name") or (preset[0].split(",")[0] if preset else "INLAY Stimme"))
        description = str(data.get("beschreibung") or (preset[1] if preset else ""))
        voice_id = await aguard(livetest.save_designed_voice(
            settings, str(data.get("stimme") or ""), f"INLAY {name}", description))
        # Gleich beim Betrieb eintragen, damit der Live-Test sie nutzt.
        return {"voice_id": voice_id, "beim_betrieb": await _set_tenant_voice(
            str(data.get("id") or ""), voice_id)}

    @router.get("/api/stimmen/auswahl", dependencies=deps)
    async def voice_catalog():
        return await aguard(livetest.voice_catalog(settings))

    @router.get("/api/stimmen/suche", dependencies=deps)
    async def voice_search(q: str = ""):
        return await aguard(livetest.search_voices(settings, q))

    @router.post("/api/stimmen/nehmen", dependencies=deps)
    async def voice_take(data: Annotated[dict, Body()]):
        voice_id = str(data.get("stimme") or "")
        if data.get("owner"):
            voice_id = await aguard(livetest.add_library_voice(
                settings, str(data["owner"]), voice_id, f"INLAY {data.get('name') or ''}".strip()))
        elif not re.fullmatch(r"[A-Za-z0-9]{8,40}", voice_id):
            raise HTTPException(status_code=400, detail="Diese Stimme gibt es nicht.")
        return {"voice_id": voice_id, "beim_betrieb": await _set_tenant_voice(
            str(data.get("id") or ""), voice_id)}

    async def _set_tenant_voice(tid: str, voice_id: str) -> bool:
        if not tid or not zentrale.registry.by_id(tid):
            return False
        try:
            voice = dict(zentrale._read_raw(tid).get("stimme") or {})
            voice["voice_id"] = voice_id
            await zentrale.update_tenant(tid, {"stimme": voice})
            return True
        except Exception as exc:  # noqa: BLE001 - die Stimme ist trotzdem gewählt
            logger.warning(f"Stimme nicht beim Betrieb gespeichert: {exc!r}")
            return False

    @router.post("/api/hoeren", dependencies=deps)
    async def hear(request: Request):
        audio = await request.body()
        text = await aguard(livetest.transcribe(
            settings, audio, request.headers.get("content-type", "audio/webm")))
        return {"text": text}

    # ------------------------------------------------------------ Claude
    @router.get("/api/claude/sitzungen", dependencies=deps)
    async def sessions():
        return assistant.list_sessions()

    @router.post("/api/claude/sitzungen", dependencies=deps)
    async def new_session():
        session = assistant.new_session()
        return {"id": session.id}

    @router.get("/api/claude/sitzungen/{sid}", dependencies=deps)
    async def session_history(sid: str):
        session = assistant.sessions.get(sid)
        if session is None:
            raise HTTPException(status_code=404, detail="Chat nicht gefunden")
        return {"id": sid, "titel": session.titel, "verlauf": session.verlauf,
                "aktiv": session.aktiv}

    @router.post("/api/claude/sitzungen/{sid}/nachricht", dependencies=deps)
    async def message(sid: str, data: Annotated[dict, Body()]):
        session = assistant.sessions.get(sid)
        if session is None:
            raise HTTPException(status_code=404, detail="Chat nicht gefunden (Server neu "
                                "gestartet?). Bitte neuen Chat öffnen.")
        text = str(data.get("text", "")).strip()
        if not text:
            raise HTTPException(status_code=400, detail="Leere Nachricht")
        if len(text) > 20_000:
            raise HTTPException(status_code=400, detail="Nachricht ist zu lang")

        # Claude arbeitet in einer eigenen Aufgabe weiter, auch wenn das Fenster
        # geschlossen wird. Die Oberfläche liest nur mit.
        queue: asyncio.Queue = asyncio.Queue()

        async def pump():
            try:
                async for event in assistant.chat(session, text):
                    queue.put_nowait(event)
            except Exception as exc:  # pragma: no cover - Sicherheitsnetz
                queue.put_nowait({"type": "error", "text": f"Interner Fehler: {exc}"})
            finally:
                queue.put_nowait(None)

        task = asyncio.create_task(pump())
        assistant.tasks.add(task)
        task.add_done_callback(assistant.tasks.discard)

        async def events():
            while (event := await queue.get()) is not None:
                yield f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache",
                                          "X-Accel-Buffering": "no"})

    @router.get("/api/claude/aktivitaet", dependencies=deps)
    async def activity(seit: float = 0):
        return [a for a in assistant.activity if a["zeit"] > seit]

    return router
