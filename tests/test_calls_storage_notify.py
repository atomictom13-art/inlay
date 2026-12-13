import json
import os
import time

from inlay.calls import CallRecord, Request, fallback_summary, transcript_from_messages
from inlay.notify import build_email, send_webhook, summarize
from inlay.storage import CallStore


def _record(tenant):
    rec = CallRecord(call_id="v3:abc/def", tenant_id=tenant.id, tenant_name=tenant.name,
                     anrufer="+491701234567")
    rec.add_request(Request("rueckruf", "Anna", "+491701234567", "Frage zur Rechnung"))
    rec.finish([
        {"role": "system", "content": "intern"},
        {"role": "assistant", "content": "Guten Tag"},
        {"role": "user", "content": [{"type": "text", "text": "Hallo, Rückruf bitte"}]},
        {"role": "assistant", "content": [{"type": "tool_use", "name": "x"}]},
    ])
    return rec


def test_transcript_only_spoken_text():
    out = transcript_from_messages([
        {"role": "user", "content": "  "},
        {"role": "user", "content": "Hi"},
        {"role": "tool", "content": "{}"},
    ])
    assert out == [{"rolle": "anrufer", "text": "Hi"}]


def test_record_finish_and_summary(tenant):
    rec = _record(tenant)
    assert [m["rolle"] for m in rec.verlauf] == ["agent", "anrufer"]
    assert "Rückruf: Anna" in fallback_summary(rec)
    assert rec.to_dict()["dauer_sekunden"] >= 0


async def test_summarize_without_key_uses_fallback(tenant, settings):
    rec = _record(tenant)
    assert (await summarize(rec, settings)).startswith("Rückruf: Anna")


def test_email(tenant):
    rec = _record(tenant)
    rec.zusammenfassung = "Bitte Anna zurückrufen."
    msg = build_email(rec, tenant, "inlay@example.de")
    assert msg["To"] == "team@beispiel-werkstatt.de"
    assert "Rückruf von +491701234567" in msg["Subject"]
    body = msg.get_content()
    assert "Bitte Anna zurückrufen." in body and "Anrufer: Hallo, Rückruf bitte" in body


def test_store_save_list_purge(tenant, tmp_path):
    store = CallStore(tmp_path, retention_days=30)
    path = store.save(_record(tenant))
    assert "/" not in path.name and path.exists()
    assert store.list(tenant.id)[0]["anliegen"][0]["name"] == "Anna"
    old = time.time() - 31 * 86400
    os.utime(path, (old, old))
    assert store.purge() == 1
    assert store.list(tenant.id) == []


async def test_webhook(tenant):
    import httpx

    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200)

    tenant.webhooks = ["https://kunde.example/hook"]
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await send_webhook(_record(tenant), tenant, client)
    assert seen["body"]["event"] == "call.completed"
    assert seen["body"]["call"]["anliegen"][0]["art"] == "rueckruf"


async def test_webhook_signed_multiple_and_retry(tenant, monkeypatch):
    import httpx

    from inlay.notify import sign_webhook

    calls = []

    def handler(request):
        calls.append(request)
        if str(request.url).endswith("/flaky") and len(
            [c for c in calls if str(c.url).endswith("/flaky")]
        ) == 1:
            return httpx.Response(503)
        return httpx.Response(200)

    monkeypatch.setenv("KUNDE_SECRET", "s3cret")
    monkeypatch.setattr("inlay.notify.asyncio.sleep", _no_sleep)
    tenant.webhooks = ["https://a.example/hook", "https://b.example/flaky"]
    tenant.webhook_secret_env = "KUNDE_SECRET"
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await send_webhook(_record(tenant), tenant, client)
    assert len(calls) == 3  # b wurde nach 503 nochmal versucht
    first = calls[0]
    ts = first.headers["x-inlay-timestamp"]
    assert first.headers["x-inlay-signature"] == sign_webhook("s3cret", ts, first.content)


async def test_webhook_client_error_not_retried(tenant):
    import httpx

    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(404)

    tenant.webhooks = ["https://a.example/hook"]
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert not await send_webhook(_record(tenant), tenant, client)
    assert len(calls) == 1


async def _no_sleep(_seconds):
    return None


def test_details_in_fallback_summary(tenant):
    from inlay.calls import CallRecord, Request, fallback_summary

    record = CallRecord(call_id="c", tenant_id=tenant.id, tenant_name=tenant.name)
    record.add_request(Request(art="reservierung", name="Anna", telefon="+49170",
                               beschreibung="Tisch", details={"Personen": "4"}))
    assert "Personen: 4" in fallback_summary(record)
