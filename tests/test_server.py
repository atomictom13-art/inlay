import json

import pytest
import yaml
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from inlay.server import create_app
from inlay.storage import CallStore
from inlay.tenants import TenantRegistry


@pytest.fixture
def app_and_calls(settings, tenant):
    calls = []

    async def fake_runner(websocket, tenant, call_data, settings, store):
        calls.append((tenant.id, call_data))
        await websocket.close()

    app = create_app(settings, TenantRegistry([tenant]),
                     CallStore(settings.data_dir), call_runner=fake_runner)
    return app, calls


def test_health(app_and_calls):
    app, _ = app_and_calls
    with TestClient(app) as client:
        data = client.get("/health").json()
    assert data["ok"] and data["betriebe"] == 1
    assert data["fehlende_variablen"] == ["ANTHROPIC_API_KEY"]


def test_texml_known_number(app_and_calls):
    app, _ = app_and_calls
    with TestClient(app) as client:
        r = client.post("/telnyx/texml", data={"To": "+4930000000001", "From": "+49170"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/xml")
    assert "wss://inlay.example.de/ws?tenant=beispiel-werkstatt&amp;token=geheim-stream" in r.text


def test_texml_json_body(app_and_calls):
    app, _ = app_and_calls
    with TestClient(app) as client:
        r = client.post("/telnyx/texml", json={"data": {"payload": {"to": "+4930000000001"}}})
    assert "<Stream" in r.text


def test_texml_unknown_number(app_and_calls):
    app, _ = app_and_calls
    with TestClient(app) as client:
        r = client.post("/telnyx/texml", data={"To": "+4999"})
    assert "<Say" in r.text and "<Stream" not in r.text


def test_texml_signature_required(settings, tenant):
    from dataclasses import replace

    app = create_app(replace(settings, telnyx_public_key="AAAA"), TenantRegistry([tenant]),
                     CallStore(settings.data_dir), call_runner=None)
    with TestClient(app) as client:
        assert client.post("/telnyx/texml", data={"To": "+4930000000001"}).status_code == 401


def _telnyx_handshake(ws, to="+4930000000001"):
    ws.send_text(json.dumps({"event": "connected", "version": "1.0.0"}))
    ws.send_text(json.dumps({
        "event": "start",
        "sequence_number": "1",
        "stream_id": "stream-1",
        "start": {
            "call_control_id": "v3:call-1",
            "from": "+491701234567",
            "to": to,
            "media_format": {"encoding": "PCMU", "sample_rate": 8000, "channels": 1},
        },
    }))


def test_websocket_runs_call(app_and_calls):
    app, calls = app_and_calls
    with TestClient(app) as client:
        with client.websocket_connect("/ws?tenant=beispiel-werkstatt&token=geheim-stream") as ws:
            _telnyx_handshake(ws)
            with pytest.raises(WebSocketDisconnect):
                ws.receive_text()
    tenant_id, call_data = calls[0]
    assert tenant_id == "beispiel-werkstatt"
    assert call_data["call_id"] == "v3:call-1"
    assert call_data.from_number == "+491701234567"
    assert call_data.outbound_encoding == "PCMU"


def test_websocket_finds_tenant_by_number(app_and_calls):
    app, calls = app_and_calls
    with TestClient(app) as client:
        with client.websocket_connect("/ws?token=geheim-stream") as ws:
            _telnyx_handshake(ws)
            with pytest.raises(WebSocketDisconnect):
                ws.receive_text()
    assert calls[0][0] == "beispiel-werkstatt"


def test_websocket_rejects_wrong_token(app_and_calls):
    app, calls = app_and_calls
    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws?tenant=beispiel-werkstatt&token=falsch") as ws:
                ws.receive_text()
    assert calls == []


def test_dashboard(app_and_calls, settings, tenant):
    from inlay.calls import CallRecord, Request

    app, _ = app_and_calls
    rec = CallRecord(call_id="c", tenant_id=tenant.id, tenant_name=tenant.name, anrufer="+49170")
    rec.add_request(Request("rueckruf", "Anna <b>", "+49170", "Test"))
    rec.finish([])
    CallStore(settings.data_dir).save(rec)
    with TestClient(app) as client:
        assert client.get("/betriebe/beispiel-werkstatt/anrufe").status_code == 401
        r = client.get("/betriebe/beispiel-werkstatt/anrufe?token=geheim-admin")
    assert r.status_code == 200 and "Anna &lt;b&gt;" in r.text


def test_texml_without_to_number_streams_anyway(app_and_calls):
    app, _ = app_and_calls
    with TestClient(app) as client:
        r = client.post("/telnyx/texml", data={"From": "+49170"})
    assert "<Stream" in r.text and "tenant=&amp;" in r.text


def test_billing_endpoint(app_and_calls, settings, tenant):
    from inlay.calls import CallRecord

    app, _ = app_and_calls
    rec = CallRecord(call_id="c", tenant_id=tenant.id, tenant_name=tenant.name,
                     beginn="2026-12-02T10:00:00+00:00")
    rec.ende = "2026-12-02T10:10:00+00:00"
    CallStore(settings.data_dir).add_usage(rec)
    with TestClient(app) as client:
        assert client.get("/abrechnung/2026-12").status_code == 401
        assert client.get("/abrechnung/dez?token=geheim-admin").status_code == 400
        data = client.get("/abrechnung/2026-12?token=geheim-admin").json()
    assert data[0]["minuten"] == 10 and data[0]["summe_netto"] == "149.00"


def test_reload_tenants(settings, tmp_path, raw_tenant):
    import shutil

    from fastapi.testclient import TestClient

    from inlay.server import create_app

    tenants = tmp_path / "t"
    tenants.mkdir()
    shutil.copy(settings.tenants_dir / "beispiel-werkstatt.yaml", tenants)
    from dataclasses import replace

    s = replace(settings, tenants_dir=tenants)

    async def runner(*_a):
        return None

    client = TestClient(create_app(settings=s, call_runner=runner))
    assert client.post("/admin/neu-laden?token=falsch").status_code == 401

    raw_tenant.update(id="zweiter", telefonnummern=["+4930999999"])
    (tenants / "zweiter.yaml").write_text(yaml.safe_dump(raw_tenant), "utf-8")
    res = client.post("/admin/neu-laden?token=geheim-admin")
    assert res.json() == {"ok": True, "betriebe": ["beispiel-werkstatt", "zweiter"]}
    assert client.get("/health").json()["betriebe"] == 2

    (tenants / "kaputt.yaml").write_text("id: x\nname: y\n", "utf-8")
    res = client.post("/admin/neu-laden?token=geheim-admin")
    assert res.status_code == 400 and "Pflichtfeld" in res.json()["detail"]
    assert client.get("/health").json()["betriebe"] == 2  # alte bleiben aktiv
