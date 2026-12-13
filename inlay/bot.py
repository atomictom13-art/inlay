"""Ein Anruf: Audio von Telnyx → Spracherkennung → Claude → Stimme → zurück zu Telnyx."""

from __future__ import annotations

import httpx
from fastapi import WebSocket
from loguru import logger
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import TTSSpeakFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.serializers.telnyx import TelnyxFrameSerializer
from pipecat.transports.websocket.fastapi import (
    FastAPIWebsocketParams,
    FastAPIWebsocketTransport,
)
from pipecat.workers.runner import WorkerRunner

from . import telnyx_api
from .calendar_google import CalendarError, GoogleCalendar, ServiceAccountAuth
from .calls import CallRecord
from .config import Settings
from .notify import deliver
from .prompt import build_system_prompt
from .services import make_llm, make_stt, make_tts
from .storage import CallStore
from .tenants import Tenant
from .tools import CallTools

IDLE_PROMPT = "Sind Sie noch dran?"
IDLE_GOODBYE = "Ich höre Sie leider nicht mehr. Rufen Sie gern noch einmal an. Auf Wiederhören!"

_http: httpx.AsyncClient | None = None
_calendar: GoogleCalendar | None = None


def get_calendar(settings: Settings) -> GoogleCalendar | None:
    """Ein gemeinsamer Google-Kalender-Zugang für alle Anrufe (Token wird wiederverwendet)."""
    global _http, _calendar
    if not settings.google_service_account_file:
        return None
    if _calendar is None:
        try:
            _http = _http or httpx.AsyncClient(timeout=10)
            auth = ServiceAccountAuth.from_file(settings.google_service_account_file, _http)
            _calendar = GoogleCalendar(auth, _http)
        except (OSError, ValueError, CalendarError) as exc:
            logger.error(f"Google-Dienstkonto nicht nutzbar: {exc}")
            return None
    return _calendar


async def run_call(
    websocket: WebSocket,
    tenant: Tenant,
    call_data,
    settings: Settings,
    store: CallStore,
) -> CallRecord:
    """Führt ein komplettes Telefonat und gibt danach den Anrufdatensatz zurück."""
    call_id = call_data["call_id"] or call_data["stream_id"] or "unbekannt"
    record = CallRecord(
        call_id=call_id,
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        anrufer=call_data.from_number or "",
        angerufen=call_data.to_number or "",
    )
    logger.info(f"[{tenant.id}] Anruf {call_id} von {record.anrufer}")

    serializer = TelnyxFrameSerializer(
        stream_id=call_data["stream_id"],
        call_control_id=call_data["call_id"],
        outbound_encoding=call_data.outbound_encoding or "PCMU",
        inbound_encoding="PCMU",
        api_key=settings.telnyx_api_key,
    )
    transport = FastAPIWebsocketTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            add_wav_header=False,
            serializer=serializer,
            session_timeout=settings.max_call_minutes * 60,
        ),
    )

    async def transfer(number: str) -> bool:
        # Nach einer Weiterleitung darf unser Pipeline-Ende den Anruf nicht auflegen.
        serializer._params.auto_hang_up = False
        ok = await telnyx_api.transfer_call(settings.telnyx_api_key, call_id, number)
        if not ok:
            serializer._params.auto_hang_up = True
        return ok

    calendar = get_calendar(settings) if tenant.kalender else None
    tools = CallTools(tenant=tenant, record=record, transfer=transfer, calendar=calendar)
    stt = make_stt(settings, tenant)
    llm = make_llm(settings, build_system_prompt(
        tenant, calendar=tools.calendar_enabled, caller=record.anrufer
    ))
    tts = make_tts(settings, tenant)

    context = LLMContext(tools=tools.schemas())
    user_aggregator, assistant_aggregator = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(
            vad_analyzer=SileroVADAnalyzer(),
            user_idle_timeout=settings.idle_seconds,
        ),
    )

    pipeline = Pipeline([
        transport.input(),
        stt,
        user_aggregator,
        llm,
        tts,
        transport.output(),
        assistant_aggregator,
    ])
    worker = PipelineWorker(
        pipeline,
        params=PipelineParams(
            enable_metrics=True,
            enable_usage_metrics=True,
            audio_in_sample_rate=8000,
            audio_out_sample_rate=8000,
        ),
    )
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)

    @transport.event_handler("on_client_connected")
    async def on_connected(_transport, _client):
        # Feste Begrüßung mit KI-Hinweis: sofort, ohne auf Claude zu warten.
        await worker.queue_frames([TTSSpeakFrame(tenant.begruessung)])

    idle_count = 0

    @user_aggregator.event_handler("on_user_turn_started")
    async def on_user_spoke(_aggregator, _strategy):
        nonlocal idle_count
        idle_count = 0

    @user_aggregator.event_handler("on_user_turn_idle")
    async def on_idle(_aggregator):
        # Anrufer sagt nichts mehr: einmal nachfragen, beim zweiten Mal freundlich auflegen.
        nonlocal idle_count
        idle_count += 1
        if idle_count == 1:
            await worker.queue_frames([TTSSpeakFrame(IDLE_PROMPT)])
        else:
            await worker.queue_frames([TTSSpeakFrame(IDLE_GOODBYE)])
            await worker.end(reason="anrufer_still")

    @transport.event_handler("on_client_disconnected")
    async def on_disconnected(_transport, _client):
        await runner.cancel()

    @transport.event_handler("on_session_timeout")
    async def on_timeout(_transport, _client):
        logger.warning(f"[{tenant.id}] Anruf {call_id} hat die Höchstdauer erreicht")
        await runner.cancel()

    try:
        await runner.run()
    finally:
        record.finish(context.get_messages())
        store.save(record)
        store.add_usage(record)
        try:
            await deliver(record, tenant, settings)
        finally:
            store.save(record)
        logger.info(
            f"[{tenant.id}] Anruf {call_id} beendet nach {record.dauer_sekunden}s, "
            f"{len(record.anliegen)} Anliegen"
        )
    return record
