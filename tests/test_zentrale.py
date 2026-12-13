"""Tests für die Steuerzentrale: Aktionen, Anmeldung, Schnittstelle und Claude-Schleife."""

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
from inlay.tenants import TenantRegistry
from inlay.zentrale.agent import Assistant, validate
from inlay.zentrale.service import Zentrale, ZentraleError

ROOT = Path(__file__).resolve().parent.parent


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


# --------------------------------------------------------------- Aktionen
def test_overview_and_status(zentrale):
    data = zentrale.overview()
    assert data["betriebe"] == 1
    entry = data["liste"][0]
    assert entry["id"] == "beispiel-werkstatt"
    assert 0 <= entry["status"]["fortschritt"] <= 100
    # Platzhalter-Nummer aus dem Beispiel zählt nicht als echte Nummer
    steps = {s["key"]: s["erledigt"] for s in entry["status"]["schritte"]}
    assert steps["nummer"] is False


async def test_create_update_delete(zentrale, tenants_dir):
    result = await zentrale.create_tenant("friseur", {
        "name": "Salon Schön", "telefonnummer": "030 5550101", "email": "a@b.de"})
    assert result["id"] == "salon-schoen"
    assert zentrale.registry.by_id("salon-schoen") is not None
    assert zentrale.registry.by_number("+49305550101").name == "Salon Schön"

    await zentrale.update_tenant("salon-schoen", {
        "faq": [{"frage": "Parken?", "antwort": "Ja, im Hof."}], "paket": "premium"})
    tenant = zentrale.registry.by_id("salon-schoen")
    assert tenant.paket == "premium" and tenant.faq[0].antwort == "Ja, im Hof."
    assert list((tenants_dir / ".sicherung").glob("salon-schoen-*.yaml"))

    await zentrale.delete_tenant("salon-schoen")
    assert zentrale.registry.by_id("salon-schoen") is None
    assert list((tenants_dir / ".papierkorb").glob("salon-schoen-*.yaml"))


async def test_update_is_validated_and_file_untouched(zentrale, tenants_dir):
    before = (tenants_dir / "beispiel-werkstatt.yaml").read_text("utf-8")
    with pytest.raises(ZentraleError, match="KI"):
        await zentrale.update_tenant("beispiel-werkstatt", {"begruessung": "Hallo, hier Max."})
    with pytest.raises(ZentraleError, match="gibt es nicht"):
        await zentrale.update_tenant("beispiel-werkstatt", {"passwort": "x"})
    assert (tenants_dir / "beispiel-werkstatt.yaml").read_text("utf-8") == before


async def test_duplicate_number_rejected(zentrale):
    with pytest.raises(ZentraleError, match="zwei Betrieben"):
        await zentrale.create_tenant("friseur", {"name": "Doppelt",
                                                 "telefonnummer": "+4930000000001"})


async def test_path_traversal_rejected(zentrale):
    with pytest.raises(ZentraleError, match="Ungültige"):
        zentrale.get_tenant("../etc/passwd")
    with pytest.raises(ZentraleError):
        await zentrale.create_tenant("../tenants/x", {"name": "X"})


async def test_knowledge_roundtrip(zentrale, tenants_dir):
    await zentrale.write_knowledge("beispiel-werkstatt", "# Preise\nÖlwechsel 89 Euro")
    assert "Ölwechsel" in zentrale.registry.by_id("beispiel-werkstatt").wissen
    raw = yaml.safe_load((tenants_dir / "beispiel-werkstatt.yaml").read_text("utf-8"))
    assert "wissen/beispiel-werkstatt.md" in raw["wissen_dateien"]
    with pytest.raises(ZentraleError, match="zu lang"):
        await zentrale.write_knowledge("beispiel-werkstatt", "x" * 50_000)
    # Alter Stand bleibt nach dem Fehler erhalten
    assert "Ölwechsel" in zentrale.read_knowledge("beispiel-werkstatt")["text"]
    await zentrale.write_knowledge("beispiel-werkstatt", "")
    assert zentrale.registry.by_id("beispiel-werkstatt").wissen.find("Ölwechsel") == -1


async def test_save_yaml_keeps_id(zentrale):
    text = zentrale.get_tenant("beispiel-werkstatt")["yaml"]
    with pytest.raises(ZentraleError, match="id"):
        await zentrale.save_yaml("beispiel-werkstatt", text.replace(
            "id: beispiel-werkstatt", "id: anders"))
    await zentrale.save_yaml("beispiel-werkstatt", text.replace("paket: premium",
                                                                "paket: elite"))
    assert zentrale.registry.by_id("beispiel-werkstatt").paket == "elite"


def test_billing(zentrale):
    data = zentrale.billing("2026-12")
    assert data["zeilen"][0]["paket"] == "Premium"
    with pytest.raises(ZentraleError):
        zentrale.billing("Dezember")


# ------------------------------------------------------------ Schnittstelle
@pytest.fixture
def client(zsettings):
    app = create_app(zsettings, TenantRegistry.load(zsettings.tenants_dir),
                     CallStore(zsettings.data_dir), call_runner=lambda *a: None)
    with TestClient(app) as c:
        yield c


def test_login_required(client):
    assert client.get("/zentrale/api/uebersicht").status_code == 401
    assert client.get("/zentrale").status_code == 200  # Seite selbst ist öffentlich
    assert client.post("/zentrale/api/anmelden", json={"passwort": "falsch"}).status_code == 401
    r = client.post("/zentrale/api/anmelden", json={"passwort": "geheim-admin"})
    assert r.status_code == 200
    assert client.get("/zentrale/api/uebersicht").json()["betriebe"] == 1
    me = client.get("/zentrale/api/ich").json()
    assert me["modell"] and "basic" in me["pakete"]


def test_forged_cookie_rejected(client):
    client.cookies.set("inlay_zentrale", "99999999999.abc", path="/zentrale")
    assert client.get("/zentrale/api/uebersicht").status_code == 401


def test_api_create_and_patch(client):
    client.post("/zentrale/api/anmelden", json={"passwort": "geheim-admin"})
    r = client.post("/zentrale/api/betriebe", json={"vorlage": "restaurant",
                                                    "angaben": {"name": "Pizzeria Roma"}})
    assert r.status_code == 200, r.text
    assert "Platzhalter" in r.json()["hinweis"]
    r = client.patch("/zentrale/api/betriebe/pizzeria-roma", json={"paket": "nix"})
    assert r.status_code == 400 and "Paket" in r.json()["detail"]
    assert client.get("/zentrale/api/betriebe/pizzeria-roma").json()["daten"]["name"] == \
        "Pizzeria Roma"
    assert client.get("/zentrale/static/../api.py").status_code == 404


def test_static_files_served(client):
    assert "Steuerzentrale" in client.get("/zentrale/").text
    assert client.get("/zentrale/static/app.js").status_code == 200


# ---------------------------------------------------------------- Claude
def test_validate():
    assert validate("betrieb_lesen", {"id": "x"}) == ""
    assert "fehlt" in validate("betrieb_lesen", {})
    assert "Typ" in validate("betrieb_aendern", {"id": "x", "aenderungen": "paket=elite"})
    assert "Unbekanntes Feld" in validate("uebersicht", {"x": 1})
    assert "einer von" in validate("fenster_oeffnen", {"fenster": "irgendwas"})


class FakeStream:
    def __init__(self, message):
        self.message = message

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def __aiter__(self):
        async def gen():
            for block in self.message.content:
                if block.type == "text":
                    yield SimpleNamespace(type="content_block_delta",
                                          delta=SimpleNamespace(type="text_delta",
                                                                text=block.text))
        return gen()

    async def get_final_message(self):
        return self.message


class FakeClient:
    """Spielt vorbereitete Antworten von Claude nacheinander ab."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kwargs):
        self.requests.append(kwargs)
        return FakeStream(self.replies.pop(0))


def _msg(stop, *blocks):
    usage = SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=0,
                            cache_creation_input_tokens=0)
    return SimpleNamespace(stop_reason=stop, content=list(blocks), usage=usage)


def _tool(id_, name, args):
    return SimpleNamespace(type="tool_use", id=id_, name=name, input=args)


def _text(text):
    return SimpleNamespace(type="text", text=text)


async def test_agent_loop_runs_tools(zentrale):
    fake = FakeClient([
        _msg("tool_use", _text("Ich ändere das Paket."),
             _tool("t1", "betrieb_aendern",
                   {"id": "beispiel-werkstatt", "aenderungen": {"paket": "elite"}}),
             _tool("t2", "fenster_oeffnen", {"fenster": "kunde", "id": "beispiel-werkstatt"}),
             _tool("t3", "betrieb_loeschen", {"id": "beispiel-werkstatt", "bestaetigt": False})),
        _msg("end_turn", _text("Erledigt: Paket ist jetzt Elite.")),
    ])
    assistant = Assistant(zentrale, "sk-test", client=fake)
    session = assistant.new_session()
    events = [e async for e in assistant.chat(session, "Mach Elite draus")]

    assert zentrale.registry.by_id("beispiel-werkstatt").paket == "elite"
    types = [e["type"] for e in events]
    assert types[-1] == "done" and "ui" in types
    ends = {e["id"]: e for e in events if e["type"] == "tool_end"}
    assert ends["t1"]["ok"] and ends["t2"]["ok"]
    assert ends["t3"]["ok"] is False  # Löschen ohne Bestätigung wird verweigert
    assert zentrale.registry.by_id("beispiel-werkstatt") is not None
    # Werkzeug-Ergebnisse gehen gesammelt in einer Nachricht zurück
    results = session.messages[2]["content"]
    assert [r["tool_use_id"] for r in results] == ["t1", "t2", "t3"]
    assert results[2]["is_error"] is True
    req = fake.requests[0]
    assert req["model"] == "claude-opus-5-5" and req["fallbacks"] == "default"
    assert all(t["eager_input_streaming"] for t in req["tools"])
    assert assistant.activity and session.verlauf[-1]["rolle"] == "claude"


async def test_agent_rejects_invalid_input(zentrale):
    fake = FakeClient([
        _msg("tool_use", _tool("t1", "betrieb_aendern", {"id": "beispiel-werkstatt"})),
        _msg("end_turn", _text("Ok.")),
    ])
    assistant = Assistant(zentrale, "sk-test", client=fake)
    events = [e async for e in assistant.chat(assistant.new_session(), "x")]
    end = next(e for e in events if e["type"] == "tool_end")
    assert end["ok"] is False
    sent = fake.requests[1]["messages"][2]["content"][0]
    assert sent["is_error"] and "INVALID_JSON" in json.loads(sent["content"])


async def test_agent_without_key(zentrale):
    assistant = Assistant(zentrale, "")
    events = [e async for e in assistant.chat(assistant.new_session(), "Hallo")]
    assert events[0]["type"] == "error" and "ANTHROPIC_API_KEY" in events[0]["text"]


async def test_agent_truncated_tool_not_run(zentrale):
    fake = FakeClient([
        _msg("max_tokens", _tool("t1", "betrieb_aendern",
                                 {"id": "beispiel-werkstatt", "aenderungen": {"paket": "flex"}})),
    ])
    assistant = Assistant(zentrale, "sk-test", client=fake)
    session = assistant.new_session()
    events = [e async for e in assistant.chat(session, "x")]
    assert zentrale.registry.by_id("beispiel-werkstatt").paket == "premium"
    assert any(e["type"] == "error" for e in events)
    assert session.messages[-1]["content"][0]["tool_use_id"] == "t1"
