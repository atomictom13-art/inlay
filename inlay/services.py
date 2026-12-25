"""Erzeugt die KI-Dienste (Spracherkennung, Claude, Stimme) aus den Einstellungen."""

from __future__ import annotations

from pipecat.services.anthropic.llm import AnthropicLLMService
from pipecat.services.elevenlabs.tts import ElevenLabsTTSService
from pipecat.transcriptions.language import Language

from .config import Settings
from .speech import speakable_transform
from .tenants import Tenant


def make_stt(settings: Settings, tenant: Tenant):
    if settings.stt_provider == "deepgram":
        from pipecat.services.deepgram.stt import DeepgramSTTService

        return DeepgramSTTService(
            api_key=settings.deepgram_api_key,
            settings=DeepgramSTTService.Settings(model="nova-3", language=Language.DE),
        )
    if settings.stt_provider != "soniox":
        raise ValueError(f"Unbekannter STT_PROVIDER: {settings.stt_provider} (soniox|deepgram)")

    from pipecat.services.soniox.stt import SonioxSTTService

    context = stt_context(tenant)
    return SonioxSTTService(
        api_key=settings.soniox_api_key,
        settings=SonioxSTTService.Settings(
            language_hints=[Language.DE],
            context=context[:2000],
        ),
    )


def stt_context(tenant: Tenant) -> str:
    """Wörter, die in Anrufen vorkommen: Name, Branche, Ort, Leistungen, Fragen.

    Damit erkennt die Spracherkennung Fachbegriffe und Eigennamen viel besser
    (z. B. "Balayage", "HU", "Margherita").
    """
    parts = [f"Telefonat mit {tenant.name}", tenant.branche, tenant.adresse]
    parts += tenant.leistungen[:30]
    parts += [item.frage for item in tenant.faq[:20]]
    return ". ".join(p for p in parts if p)[:2000]


def make_llm(settings: Settings, system_prompt: str) -> AnthropicLLMService:
    return AnthropicLLMService(
        api_key=settings.anthropic_api_key,
        settings=AnthropicLLMService.Settings(
            model=settings.anthropic_model,
            system_instruction=system_prompt,
            max_tokens=400,
            # Kurze Antworten, schnell: niedrige Denktiefe reicht fürs Telefon.
            effort="low",
            # Systemprompt + Werkzeuge werden zwischengespeichert: billiger und schneller.
            enable_prompt_caching=True,
        ),
    )


def make_tts(settings: Settings, tenant: Tenant) -> ElevenLabsTTSService:
    return ElevenLabsTTSService(
        api_key=settings.elevenlabs_api_key,
        settings=ElevenLabsTTSService.Settings(
            voice=tenant.voice_id or settings.elevenlabs_voice_id,
            model=settings.elevenlabs_model,
            language=Language.DE,
            stability=settings.elevenlabs_stability,
            similarity_boost=settings.elevenlabs_similarity,
        ),
        # Zahlen, Uhrzeiten, Telefonnummern und Abkürzungen gut vorlesbar machen.
        text_transforms=[("*", speakable_transform)],
    )
