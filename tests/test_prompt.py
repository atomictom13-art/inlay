from datetime import datetime
from zoneinfo import ZoneInfo

from inlay.prompt import build_system_prompt, format_now


def test_prompt_contains_business_knowledge(tenant):
    when = datetime(2026, 12, 2, 10, 15, tzinfo=ZoneInfo("Europe/Berlin"))
    prompt = build_system_prompt(tenant, when)
    assert "Autowerkstatt Beispiel" in prompt
    assert "GEÖFFNET" in prompt
    assert "Mittwoch, 2. Dezember 2026, 10:15 Uhr" in prompt
    assert "Reifenwechsel kostet 39 Euro" in prompt
    assert "Erfinde nie" in prompt
    assert "an_mitarbeiter_uebergeben" in prompt
    assert "Bremsproblemen" in prompt  # eigene Regel des Betriebs


def test_prompt_when_closed_and_no_handover(raw_tenant):
    from inlay.tenants import parse_tenant

    raw_tenant.pop("uebergabe")
    tenant = parse_tenant(raw_tenant)
    sunday = datetime(2026, 12, 6, 12, tzinfo=ZoneInfo("Europe/Berlin"))
    prompt = build_system_prompt(tenant, sunday)
    assert "GESCHLOSSEN" in prompt
    assert "Weiterleitung an Mitarbeiter gibt es nicht" in prompt


def test_format_now():
    assert format_now(datetime(2026, 3, 1, 9, 5)) == "Sonntag, 1. März 2026, 09:05 Uhr"
