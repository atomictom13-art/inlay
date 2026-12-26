"""Tests für den Live-Test, den Entwurf aus einer Beschreibung und die Beispiel-Pizzeria."""

import json
import shutil
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient

from inlay.server import create_app
from inlay.storage import CallStore
from inlay.tenants import TenantRegistry, parse_tenant
from inlay.zentrale import livetest
from inlay.zentrale.service import Zentrale, ZentraleError

ROOT = Path(__file__).resolve().parent.parent
PIZZA = yaml.safe_load((ROOT / "beispiele" / "pizzeria-roma.yaml").read_text("utf-8"))


def _text(t):
    return SimpleNamespace(type="text", text=t)


def _tool(id_, name, args):
    return SimpleNamespace(type="tool_use", id=id_, name=name, input=args)


class FakeClient:
    """Gibt vorbereitete Antworten zurück und merkt sich jede Anfrage."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []
        self.messages = self

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(content=self.replies.pop(0))

    def stream(self, **kwargs):
        self.calls.append(kwargs)
        return FakeStream(self.replies.pop(0))


class FakeStream:
    """Wie ``client.messages.stream``: Text kommt in kleinen Stücken."""

    def __init__(self, content):
        self.content = content

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def __aiter__(self):
        for block in self.content:
            if block.type == "text":
                for i in range(0, len(block.text), 7):
                    yield SimpleNamespace(type="text", text=block.text[i:i + 7])

    async def get_final_message(self):
        return SimpleNamespace(content=self.content)


@pytest.fixture
def tenants_dir(tmp_path):
    folder = tmp_path / "tenants"
    folder.mkdir()
    shutil.copy(ROOT / "tests" / "tenants" / "beispiel-werkstatt.yaml", folder)
    return folder


@pytest.fixture
def zsettings(settings, tenants_dir, tmp_path):
    return replace(settings, tenants_dir=tenants_dir, data_dir=tmp_path / "data")


@pytest.fixture
def zentrale(zsettings):
    ref = [TenantRegistry.load(zsettings.tenants_dir)]
    return Zentrale(zsettings, ref, CallStore(zsettings.data_dir), ROOT / "vorlagen")


# ------------------------------------------------------------ Beispiel
def test_example_is_valid():
    tenant = parse_tenant(dict(PIZZA), source="Beispiel")
    assert "KI" in tenant.begruessung
    assert "Margherita" in tenant.wissen


async def test_load_example_once(zentrale):
    first = await zentrale.load_example()
    assert first["id"] == "pizzeria-roma"
    assert zentrale.registry.by_id("pizzeria-roma").name == "Pizzeria Roma"
    again = await zentrale.load_example()
    assert again["id"] == "pizzeria-roma" and "schon" in again["hinweis"]


async def test_create_from_data_picks_free_id(zentrale):
    data = dict(PIZZA, telefonnummern=["+4930000000777"], geheim="x")
    await zentrale.create_from_data(data)
    second = await zentrale.create_from_data(dict(data, telefonnummern=["+4930000000778"]))
    assert second["id"] == "pizzeria-roma-2"
    with pytest.raises(ZentraleError):
        await zentrale.create_from_data({"name": "Ohne alles"})


# ------------------------------------------------------------ Live-Test
async def test_run_turn_cart_and_request(zsettings):
    tenant = parse_tenant(dict(PIZZA), source="Beispiel")
    client = FakeClient(
        [_text("Perfetto, eine Margherita."),
         _tool("t1", "warenkorb", {"positionen": [
             {"name": "Margherita", "menge": 2, "einzelpreis": 8.5},
             {"name": "", "menge": 1}, "kaputt"], "art": "abholung", "uhrzeit": "19:30"})],
        [_tool("t2", "anliegen_erfassen", {
            "art": "bestellung", "name": "Max Weber", "telefon": "0170 1234567",
            "beschreibung": "2x Margherita zum Abholen um 19:30",
            "details": {"Gewünschte Uhrzeit": "19:30"}})],
        [_text("Danke, Herr Weber, bis gleich!")],
    )
    result = await livetest.run_turn(zsettings, tenant, [
        {"rolle": "anrufer", "text": "Zwei Margherita zum Abholen bitte"}], client=client)

    cart = next(e for e in result["ereignisse"] if e["art"] == "warenkorb")
    assert cart["summe"] == 17.0 and cart["lieferart"] == "abholung"
    assert len(cart["positionen"]) == 1
    request = next(e for e in result["ereignisse"] if e["art"] == "anliegen")
    assert request["name"] == "Max Weber"
    assert "Perfetto" in result["antwort"] and "Weber" in result["antwort"]
    assert result["beendet"] is False
    # Systemprompt enthält die Speisekarte und den Live-Hinweis, Werkzeuge sind die echten
    call = client.calls[0]
    system = call["system"][0]["text"]
    assert "Margherita" in system and "warenkorb" in system
    assert call["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert result["dauer_ms"] >= 0
    assert {"anliegen_erfassen", "warenkorb"} <= {t["name"] for t in call["tools"]}
    assert call["messages"][1]["content"] == tenant.begruessung


def test_split_ready_keeps_abbreviations_together():
    ready, rest = livetest._split_ready("Gerne, das ist z. B. am 3. Mai möglich. Und dann")
    assert ready == ["Gerne, das ist z. B. am 3. Mai möglich."] and rest == " Und dann"
    ready, rest = livetest._split_ready("Ja. Gerne, was darf es sein? ")
    assert ready == ["Ja. Gerne, was darf es sein?"]
    assert livetest._split_ready("Eine Pizza kostet 9.50 Euro")[0] == []


async def test_stream_turn_speaks_before_tools(zsettings):
    tenant = parse_tenant(dict(PIZZA), source="Beispiel")
    client = FakeClient(
        [_text("Sehr gerne, ich notiere das. Einen Moment bitte."),
         _tool("t1", "warenkorb", {"positionen": [
             {"name": "Margherita", "menge": 1, "einzelpreis": 8.5}]})],
        [_text("Möchten Sie abholen oder liefern lassen?")],
    )
    items = [i async for i in livetest.stream_turn(zsettings, tenant, [
        {"rolle": "anrufer", "text": "Eine Margherita"}], client=client)]
    kinds = [i["typ"] for i in items]
    assert kinds == ["satz", "satz", "ereignis", "satz", "fertig"]
    assert items[0]["text"] == "Sehr gerne, ich notiere das."
    assert items[2]["ereignis"]["art"] == "warenkorb"
    assert items[-1]["erste_ms"] >= 0 and "liefern" in items[-1]["antwort"]


async def test_interrupted_turn_is_marked(zsettings):
    tenant = parse_tenant(dict(PIZZA), source="Beispiel")
    client = FakeClient([_text("Alles klar.")])
    await livetest.run_turn(zsettings, tenant, [
        {"rolle": "anrufer", "text": "Hallo"},
        {"rolle": "agent", "text": "Gerne, wir haben", "unterbrochen": True},
        {"rolle": "anrufer", "text": "Nur eine Cola"}], client=client)
    agent_turn = client.calls[0]["messages"][3]["content"]
    assert "unterbrochen" in agent_turn


async def test_run_turn_needs_caller_text(zsettings):
    tenant = parse_tenant(dict(PIZZA), source="Beispiel")
    with pytest.raises(ZentraleError, match="Anrufer"):
        await livetest.run_turn(zsettings, tenant, [], client=FakeClient())


# ------------------------------------------------------------ Entwurf
async def test_draft_tenant(zsettings):
    draft = {
        "id": "blumen-lotus", "name": "Blumen Lotus", "branche": "Blumenladen",
        "begruessung": "Guten Tag, Blumen Lotus, hier spricht der digitale Assistent, ich bin "
                       "eine KI. Wie kann ich helfen?",
        "oeffnungszeiten": {"mo": "09:00-18:00"}, "faq": [], "paket": "",
    }
    client = FakeClient([_text("Hier ist der Entwurf:\n" + json.dumps(draft))])
    data = await livetest.draft_tenant(zsettings, "Blumenladen Lotus in Hamburg, wir binden "
                                       "Sträuße.", "modell", client=client)
    assert data["paket"] == "basic" and data["telefonnummern"]
    assert "Blumenladen Lotus" in client.calls[0]["messages"][0]["content"]
    assert livetest.tenant_from_draft(data).name == "Blumen Lotus"


async def test_draft_errors(zsettings):
    with pytest.raises(ZentraleError, match="Sätzen"):
        await livetest.draft_tenant(zsettings, "kurz", "m", client=FakeClient())
    with pytest.raises(ZentraleError, match="keinen Entwurf"):
        await livetest.draft_tenant(zsettings, "Ein langer Text über einen Laden.", "m",
                                    client=FakeClient([_text("Leider nicht.")]))
    bad = json.dumps({"name": "X", "begruessung": "Hallo"})
    with pytest.raises(ZentraleError, match="nicht gültig"):
        await livetest.draft_tenant(zsettings, "Ein langer Text über einen Laden.", "m",
                                    client=FakeClient([_text(bad)]))


# ------------------------------------------------------------ Schnittstelle
@pytest.fixture
def client(zsettings):
    app = create_app(zsettings, TenantRegistry.load(zsettings.tenants_dir),
                     CallStore(zsettings.data_dir), call_runner=lambda *a: None)
    with TestClient(app) as c:
        c.post("/zentrale/api/anmelden", json={"passwort": "geheim-admin"})
        yield c


def test_api_example_and_livetest(client, monkeypatch):
    r = client.post("/zentrale/api/beispiel")
    assert r.status_code == 200, r.text
    detail = client.get("/zentrale/api/betriebe/pizzeria-roma").json()
    assert "Margherita" in detail["wissen_gesamt"]

    seen = {}

    async def fake_turn(settings, tenant, verlauf):
        seen["name"], seen["verlauf"] = tenant.name, verlauf
        return {"antwort": "Grazie!", "roh": "Grazie!", "ereignisse": [], "beendet": False}

    monkeypatch.setattr(livetest, "run_turn", fake_turn)
    r = client.post("/zentrale/api/livetest", json={
        "id": "pizzeria-roma", "verlauf": [{"rolle": "anrufer", "text": "Hallo"}]})
    assert r.json()["antwort"] == "Grazie!" and seen["name"] == "Pizzeria Roma"
    r = client.post("/zentrale/api/livetest", json={"entwurf": dict(PIZZA, name="Entwurf X"),
                                                    "verlauf": []})
    assert seen["name"] == "Entwurf X"
    assert client.post("/zentrale/api/livetest", json={"id": "gibtsnicht"}).status_code == 400


def test_api_livetest_stream(zsettings, monkeypatch):
    settings = replace(zsettings, anthropic_api_key="test")
    app = create_app(settings, TenantRegistry.load(settings.tenants_dir),
                     CallStore(settings.data_dir), call_runner=lambda *a: None)
    with TestClient(app) as client:
        client.post("/zentrale/api/anmelden", json={"passwort": "geheim-admin"})
        _check_stream(client, monkeypatch)


def _check_stream(client, monkeypatch):
    client.post("/zentrale/api/beispiel")

    async def fake_stream(settings, tenant, verlauf):
        yield {"typ": "satz", "text": "Gerne!"}
        yield {"typ": "fertig", "antwort": "Gerne!", "roh": "Gerne!", "beendet": False,
               "dauer_ms": 5, "erste_ms": 1}

    monkeypatch.setattr(livetest, "stream_turn", fake_stream)
    body = {"id": "pizzeria-roma", "verlauf": [{"rolle": "anrufer", "text": "Hallo"}]}
    r = client.post("/zentrale/api/livetest/stream", json=body)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    lines = [json.loads(x[6:]) for x in r.text.split("\n\n") if x.startswith("data: ")]
    assert [x["typ"] for x in lines] == ["satz", "fertig"]
    r = client.post("/zentrale/api/livetest/stream", json=dict(body, verlauf=[]))
    assert r.status_code == 400 and "Anrufer" in r.json()["detail"]


def test_api_save_draft_and_voice(client, monkeypatch):
    r = client.post("/zentrale/api/entwurf/speichern",
                    json={"daten": dict(PIZZA, id="Neue Pizzeria!", name="Neue Pizzeria")})
    assert r.status_code == 200, r.text
    assert r.json()["id"] == "neue-pizzeria"
    spoken = {}

    async def fake_speak(settings, text, voice_id="", info=None, **kw):
        spoken["text"] = text
        return b"ID3-mp3"

    monkeypatch.setattr(livetest, "speak", fake_speak)
    r = client.post("/zentrale/api/stimme", json={"text": "Buongiorno", "id": "neue-pizzeria"})
    assert r.content == b"ID3-mp3" and r.headers["content-type"] == "audio/mpeg"
    assert spoken["text"] == "Buongiorno"
    assert client.get("/zentrale/api/ich").json()["stimme_bereit"] is True


async def test_speak_without_key(zsettings):
    with pytest.raises(ZentraleError, match="ELEVENLABS"):
        await livetest.speak(replace(zsettings, elevenlabs_api_key=""), "Hallo")


def test_api_hear(client, monkeypatch):
    got = {}

    async def fake_transcribe(settings, audio, content_type="audio/webm"):
        got["audio"], got["type"] = audio, content_type
        return "Zwei Margherita bitte"

    monkeypatch.setattr(livetest, "transcribe", fake_transcribe)
    r = client.post("/zentrale/api/hoeren", content=b"RIFF....",
                    headers={"Content-Type": "audio/mp4"})
    assert r.json() == {"text": "Zwei Margherita bitte"}
    assert got == {"audio": b"RIFF....", "type": "audio/mp4"}
    assert client.get("/zentrale/api/ich").json()["hoeren_bereit"] is True


async def test_transcribe_checks(zsettings):
    with pytest.raises(ZentraleError, match="ELEVENLABS"):
        await livetest.transcribe(replace(zsettings, elevenlabs_api_key=""), b"x")
    with pytest.raises(ZentraleError, match="leer"):
        await livetest.transcribe(zsettings, b"")


def test_demo_loads_example(zsettings, tmp_path, monkeypatch):
    empty = tmp_path / "leer"
    empty.mkdir()
    settings = replace(zsettings, tenants_dir=empty)
    monkeypatch.setenv("INLAY_DEMO", "1")
    monkeypatch.chdir(ROOT)
    app = create_app(settings, TenantRegistry.load(empty), CallStore(settings.data_dir),
                     call_runner=lambda *a: None)
    with TestClient(app):
        assert app.state.zentrale.registry.by_id("pizzeria-roma") is not None


# ------------------------------------------------------------ Fehler sichtbar machen
REAL_CLIENT = livetest.httpx.AsyncClient


def _fake_http(monkeypatch, handler):
    real = REAL_CLIENT

    def factory(*args, **kwargs):
        kwargs["transport"] = livetest.httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(livetest.httpx, "AsyncClient", factory)


async def test_speak_retries_when_busy(zsettings, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return livetest.httpx.Response(429, json={"detail": {"status": "too_many"}})
        return livetest.httpx.Response(200, content=b"ID3-audio")

    _fake_http(monkeypatch, handler)
    assert await livetest.speak(zsettings, "Hallo") == b"ID3-audio"
    assert len(calls) == 2
    assert json.loads(calls[0].content)["voice_settings"]["stability"] == 0.4


@pytest.mark.parametrize("code,detail,expected", [
    (401, {"status": "missing_permissions", "message": "missing text_to_speech"}, "Recht"),
    (401, {"status": "invalid_api_key"}, "ungültig"),
    (404, {"status": "voice_not_found"}, "Voice-ID"),
    (401, {"status": "quota_exceeded"}, "Guthaben"),
    (402, {"status": "payment_required",
           "message": "Free users cannot use library voices"}, "Abo"),
])
async def test_speak_explains_errors(zsettings, monkeypatch, code, detail, expected):
    _fake_http(monkeypatch, lambda r: livetest.httpx.Response(code, json={"detail": detail}))
    with pytest.raises(ZentraleError, match=expected):
        await livetest.speak(zsettings, "Hallo")


async def test_check_reports_each_part(zsettings, monkeypatch):
    _fake_http(monkeypatch, lambda r: livetest.httpx.Response(404, json={"detail": {}}))
    ok = FakeClient()
    ok.replies = [[_text("ok")]]
    result = await livetest.check(zsettings, client=ok)
    assert result["claude"]["ok"] is True
    assert result["stimme"]["ok"] is False and "Voice-ID" in result["stimme"]["text"]
    assert result["hoeren"]["ok"] is True

    class Broken:
        messages = None

        def __init__(self):
            self.messages = self

        async def create(self, **kwargs):
            exc = RuntimeError("not found")
            exc.status_code = 404
            raise exc

    result = await livetest.check(zsettings, client=Broken())
    assert result["claude"]["ok"] is False and "Modell" in result["claude"]["text"]


async def test_speak_falls_back_to_default_voice(zsettings, monkeypatch):
    livetest._BROKEN_VOICES.clear()
    seen = []

    def handler(request):
        seen.append(request.url.path)
        if livetest.DEFAULT_VOICE_ID in request.url.path:
            return livetest.httpx.Response(200, content=b"ID3-sarah")
        return livetest.httpx.Response(404, json={"detail": {"status": "voice_not_found"}})

    _fake_http(monkeypatch, handler)
    info = {}
    assert await livetest.speak(zsettings, "Hallo", info=info) == b"ID3-sarah"
    assert "Voice-ID" in info["ersatz"]
    # zweiter Satz geht direkt an die Standardstimme
    seen.clear()
    assert await livetest.speak(zsettings, "Nochmal") == b"ID3-sarah"
    assert len(seen) == 1
    livetest._BROKEN_VOICES.clear()


async def test_check_explains_voice_and_quota(zsettings, monkeypatch):
    def handler(request):
        if "subscription" in request.url.path:
            return livetest.httpx.Response(200, json={
                "tier": "free", "character_count": 9000, "character_limit": 10000})
        if livetest.DEFAULT_VOICE_ID in request.url.path:
            return livetest.httpx.Response(200, content=b"ID3")
        return livetest.httpx.Response(404, json={"detail": {"status": "voice_not_found"}})

    _fake_http(monkeypatch, handler)
    ok = FakeClient()
    ok.replies = [[_text("ok")]]
    result = await livetest.check(zsettings, client=ok)
    stimme = result["stimme"]
    assert stimme["ok"] and stimme["warn"]
    assert "Standardstimme" in stimme["text"] and "Copy voice ID" in stimme["text"]
    assert "1.000 von 10.000" in stimme["text"]

    _fake_http(monkeypatch, lambda r: livetest.httpx.Response(
        401, json={"detail": {"status": "quota_exceeded"}}))
    ok.replies = [[_text("ok")]]
    result = await livetest.check(zsettings, client=ok)
    assert not result["stimme"]["ok"] and "Subscription" in result["stimme"]["text"]


async def test_speak_falls_back_to_safe_model(zsettings, monkeypatch):
    livetest._BROKEN_MODELS.clear()
    settings = replace(zsettings, elevenlabs_model="eleven_v4_turbo")
    models = []

    def handler(request):
        model = json.loads(request.content)["model_id"]
        models.append(model)
        if model == "eleven_v4_turbo":
            return livetest.httpx.Response(400, json={"detail": {
                "status": "model_not_found", "message": "Model not available"}})
        return livetest.httpx.Response(200, content=b"ID3-flash")

    _fake_http(monkeypatch, handler)
    assert await livetest.speak(settings, "Hallo") == b"ID3-flash"
    assert models == ["eleven_v4_turbo", livetest.FALLBACK_MODEL]
    models.clear()
    await livetest.speak(settings, "Nochmal")
    assert models == [livetest.FALLBACK_MODEL]
    livetest._BROKEN_MODELS.clear()


def test_api_voice_trial_id(client, monkeypatch):
    got = {}

    async def fake_speak(settings, text, voice_id="", info=None, **kw):
        got["voice"] = voice_id
        return b"ID3"

    monkeypatch.setattr(livetest, "speak", fake_speak)
    trial = {"text": "Hallo", "stimme": "abcDEF1234567890XYZa"}
    r = client.post("/zentrale/api/stimme", json=trial)
    assert r.status_code == 200 and got["voice"] == "abcDEF1234567890XYZa"
    r = client.post("/zentrale/api/stimme", json={"text": "Hallo", "stimme": "../etc"})
    assert r.status_code == 400


async def test_speak_phone_sound_returns_wav(zsettings, monkeypatch):
    import io
    import wave

    seen = {}

    def handler(request):
        seen["format"] = request.url.params["output_format"]
        return livetest.httpx.Response(200, content=b"\x10\x00" * 8000)

    _fake_http(monkeypatch, handler)
    audio = await livetest.speak(zsettings, "Hallo", telefon=True)
    assert seen["format"] == "pcm_8000" and audio[:4] == b"RIFF"
    with wave.open(io.BytesIO(audio)) as wav:
        assert wav.getframerate() == 8000 and wav.getnframes() > 8000


async def test_speak_phone_sound_falls_back_to_mp3(zsettings, monkeypatch):
    formats = []

    def handler(request):
        formats.append(request.url.params["output_format"])
        if formats[-1].startswith("pcm"):
            return livetest.httpx.Response(403, json={"detail": {
                "status": "output_format_not_allowed", "message": "output format not allowed"}})
        return livetest.httpx.Response(200, content=b"ID3-mp3")

    _fake_http(monkeypatch, handler)
    assert await livetest.speak(zsettings, "Hallo", telefon=True) == b"ID3-mp3"
    assert formats == ["pcm_8000", "mp3_44100_128"]


def test_api_voice_phone_sound_is_wav(client, monkeypatch):
    async def fake_speak(settings, text, voice_id="", info=None, telefon=False):
        return livetest.phone_sound(b"\x00\x00" * 100) if telefon else b"ID3"

    monkeypatch.setattr(livetest, "speak", fake_speak)
    r = client.post("/zentrale/api/stimme", json={"text": "Hallo", "klang": "telefon"})
    assert r.headers["content-type"] == "audio/wav"
    r = client.post("/zentrale/api/stimme", json={"text": "Hallo"})
    assert r.headers["content-type"] == "audio/mpeg"


async def test_design_and_save_voice(zsettings, monkeypatch):
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append((request.url.path, body))
        if request.url.path.endswith("/design"):
            if body["model_id"] == "eleven_ttv_v4":
                return livetest.httpx.Response(
                    422, json={"detail": {"message": "model not allowed"}})
            return livetest.httpx.Response(200, json={"previews": [
                {"generated_voice_id": f"gen{i}abc", "audio_base_64": "SUQz",
                 "media_type": "audio/mpeg"} for i in range(3)]})
        return livetest.httpx.Response(200, json={"voice_id": "newVoice123456"})

    _fake_http(monkeypatch, handler)
    previews = await livetest.design_voices(zsettings, "marco")
    assert [p["id"] for p in previews] == ["gen0abc", "gen1abc", "gen2abc"]
    assert previews[0]["audio"].startswith("data:audio/mpeg;base64,")
    assert [c[1]["model_id"] for c in calls] == ["eleven_ttv_v4", "eleven_multilingual_ttv_v2"]
    assert "Native German" in calls[0][1]["voice_description"] and len(calls[0][1]["text"]) >= 100
    voice_id = await livetest.save_designed_voice(zsettings, "gen1abc", "INLAY Marco", "")
    assert voice_id == "newVoice123456" and calls[-1][1]["generated_voice_id"] == "gen1abc"
    with pytest.raises(livetest.ZentraleError):
        await livetest.design_voices(zsettings, description="zu kurz")


def test_api_save_voice_sets_tenant(client, monkeypatch):
    async def fake_save(settings, generated_id, name, description):
        return "savedVoice12345"

    monkeypatch.setattr(livetest, "save_designed_voice", fake_save)
    r = client.post("/zentrale/api/stimme/speichern",
                    json={"stimme": "gen1abc", "vorlage": "giulia", "id": "pizzeria-roma"})
    assert r.status_code == 200 and r.json()["voice_id"] == "savedVoice12345"


async def test_voice_catalog_picks_casual_german(zsettings, monkeypatch):
    livetest._CATALOG.update(at=0.0, data=None)

    def voice(i, gender, use="conversational", desc="casual", **extra):
        return {"voice_id": f"v{gender[0]}{i}abcdef", "public_owner_id": "owner123456",
                "name": f"Name{i} - long title", "gender": gender, "age": "young",
                "descriptive": desc, "use_case": use, "preview_url": f"https://x/{i}.mp3",
                "category": "professional", **extra}

    def handler(request):
        path = request.url.path
        if path == "/v1/shared-voices":
            g = request.url.params["gender"]
            return livetest.httpx.Response(200, json={"voices": [
                voice(1, g, use="narrative_story"), voice(2, g, desc="deep"), voice(3, g),
                voice(4, g, category="famous"), voice(5, g, free_users_allowed=False)]})
        if path == "/v2/voices":
            return livetest.httpx.Response(200, json={"voices": [
                {"voice_id": "mine1234567", "name": "INLAY Giulia", "category": "generated"},
                {"voice_id": "EXAVITQu4vr4xnSDxMaL", "name": "Sarah", "category": "premade"}]})
        return livetest.httpx.Response(200, json={"tier": "free", "character_count": 1,
                                                  "character_limit": 10000})

    _fake_http(monkeypatch, handler)
    data = await livetest.voice_catalog(zsettings)
    names = [(v["geschlecht"], v["name"]) for v in data["stimmen"]]
    assert names == [("female", "Name3"), ("female", "Name5"), ("female", "Name2"),
                     ("male", "Name3"), ("male", "Name5"), ("male", "Name2")]
    assert data["stimmen"][1]["gratis"] is False
    assert data["stimmen"][0]["info"] == "Frau, jung, locker"
    assert [v["id"] for v in data["eigene"]] == ["mine1234567"], data
    assert data["gratis"] is True, data["abo"]
    livetest._CATALOG.update(at=0.0, data=None)


async def test_add_library_voice(zsettings, monkeypatch):
    seen = {}

    def handler(request):
        seen["path"], seen["body"] = request.url.path, json.loads(request.content)
        return livetest.httpx.Response(200, json={"voice_id": "added123456"})

    _fake_http(monkeypatch, handler)
    assert await livetest.add_library_voice(zsettings, "owner123456", "vf3abcdef", "INLAY Name3") \
        == "added123456"
    assert seen["path"] == "/v1/voices/add/owner123456/vf3abcdef"
    assert seen["body"] == {"new_name": "INLAY Name3"}
    with pytest.raises(livetest.ZentraleError):
        await livetest.add_library_voice(zsettings, "../x", "vf3abcdef", "x")


def test_api_take_voice(client, monkeypatch):
    async def fake_add(settings, owner, voice_id, name):
        return "added123456"

    monkeypatch.setattr(livetest, "add_library_voice", fake_add)
    r = client.post("/zentrale/api/stimmen/nehmen",
                    json={"stimme": "vf3abcdef", "owner": "owner123456", "name": "Name3",
                          "id": "pizzeria-roma"})
    assert r.status_code == 200 and r.json()["voice_id"] == "added123456"
    r = client.post("/zentrale/api/stimmen/nehmen", json={"stimme": "../x"})
    assert r.status_code == 400


async def test_voice_catalog_without_voices_permission(zsettings, monkeypatch):
    livetest._CATALOG.update(at=0.0, data=None)

    def handler(request):
        return livetest.httpx.Response(401, json={"detail": {
            "status": "missing_permissions", "message": "missing voices_read"}})

    _fake_http(monkeypatch, handler)
    data = await livetest.voice_catalog(zsettings)
    names = [v["name"] for v in data["standard"]]
    assert "Eric" in names and data["standard"][0]["id"] == "cjVigY5qzO86Huf0OWal"
    assert data["stimmen"] == [] and data["eigene"] == [] and "Voices" in data["hinweis"]


def test_api_take_standard_voice(client):
    r = client.post("/zentrale/api/stimmen/nehmen",
                    json={"stimme": "cjVigY5qzO86Huf0OWal", "name": "Eric", "id": "pizzeria-roma"})
    assert r.status_code == 200 and r.json()["voice_id"] == "cjVigY5qzO86Huf0OWal"


async def test_search_voices_by_name(zsettings, monkeypatch):
    seen = {}

    def handler(request):
        seen["q"] = request.url.params["search"]
        return livetest.httpx.Response(200, json={"voices": [
            {"voice_id": "en1abcdef", "public_owner_id": "own123456", "name": "Markus - US",
             "language": "en", "gender": "male"},
            {"voice_id": "de1abcdef", "public_owner_id": "own123456", "name": "Markus - Chill",
             "language": "de", "gender": "male", "descriptive": "casual"},
            {"voice_id": "fm1abcdef", "public_owner_id": "own123456", "name": "Famous",
             "category": "famous"}]})

    _fake_http(monkeypatch, handler)
    found = await livetest.search_voices(zsettings, "Markus")
    assert seen["q"] == "Markus" and [v["id"] for v in found] == ["de1abcdef", "en1abcdef"]
    assert found[0]["info"] == "Mann, locker, Deutsch"
    with pytest.raises(livetest.ZentraleError):
        await livetest.search_voices(zsettings, "M")
