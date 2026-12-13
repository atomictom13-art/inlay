from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from inlay.tenants import TenantError, TenantRegistry, normalize_number, parse_tenant

BERLIN = ZoneInfo("Europe/Berlin")


def test_example_tenant_loads(tenant):
    assert tenant.id == "beispiel-werkstatt"
    assert len(tenant.faq) == 4
    assert tenant.uebergabe_nummer == "+4930000000002"


def test_opening_hours(tenant):
    # 2026-12-02 ist ein Mittwoch.
    assert tenant.is_open(datetime(2026, 12, 2, 10, 0, tzinfo=BERLIN))
    assert not tenant.is_open(datetime(2026, 12, 2, 17, 0, tzinfo=BERLIN))
    assert not tenant.is_open(datetime(2026, 12, 2, 7, 0, tzinfo=BERLIN))
    assert not tenant.is_open(datetime(2026, 12, 5, 10, 0, tzinfo=BERLIN))  # Samstag
    assert "Samstag: geschlossen" in tenant.hours_text()
    assert "Freitag: 07:30 bis 15:00 Uhr" in tenant.hours_text()


def test_opening_hours_respects_timezone(tenant):
    # 09:00 UTC = 10:00 Berlin (Winterzeit) -> geöffnet
    assert tenant.is_open(datetime(2026, 12, 2, 9, 0, tzinfo=ZoneInfo("UTC")))


def test_split_hours(raw_tenant):
    raw_tenant["oeffnungszeiten"]["mo"] = "08:00-12:00, 14:00-18:00"
    t = parse_tenant(raw_tenant)
    assert t.is_open(datetime(2026, 11, 30, 11, 0, tzinfo=BERLIN))
    assert not t.is_open(datetime(2026, 11, 30, 13, 0, tzinfo=BERLIN))
    assert t.is_open(datetime(2026, 11, 30, 15, 0, tzinfo=BERLIN))


def test_transfer_only_when_open(tenant):
    assert tenant.can_transfer(datetime(2026, 12, 2, 10, 0, tzinfo=BERLIN))
    assert not tenant.can_transfer(datetime(2026, 12, 2, 20, 0, tzinfo=BERLIN))


@pytest.mark.parametrize(
    "change, message",
    [
        ({"begruessung": "Hallo, Werkstatt Beispiel."}, "KI"),
        ({"telefonnummern": ["030 123"]}, "Format"),
        ({"name": ""}, "name"),
        ({"oeffnungszeiten": {"montag": "08:00-17:00"}}, "Wochentage"),
        ({"oeffnungszeiten": {"mo": "17:00-08:00"}}, "endet vor"),
        ({"oeffnungszeiten": {"mo": "morgens"}}, "unlesbar"),
        ({"zeitzone": "Mars/Olympus"}, "Zeitzone"),
        ({"faq": [{"frage": "x"}]}, "FAQ"),
    ],
)
def test_invalid_config_is_rejected(raw_tenant, change, message):
    raw_tenant.update(change)
    with pytest.raises(TenantError, match=message):
        parse_tenant(raw_tenant)


def test_registry_lookup_and_duplicates(raw_tenant, tmp_path):
    a = parse_tenant(raw_tenant)
    reg = TenantRegistry([a])
    assert reg.by_number("+4930000000001") is a
    assert reg.by_number("sip:+4930000000001@sip.telnyx.com") is a
    assert reg.by_number("004930000000001") is a
    assert reg.by_number("+491") is None

    b = parse_tenant({**raw_tenant, "id": "andere"})
    with pytest.raises(TenantError, match="zwei Betrieben"):
        TenantRegistry([a, b])


def test_registry_loads_directory(settings):
    reg = TenantRegistry.load(settings.tenants_dir)
    assert len(reg) >= 1


def test_normalize_number():
    assert normalize_number("+49 (30) 123-456") == "+4930123456"
