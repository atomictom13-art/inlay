"""Minutenabrechnung pro Betrieb nach den INLAY-Paketen.

Abgerechnet wird sekundengenau. Die Summe eines Monats wird auf volle Minuten
aufgerundet. Alle Beträge netto (vor Umsatzsteuer).

    uv run inlay abrechnung 2026-12
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from .tenants import Tenant


@dataclass(frozen=True)
class Plan:
    name: str
    grundpreis: Decimal
    inklusiv_minuten: int
    minutenpreis: Decimal


PLANS = {
    "basic": Plan("Basic", Decimal("79"), 150, Decimal("0.20")),
    "premium": Plan("Premium", Decimal("149"), 600, Decimal("0.15")),
    "elite": Plan("Elite", Decimal("359"), 1800, Decimal("0.13")),
    "flex": Plan("Flex", Decimal("59"), 0, Decimal("0.17")),
}


@dataclass(frozen=True)
class Invoice:
    tenant_id: str
    tenant_name: str
    monat: str
    paket: str
    anrufe: int
    sekunden: int
    minuten: int
    inklusiv_minuten: int
    zusatz_minuten: int
    grundpreis: Decimal
    zusatzkosten: Decimal
    summe_netto: Decimal

    def to_dict(self) -> dict:
        return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in self.__dict__.items()}


def _cents(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def invoice(tenant: Tenant, month: str, usage: list[dict]) -> Invoice:
    plan = PLANS[tenant.paket]
    seconds = sum(int(u.get("sekunden", 0)) for u in usage)
    minutes = math.ceil(seconds / 60)
    extra = max(0, minutes - plan.inklusiv_minuten)
    extra_cost = _cents(plan.minutenpreis * extra)
    return Invoice(
        tenant_id=tenant.id,
        tenant_name=tenant.name,
        monat=month,
        paket=plan.name,
        anrufe=len(usage),
        sekunden=seconds,
        minuten=minutes,
        inklusiv_minuten=plan.inklusiv_minuten,
        zusatz_minuten=extra,
        grundpreis=_cents(plan.grundpreis),
        zusatzkosten=extra_cost,
        summe_netto=_cents(plan.grundpreis + extra_cost),
    )


def main() -> None:
    import re

    from dotenv import load_dotenv

    from .config import load_settings
    from .storage import CallStore
    from .tenants import TenantRegistry

    if len(sys.argv) != 2 or not re.fullmatch(r"\d{4}-\d{2}", sys.argv[1]):
        print("Aufruf: inlay abrechnung JJJJ-MM, z. B. inlay abrechnung 2026-12")
        raise SystemExit(2)
    load_dotenv()
    settings = load_settings()
    store = CallStore(settings.data_dir, settings.retention_days)
    print(f"{'Betrieb':30} {'Paket':8} {'Anrufe':>6} {'Min.':>6} {'Zusatz':>6} {'Netto €':>9}")
    for tenant in TenantRegistry.load(settings.tenants_dir).all():
        inv = invoice(tenant, sys.argv[1], store.usage(tenant.id, sys.argv[1]))
        print(f"{inv.tenant_name[:30]:30} {inv.paket:8} {inv.anrufe:>6} {inv.minuten:>6} "
              f"{inv.zusatz_minuten:>6} {inv.summe_netto:>9}")


if __name__ == "__main__":
    main()
