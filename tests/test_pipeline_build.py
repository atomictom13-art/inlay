"""Baut die echten Pipecat-Dienste (ohne Netzwerk), um API-Brüche früh zu finden."""

from pipecat.processors.aggregators.llm_context import LLMContext

from inlay.calls import CallRecord
from inlay.prompt import build_system_prompt
from inlay.services import make_llm, make_stt, make_tts
from inlay.tools import CallTools


def test_services_and_context_build(settings, tenant):
    from dataclasses import replace

    record = CallRecord(call_id="c", tenant_id=tenant.id, tenant_name=tenant.name)
    tools = CallTools(tenant, record)
    assert make_stt(settings, tenant) is not None
    assert make_stt(replace(settings, stt_provider="deepgram", deepgram_api_key="d"), tenant)
    assert make_llm(settings, build_system_prompt(tenant)) is not None
    assert make_tts(settings, tenant) is not None
    context = LLMContext(tools=tools.schemas())
    assert context is not None
