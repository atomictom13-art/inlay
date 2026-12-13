from decimal import Decimal

import pytest

from inlay.billing import invoice
from inlay.calls import CallRecord
from inlay.storage import CallStore
from inlay.tenants import TenantError, parse_tenant


def _usage(*seconds):
    return [{"call_id": str(i), "sekunden": s} for i, s in enumerate(seconds)]


def test_basic_within_included(raw_tenant):
    raw_tenant["paket"] = "basic"
    inv = invoice(parse_tenant(raw_tenant), "2026-12", _usage(3000, 3000))  # 100 Minuten
    assert inv.paket == "Basic" and inv.minuten == 100 and inv.zusatz_minuten == 0
    assert inv.summe_netto == Decimal("79.00")


def test_premium_overage_rounds_up(raw_tenant):
    raw_tenant["paket"] = "premium"
    tenant = parse_tenant(raw_tenant)
    inv = invoice(tenant, "2026-12", _usage(600 * 60, 61))  # 601,02 -> 602 Minuten
    assert inv.minuten == 602 and inv.zusatz_minuten == 2
    assert inv.zusatzkosten == Decimal("0.30") and inv.summe_netto == Decimal("149.30")


def test_flex(raw_tenant):
    raw_tenant["paket"] = "flex"
    inv = invoice(parse_tenant(raw_tenant), "2026-12", _usage(600 * 60))
    assert inv.summe_netto == Decimal("161.00")  # wie auf der Preisseite


def test_elite_to_dict(raw_tenant):
    raw_tenant["paket"] = "Elite"
    inv = invoice(parse_tenant(raw_tenant), "2026-12", _usage(1900 * 60))
    data = inv.to_dict()
    assert data["zusatz_minuten"] == 100 and data["summe_netto"] == "372.00"


def test_unknown_plan(raw_tenant):
    raw_tenant["paket"] = "gold"
    with pytest.raises(TenantError, match="Paket"):
        parse_tenant(raw_tenant)


def test_usage_ledger_survives_purge(tenant, tmp_path):
    store = CallStore(tmp_path, retention_days=1)
    rec = CallRecord(call_id="c1", tenant_id=tenant.id, tenant_name=tenant.name,
                     beginn="2026-12-02T10:00:00+00:00")
    rec.ende = "2026-12-02T10:02:30+00:00"
    store.add_usage(rec)
    store.add_usage(rec)
    assert store.usage(tenant.id, "2026-12") == [
        {"call_id": "c1", "beginn": "2026-12-02T10:00:00+00:00", "sekunden": 150}] * 2
    assert store.usage(tenant.id, "2026-11") == []
    store.purge(now=10**12)
    assert len(store.usage(tenant.id, "2026-12")) == 2
