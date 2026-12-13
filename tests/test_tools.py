from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from inlay.calls import CallRecord
from inlay.tools import CallTools, clean_phone


@pytest.fixture
def record(tenant):
    return CallRecord(call_id="c1", tenant_id=tenant.id, tenant_name=tenant.name,
                      anrufer="+491701234567")


async def test_capture_request_ok(tenant, record):
    tools = CallTools(tenant, record)
    result = await tools.capture_request({
        "art": "terminwunsch", "name": "Anna Schmidt", "telefon": "0170 / 765 43 21",
        "beschreibung": "Reifenwechsel für VW Golf", "wunschtermin": "nächsten Dienstag",
    })
    assert result["ok"] is True
    assert record.anliegen[0].telefon == "01707654321"
    assert record.anliegen[0].label == "Terminwunsch"


async def test_capture_request_uses_caller_id_when_no_number(tenant, record):
    tools = CallTools(tenant, record)
    result = await tools.capture_request({"art": "rueckruf", "name": "Tom", "beschreibung": "x"})
    assert result["ok"] and record.anliegen[0].telefon == "+491701234567"


async def test_capture_request_missing_fields(tenant):
    rec = CallRecord(call_id="c", tenant_id=tenant.id, tenant_name=tenant.name)
    result = await CallTools(tenant, rec).capture_request({"art": "quatsch", "telefon": "12"})
    assert result["ok"] is False
    assert set(result["fehlt"]) == {"name", "beschreibung", "telefon"}
    assert rec.anliegen == []


async def test_unknown_kind_becomes_sonstiges(tenant, record):
    await CallTools(tenant, record).capture_request(
        {"art": "beschwerde", "name": "X", "telefon": "+49301234567", "beschreibung": "y"})
    assert record.anliegen[0].art == "sonstiges"


async def test_handover_when_open(tenant, record, monkeypatch):
    monkeypatch.setattr(type(tenant), "now",
                        lambda self: datetime(2026, 12, 2, 10, tzinfo=ZoneInfo("Europe/Berlin")))
    called = []

    async def transfer(number):
        called.append(number)
        return True

    result = await CallTools(tenant, record, transfer=transfer).handover({"grund": "dringend"})
    assert result["ok"] and called == ["+4930000000002"]
    assert record.uebergeben_an == "+4930000000002"


async def test_handover_refused_when_closed(tenant, record, monkeypatch):
    monkeypatch.setattr(type(tenant), "now",
                        lambda self: datetime(2026, 12, 2, 22, tzinfo=ZoneInfo("Europe/Berlin")))

    async def transfer(number):
        raise AssertionError("darf nicht weiterleiten")

    result = await CallTools(tenant, record, transfer=transfer).handover({"grund": "x"})
    assert result["ok"] is False and "Rückruf" in result["hinweis"]


async def test_handover_failure(tenant, record, monkeypatch):
    monkeypatch.setattr(type(tenant), "now",
                        lambda self: datetime(2026, 12, 2, 10, tzinfo=ZoneInfo("Europe/Berlin")))

    async def transfer(number):
        return False

    result = await CallTools(tenant, record, transfer=transfer).handover({"grund": "x"})
    assert result["ok"] is False and record.uebergeben_an == ""


def test_schemas(tenant, record):
    names = [s.name for s in CallTools(tenant, record).schemas()]
    assert names == ["anliegen_erfassen", "an_mitarbeiter_uebergeben", "gespraech_beenden"]
    tenant.uebergabe_nummer = ""
    assert "an_mitarbeiter_uebergeben" not in [s.name for s in CallTools(tenant, record).schemas()]


def test_clean_phone():
    assert clean_phone("0049 170 12") == "+4917012"
