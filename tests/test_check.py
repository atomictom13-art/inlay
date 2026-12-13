from dataclasses import replace

import httpx

from inlay.check import run_checks


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_all_ok(settings):
    s = replace(settings, anthropic_api_key="a")

    def handler(request):
        if "telnyx" in request.url.host:
            return httpx.Response(200, json={"data": [{"phone_number": "+4930000000001"}]})
        return httpx.Response(200, json={})

    async with _client(handler) as client:
        results = await run_checks(s, client, smtp=False)
    assert all(r.ok for r in results), [r.line() for r in results]
    assert any("Nummer +4930000000001" in r.name for r in results)


async def test_bad_keys_and_foreign_number(settings):
    def handler(request):
        if "telnyx" in request.url.host:
            return httpx.Response(200, json={"data": [{"phone_number": "+4999"}]})
        if "elevenlabs" in request.url.host:
            return httpx.Response(401)
        return httpx.Response(200, json={})

    async with _client(handler) as client:
        results = {r.name: r for r in await run_checks(settings, client, smtp=False)}
    assert results["Pflicht-Variablen"].ok is False  # ANTHROPIC_API_KEY fehlt
    assert results["Nummer +4930000000001 (beispiel-werkstatt)"].ok is False
    assert results["ElevenLabs + Stimme"].detail == "Schlüssel ungültig"
    assert results["Anthropic"].ok is None


async def test_unreachable(settings):
    def handler(request):
        raise httpx.ConnectError("down")

    async with _client(handler) as client:
        results = await run_checks(settings, client, smtp=False)
    assert any(r.name == "Telnyx" and r.ok is False for r in results)
