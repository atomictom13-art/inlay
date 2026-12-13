"""HTTP- und WebSocket-Server: nimmt Anrufe von Telnyx an und zeigt ein kleines Dashboard."""

from __future__ import annotations

import asyncio
import hmac
import html
import json
import os
import re
from contextlib import asynccontextmanager, suppress
from urllib.parse import parse_qs

import yaml
from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from loguru import logger

from . import telnyx_api
from .config import Settings, load_settings
from .storage import CallStore
from .tenants import TenantError, TenantRegistry, normalize_number

UNKNOWN_NUMBER_TEXT = (
    "Diese Nummer ist leider noch nicht eingerichtet. Bitte versuchen Sie es später erneut."
)


def _same(a: str, b: str) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(a.encode(), b.encode())


async def _purge_loop(store: CallStore) -> None:
    while True:
        removed = await asyncio.to_thread(store.purge)
        if removed:
            logger.info(f"{removed} alte Anrufe gelöscht (Aufbewahrungsfrist)")
        await asyncio.sleep(6 * 3600)


def create_app(
    settings: Settings | None = None,
    registry: TenantRegistry | None = None,
    store: CallStore | None = None,
    call_runner=None,
) -> FastAPI:
    settings = settings or load_settings()
    # In einer Liste, damit /admin/neu-laden die Betriebe ohne Neustart austauschen kann.
    current = [registry or TenantRegistry.load(settings.tenants_dir)]
    store = store or CallStore(settings.data_dir, settings.retention_days)
    if call_runner is None:
        from .bot import run_call as call_runner

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        missing = settings.missing_for_calls()
        if missing:
            logger.warning(f"Für echte Anrufe fehlen noch: {', '.join(missing)}")
        demo = os.getenv("INLAY_DEMO", "").lower() in ("1", "true", "ja")
        if demo and not len(current[0]):
            # Testserver ohne Betriebe: Beispiel-Pizzeria anlegen, damit man sofort testen kann
            try:
                await _app.state.zentrale.load_example()
                logger.info("Demo: Beispiel-Pizzeria angelegt")
            except Exception as exc:  # pragma: no cover - nur Komfort
                logger.warning(f"Demo-Beispiel ging nicht: {exc}")
        logger.info(f"{len(current[0])} Betrieb(e) geladen")
        task = asyncio.create_task(_purge_loop(store))
        yield
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

    app = FastAPI(title="INLAY", lifespan=lifespan)

    @app.get("/health")
    async def health():
        return {
            "ok": True,
            "betriebe": len(current[0]),
            "fehlende_variablen": settings.missing_for_calls(),
        }

    @app.post("/telnyx/texml")
    async def texml(request: Request):
        body = await request.body()
        if settings.telnyx_public_key and not telnyx_api.verify_signature(
            settings.telnyx_public_key,
            body,
            request.headers.get("telnyx-signature-ed25519"),
            request.headers.get("telnyx-timestamp"),
        ):
            raise HTTPException(status_code=401, detail="Ungültige Signatur")

        fields: dict[str, str] = {}
        if request.headers.get("content-type", "").startswith("application/json"):
            with suppress(ValueError):
                data = json.loads(body or b"{}")
                payload = data.get("data", {}).get("payload", data)
                fields = {k: str(v) for k, v in payload.items() if isinstance(v, str | int)}
        else:
            fields = {k: v[0] for k, v in parse_qs(body.decode("utf-8", "replace")).items()}

        to_number = fields.get("To") or fields.get("to") or ""
        if not to_number:
            # Keine Zielnummer im Webhook: Betrieb wird am WebSocket anhand der Nummer bestimmt.
            xml = telnyx_api.stream_texml(settings.public_host, "", settings.stream_token)
            return Response(xml, media_type="text/xml")
        tenant = current[0].by_number(to_number)
        if tenant is None:
            logger.warning(f"Anruf an unbekannte Nummer {normalize_number(to_number)!r}")
            return Response(telnyx_api.say_texml(UNKNOWN_NUMBER_TEXT), media_type="text/xml")
        xml = telnyx_api.stream_texml(settings.public_host, tenant.id, settings.stream_token)
        return Response(xml, media_type="text/xml")

    @app.websocket("/ws")
    async def media_stream(websocket: WebSocket):
        token = websocket.query_params.get("token", "")
        if not _same(token, settings.stream_token):
            await websocket.close(code=1008)
            return
        tenant = current[0].by_id(websocket.query_params.get("tenant", ""))
        await websocket.accept()

        from pipecat.runner.utils import parse_telephony_websocket

        transport_type, call_data = await parse_telephony_websocket(websocket)
        if transport_type != "telnyx":
            logger.error(f"Unerwarteter Anbieter am WebSocket: {transport_type}")
            await websocket.close(code=1003)
            return
        tenant = tenant or current[0].by_number(call_data.to_number or "")
        if tenant is None:
            logger.error(f"Kein Betrieb für Anruf an {call_data.to_number!r}")
            await websocket.close(code=1008)
            return
        await call_runner(websocket, tenant, call_data, settings, store)

    @app.post("/admin/neu-laden")
    async def reload_tenants(token: str = ""):
        """Liest tenants/ neu ein. Bei einem Fehler bleiben die alten Betriebe aktiv."""
        if not _same(token, settings.admin_token):
            raise HTTPException(status_code=401, detail="Kein Zugriff")
        try:
            fresh = await asyncio.to_thread(TenantRegistry.load, settings.tenants_dir)
        except (TenantError, OSError, yaml.YAMLError) as exc:
            logger.error(f"Neu laden fehlgeschlagen, alte Betriebe bleiben aktiv: {exc}")
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        current[0] = fresh
        logger.info(f"Betriebe neu geladen: {len(fresh)}")
        return {"ok": True, "betriebe": sorted(t.id for t in fresh.all())}

    @app.get("/betriebe/{tenant_id}/anrufe", response_class=HTMLResponse)
    async def dashboard(tenant_id: str, token: str = ""):
        if not _same(token, settings.admin_token):
            raise HTTPException(status_code=401, detail="Kein Zugriff")
        tenant = current[0].by_id(tenant_id)
        if tenant is None:
            raise HTTPException(status_code=404, detail="Unbekannter Betrieb")
        return render_dashboard(tenant.name, store.list(tenant_id))

    @app.get("/abrechnung/{monat}")
    async def billing(monat: str, token: str = ""):
        if not _same(token, settings.admin_token):
            raise HTTPException(status_code=401, detail="Kein Zugriff")
        if not re.fullmatch(r"\d{4}-\d{2}", monat):
            raise HTTPException(status_code=400, detail="Monat als JJJJ-MM angeben")
        from .billing import invoice

        return [invoice(t, monat, store.usage(t.id, monat)).to_dict() for t in current[0].all()]

    # Steuerzentrale (Web-Oberfläche mit Claude) unter /zentrale
    from .zentrale.agent import Assistant
    from .zentrale.api import create_router
    from .zentrale.service import Zentrale

    zentrale = Zentrale(settings, current, store)
    assistant = Assistant(zentrale, settings.anthropic_api_key)
    app.state.zentrale = zentrale
    app.state.assistant = assistant
    app.include_router(create_router(zentrale, assistant, settings.admin_token))

    @app.get("/", include_in_schema=False)
    async def root():
        return RedirectResponse("/zentrale")

    return app


def render_dashboard(tenant_name: str, calls: list[dict]) -> str:
    rows = []
    for call in calls:
        anliegen = "<br>".join(
            html.escape(
                f"{a['art']}: {a['name']}, {a['telefon']} – {a['beschreibung']}"
                + "".join(f"; {k}: {v}" for k, v in (a.get("details") or {}).items())
            )
            for a in call.get("anliegen", [])
        ) or "–"
        secs = call.get("dauer_sekunden", 0)
        when = call.get("beginn", "")[:16].replace("T", " ")
        summary = html.escape(call.get("zusammenfassung", "")).replace("\n", "<br>")
        rows.append(
            "<tr>"
            f"<td>{html.escape(when)}</td>"
            f"<td>{html.escape(call.get('anrufer', ''))}</td>"
            f"<td>{secs // 60}:{secs % 60:02d}</td>"
            f"<td>{anliegen}</td>"
            f"<td>{summary}</td>"
            "</tr>"
        )
    body = "".join(rows) or '<tr><td colspan="5">Noch keine Anrufe.</td></tr>'
    return f"""<!doctype html>
<html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>INLAY – {html.escape(tenant_name)}</title>
<style>
body{{font-family:system-ui,sans-serif;margin:16px;color:#1a1a1a;background:#fafafa}}
table{{border-collapse:collapse;width:100%;background:#fff}}
th,td{{border-bottom:1px solid #e5e5e5;padding:8px;text-align:left;
vertical-align:top;font-size:14px}}
th{{background:#f0f0f0}}
</style></head><body>
<h1>Anrufe: {html.escape(tenant_name)}</h1>
<table><thead><tr><th>Zeit (UTC)</th><th>Anrufer</th><th>Dauer</th><th>Anliegen</th>
<th>Zusammenfassung</th></tr></thead><tbody>{body}</tbody></table>
</body></html>"""


def main() -> None:
    import os
    import sys

    import uvicorn
    from dotenv import load_dotenv

    load_dotenv()
    # Standard INFO: DEBUG würde Gesprächsinhalte ins Log schreiben (DSGVO).
    logger.remove()
    logger.add(sys.stderr, level=os.getenv("LOG_LEVEL", "INFO").upper())
    uvicorn.run(
        create_app(),
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8000")),
        ws_ping_interval=None,
    )


if __name__ == "__main__":
    main()
