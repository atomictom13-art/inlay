import base64
import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from inlay.calendar_google import (
    CalendarError,
    GoogleCalendar,
    ServiceAccountAuth,
    candidate_slots,
    free_slots,
    spread,
)
from inlay.calls import CallRecord
from inlay.tenants import parse_tenant
from inlay.tools import CallTools

BERLIN = ZoneInfo("Europe/Berlin")
NOW = datetime(2026, 12, 2, 8, 0, tzinfo=BERLIN)  # Mittwoch, 08:00


@pytest.fixture
def cal_tenant(raw_tenant):
    raw_tenant["kalender"] = {"typ": "google", "kalender_id": "werkstatt@example.com",
                              "termin_dauer_minuten": 60, "raster_minuten": 30,
                              "vorlauf_stunden": 2, "max_tage_voraus": 14}
    return parse_tenant(raw_tenant)


def test_candidate_slots_fit_opening_hours(cal_tenant):
    slots = candidate_slots(cal_tenant, cal_tenant.kalender, date(2026, 12, 2))
    assert slots[0].start.strftime("%H:%M") == "07:30"
    assert slots[-1].start.strftime("%H:%M") == "16:00"  # 16:00-17:00 passt noch
    assert candidate_slots(cal_tenant, cal_tenant.kalender, date(2026, 12, 5)) == []


def test_free_slots_respects_busy_and_lead_time(cal_tenant):
    busy = [(datetime(2026, 12, 2, 11, 0, tzinfo=BERLIN),
             datetime(2026, 12, 2, 12, 0, tzinfo=BERLIN))]
    times = [s.start.strftime("%H:%M") for s in
             free_slots(cal_tenant, cal_tenant.kalender, date(2026, 12, 2), busy, NOW)]
    assert times[0] == "10:00"  # 2 Stunden Vorlauf
    assert "10:30" not in times and "11:00" not in times and "11:30" not in times
    assert "12:00" in times


def test_spread():
    assert spread(list(range(16)), 5) == [0, 4, 8, 11, 15]
    assert spread([1, 2], 5) == [1, 2]


class FakeCalendar:
    def __init__(self, busy=None, fail=False):
        self.busy_list = busy or []
        self.created = []
        self.fail = fail

    async def busy(self, calendar_id, start, end):
        if self.fail:
            raise CalendarError("weg")
        return [b for b in self.busy_list if b[0] < end and start < b[1]]

    async def create_event(self, calendar_id, start, end, summary, description):
        self.created.append((calendar_id, start, end, summary, description))
        return "evt1"


def _tools(tenant, calendar):
    rec = CallRecord(call_id="c", tenant_id=tenant.id, tenant_name=tenant.name,
                     anrufer="+491701234567")
    return CallTools(tenant, rec, calendar=calendar, now_fn=lambda: NOW), rec


async def test_check_slots(cal_tenant):
    tools, _ = _tools(cal_tenant, FakeCalendar())
    result = await tools.check_slots({"datum": "2026-12-03"})
    assert result["ok"] and result["tag"] == "Donnerstag, 3. Dezember"
    assert len(result["freie_zeiten"]) == 5 and not result["gewuenschter_tag_voll"]


async def test_check_slots_moves_to_next_open_day(cal_tenant):
    tools, _ = _tools(cal_tenant, FakeCalendar())
    result = await tools.check_slots({"datum": "2026-12-05"})  # Samstag geschlossen
    assert result["datum"] == "2026-12-07" and result["gewuenschter_tag_voll"]


async def test_check_slots_errors(cal_tenant):
    tools, _ = _tools(cal_tenant, FakeCalendar(fail=True))
    assert not (await tools.check_slots({"datum": "morgen"}))["ok"]
    assert not (await tools.check_slots({"datum": "2026-11-01"}))["ok"]
    result = await tools.check_slots({"datum": "2026-12-03"})
    assert not result["ok"] and "anliegen_erfassen" in result["hinweis"]


async def test_book(cal_tenant):
    cal = FakeCalendar()
    tools, rec = _tools(cal_tenant, cal)
    result = await tools.book({"start": "2026-12-03 10:00", "name": "Anna",
                               "telefon": "0170 765", "anliegen": "Reifenwechsel"})
    assert result["ok"], result
    cal_id, start, end, summary, description = cal.created[0]
    assert cal_id == "werkstatt@example.com" and end - start == timedelta(hours=1)
    assert summary == "Anna: Reifenwechsel" and "0170765" in description
    assert rec.anliegen[0].art == "termin"
    assert rec.anliegen[0].wunschtermin == "Donnerstag, 3. Dezember um 10:00 Uhr"


async def test_book_refuses_busy_or_closed(cal_tenant):
    busy = [(datetime(2026, 12, 3, 10, 0, tzinfo=BERLIN),
             datetime(2026, 12, 3, 10, 30, tzinfo=BERLIN))]
    tools, rec = _tools(cal_tenant, FakeCalendar(busy))
    args = {"name": "A", "telefon": "+49170123", "anliegen": "x"}
    assert not (await tools.book({**args, "start": "2026-12-03 10:00"}))["ok"]
    assert not (await tools.book({**args, "start": "2026-12-05 10:00"}))["ok"]  # Samstag
    assert not (await tools.book({**args, "start": "2026-12-03 10:10"}))["ok"]  # kein Raster
    assert not (await tools.book({**args, "start": "3.12. 10 Uhr"}))["ok"]
    assert rec.anliegen == []


async def test_book_without_permission_records_wish(cal_tenant):
    from dataclasses import replace

    cal_tenant.kalender = replace(cal_tenant.kalender, buchen=False)
    cal = FakeCalendar()
    tools, rec = _tools(cal_tenant, cal)
    result = await tools.book({"start": "2026-12-03 10:00", "name": "Anna",
                               "telefon": "+49170123456", "anliegen": "Inspektion"})
    assert result["ok"] and cal.created == []
    assert rec.anliegen[0].art == "terminwunsch"


def test_schemas_include_calendar_tools(cal_tenant):
    tools, _ = _tools(cal_tenant, FakeCalendar())
    names = [s.name for s in tools.schemas()]
    assert names == ["anliegen_erfassen", "freie_termine_pruefen", "termin_buchen",
                     "an_mitarbeiter_uebergeben", "gespraech_beenden"]


def test_prompt_mentions_calendar(cal_tenant):
    from inlay.prompt import build_system_prompt

    prompt = build_system_prompt(cal_tenant, NOW, calendar=True)
    assert "termin_buchen" in prompt and "Donnerstag, 3. Dezember = 2026-12-03" in prompt
    assert "termin_buchen" not in build_system_prompt(cal_tenant, NOW)


def test_invalid_calendar_config(raw_tenant):
    from inlay.tenants import TenantError

    raw_tenant["kalender"] = {"typ": "outlook", "kalender_id": "x"}
    with pytest.raises(TenantError, match="google"):
        parse_tenant(raw_tenant)
    raw_tenant["kalender"] = {"kalender_id": "x", "termin_dauer_minuten": "lang"}
    with pytest.raises(TenantError, match="Zahl"):
        parse_tenant(raw_tenant)


# --- Google-API mit nachgebautem Server ---------------------------------------------


def _service_account():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    info = {"client_email": "inlay@projekt.iam.gserviceaccount.com", "private_key": pem,
            "token_uri": "https://oauth2.googleapis.com/token"}
    return key.public_key(), info


async def test_google_auth_busy_and_create():
    public, info = _service_account()
    seen = []

    def handler(request: httpx.Request):
        seen.append(request)
        if request.url.host == "oauth2.googleapis.com":
            form = dict(x.split("=", 1) for x in request.content.decode().split("&"))
            header, claims, sig = form["assertion"].split(".")
            pad = lambda s: s + "=" * (-len(s) % 4)  # noqa: E731
            public.verify(base64.urlsafe_b64decode(pad(sig)), f"{header}.{claims}".encode(),
                          padding.PKCS1v15(), hashes.SHA256())
            body = json.loads(base64.urlsafe_b64decode(pad(claims)))
            assert body["iss"] == info["client_email"] and "calendar" in body["scope"]
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        assert request.headers["authorization"] == "Bearer tok"
        if request.url.path.endswith("/freeBusy"):
            return httpx.Response(200, json={"calendars": {"k@x.de": {"busy": [
                {"start": "2026-12-03T09:00:00Z", "end": "2026-12-03T10:00:00Z"}]}}})
        assert request.url.raw_path.decode().endswith("/calendars/k%40x.de/events")
        return httpx.Response(200, json={"id": "evt42"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        cal = GoogleCalendar(ServiceAccountAuth(info, client), client)
        busy = await cal.busy("k@x.de", NOW, NOW + timedelta(days=2))
        assert busy[0][0] == datetime(2026, 12, 3, 9, 0, tzinfo=ZoneInfo("UTC"))
        assert await cal.create_event("k@x.de", NOW, NOW + timedelta(hours=1), "s", "d") == "evt42"
    assert sum(1 for r in seen if r.url.host == "oauth2.googleapis.com") == 1  # Token gecacht


async def test_google_errors():
    _, info = _service_account()

    def handler(request):
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "t"})
        return httpx.Response(200, json={"calendars": {"k": {"errors": [{"reason": "notFound"}]}}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        cal = GoogleCalendar(ServiceAccountAuth(info, client), client)
        with pytest.raises(CalendarError, match="freigegeben"):
            await cal.busy("k", NOW, NOW)
    with pytest.raises(CalendarError):
        ServiceAccountAuth({"client_email": "x"}, None)
