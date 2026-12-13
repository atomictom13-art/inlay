"""Alle Aktionen der Steuerzentrale an einem Ort.

Die Web-Oberfläche und der Claude-Assistent rufen dieselben Funktionen auf. So kann
Claude genau das tun, was man auch selbst per Klick tun kann, und nichts anderes.
Jede Änderung an einem Betrieb wird vor dem Speichern vollständig geprüft; vorher
wird eine Sicherungskopie abgelegt. Gelöschte Betriebe landen im Papierkorb.
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
import shutil
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import yaml

from ..billing import PLANS as PLAN_PRICES
from ..billing import invoice
from ..config import Settings
from ..neu import build_from_template, slugify
from ..storage import CallStore
from ..tenants import (
    PLANS,
    QUESTION_KINDS,
    WEEKDAYS,
    Tenant,
    TenantError,
    TenantRegistry,
    parse_tenant,
)

_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,39}$")
# Platzhalter-Nummern aus den Vorlagen (+4930000000...) sind keine echten Telnyx-Nummern.
_PLACEHOLDER = re.compile(r"^\+49300000+\d*$")
# Felder, die man über die Zentrale ändern darf (alles, was ein Betrieb kennt).
EDITABLE = {
    "name", "branche", "zeitzone", "paket", "telefonnummern", "begruessung", "ton", "adresse",
    "oeffnungszeiten", "leistungen", "faq", "regeln", "abfragen", "uebergabe",
    "benachrichtigung", "kalender", "stimme", "wissen", "wissen_dateien",
}


class ZentraleError(ValueError):
    """Verständliche Fehlermeldung für die Oberfläche und für Claude."""


def _month(value: str | None = None) -> str:
    if value:
        if not re.fullmatch(r"\d{4}-\d{2}", value):
            raise ZentraleError("Monat als JJJJ-MM angeben, z. B. 2026-12")
        return value
    return datetime.now(UTC).strftime("%Y-%m")


class Zentrale:
    """Liest und ändert Betriebe, Wissen, Anbindungen, Anrufe und Abrechnung."""

    def __init__(self, settings: Settings, registry_ref: list[TenantRegistry],
                 store: CallStore, templates_dir: Path = Path("vorlagen")):
        self.settings = settings
        # Dieselbe Liste wie im Server: nach dem Speichern sind Änderungen sofort live.
        self.registry_ref = registry_ref
        self.store = store
        self.templates_dir = Path(templates_dir)
        self.tenants_dir = Path(settings.tenants_dir)
        self._lock = asyncio.Lock()

    # ----------------------------------------------------------------- Hilfen
    @property
    def registry(self) -> TenantRegistry:
        return self.registry_ref[0]

    def _path(self, tenant_id: str) -> Path:
        if not _ID.match(tenant_id or ""):
            raise ZentraleError(f"Ungültige Betriebs-ID {tenant_id!r}")
        for suffix in (".yaml", ".yml"):
            path = self.tenants_dir / f"{tenant_id}{suffix}"
            if path.exists():
                return path
        raise ZentraleError(f"Betrieb {tenant_id!r} gibt es nicht")

    def _read_raw(self, tenant_id: str) -> dict:
        data = yaml.safe_load(self._path(tenant_id).read_text("utf-8")) or {}
        if not isinstance(data, dict):
            raise ZentraleError(f"Datei von {tenant_id!r} ist kaputt")
        return data

    def _tenant(self, tenant_id: str) -> Tenant:
        tenant = self.registry.by_id(tenant_id)
        if tenant is None:
            raise ZentraleError(f"Betrieb {tenant_id!r} ist nicht geladen")
        return tenant

    def _backup(self, path: Path) -> None:
        folder = self.tenants_dir / ".sicherung"
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        shutil.copy2(path, folder / f"{path.stem}-{stamp}{path.suffix}")
        # Nur die letzten 20 Sicherungen je Betrieb behalten.
        old = sorted(folder.glob(f"{path.stem}-*{path.suffix}"))[:-20]
        for item in old:
            item.unlink(missing_ok=True)

    def _validate_all(self, replace_id: str | None, data: dict | None) -> TenantRegistry:
        """Prüft alle Betriebe zusammen (doppelte IDs, doppelte Nummern)."""
        tenants = [t for t in self.registry.all() if t.id != replace_id]
        if data is not None:
            tenants.append(parse_tenant(data, source=data.get("id", ""),
                                        base_dir=self.tenants_dir))
        return TenantRegistry(tenants)

    def _write(self, data: dict, path: Path, header: str = "") -> None:
        text = header + yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=100)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)

    def _reload(self) -> None:
        self.registry_ref[0] = TenantRegistry.load(self.tenants_dir)

    # ------------------------------------------------------------- Übersicht
    def setup_status(self, tenant: Tenant) -> dict:
        """Was bei einem Betrieb noch fehlt, bevor er live gehen kann."""
        steps = [
            ("nummer", "Echte INLAY-Nummer eingetragen",
             any(not _PLACEHOLDER.match(n) for n in tenant.telefonnummern)),
            ("zeiten", "Öffnungszeiten gepflegt", any(tenant.oeffnungszeiten.values())),
            ("faq", "Mindestens 3 häufige Fragen", len(tenant.faq) >= 3),
            ("zustellung", "E-Mail oder Webhook für Zusammenfassungen",
             bool(tenant.email or tenant.webhooks)),
            ("leistungen", "Leistungen beschrieben", bool(tenant.leistungen)),
            ("uebergabe", "Weiterleitung an Mitarbeiter (optional)",
             bool(tenant.uebergabe_nummer)),
            ("kalender", "Google Kalender (optional)", bool(tenant.kalender)),
        ]
        required = [s for s in steps[:5]]
        done = sum(1 for s in required if s[2])
        return {
            "fortschritt": round(100 * done / len(required)),
            "bereit": done == len(required),
            "schritte": [{"key": k, "text": t, "erledigt": ok, "optional": i >= 5}
                         for i, (k, t, ok) in enumerate(steps)],
        }

    def _summary(self, tenant: Tenant, month: str) -> dict:
        usage = self.store.usage(tenant.id, month)
        inv = invoice(tenant, month, usage)
        return {
            "id": tenant.id,
            "name": tenant.name,
            "branche": tenant.branche,
            "paket": tenant.paket,
            "telefonnummern": tenant.telefonnummern,
            "geoeffnet": tenant.is_open(),
            "anrufe_monat": inv.anrufe,
            "minuten_monat": inv.minuten,
            "inklusiv_minuten": inv.inklusiv_minuten,
            "umsatz_monat": str(inv.summe_netto),
            "status": self.setup_status(tenant),
        }

    def overview(self) -> dict:
        month = _month()
        tenants = [self._summary(t, month) for t in self.registry.all()]
        today = datetime.now(UTC).strftime("%Y-%m-%d")
        calls_today = sum(
            1 for t in self.registry.all() for u in self.store.usage(t.id, month)
            if str(u.get("beginn", "")).startswith(today)
        )
        days = [(datetime.now(UTC) - timedelta(days=13 - i)).strftime("%Y-%m-%d")
                 for i in range(14)]
        per_day = dict.fromkeys(days, 0)
        for t in self.registry.all():
            for m in {d[:7] for d in days}:
                for u in self.store.usage(t.id, m):
                    day = str(u.get("beginn", ""))[:10]
                    if day in per_day:
                        per_day[day] += 1
        return {
            "monat": month,
            "tage": [{"tag": d, "anrufe": n} for d, n in per_day.items()],
            "betriebe": len(tenants),
            "anrufe_heute": calls_today,
            "anrufe_monat": sum(t["anrufe_monat"] for t in tenants),
            "minuten_monat": sum(t["minuten_monat"] for t in tenants),
            "umsatz_monat": f"{sum(float(t['umsatz_monat']) for t in tenants):.2f}",
            "fehlende_variablen": self.settings.missing_for_calls(),
            "claude_bereit": bool(self.settings.anthropic_api_key),
            "liste": tenants,
        }

    def list_tenants(self) -> list[dict]:
        month = _month()
        return [self._summary(t, month) for t in self.registry.all()]

    def get_tenant(self, tenant_id: str) -> dict:
        raw = self._read_raw(tenant_id)
        tenant = self._tenant(tenant_id)
        return {
            "id": tenant_id,
            "daten": raw,
            "yaml": self._path(tenant_id).read_text("utf-8"),
            "status": self.setup_status(tenant),
            "geoeffnet": tenant.is_open(),
            "oeffnungszeiten_text": tenant.hours_text(),
            "wissen": self.read_knowledge(tenant_id)["text"],
            "wissen_gesamt": tenant.wissen,
        }

    def templates(self) -> list[dict]:
        out = []
        for path in sorted(self.templates_dir.glob("*.yaml")):
            data = yaml.safe_load(path.read_text("utf-8")) or {}
            out.append({
                "name": path.stem,
                "branche": data.get("branche", ""),
                "leistungen": data.get("leistungen", [])[:6],
                "faq_anzahl": len(data.get("faq") or []),
                "ton": data.get("ton", ""),
            })
        return out

    # ----------------------------------------------------------- Änderungen
    async def create_tenant(self, vorlage: str, angaben: dict) -> dict:
        """Neuer Betrieb aus einer Branchen-Vorlage (wie ``inlay neu``)."""
        path = self.templates_dir / f"{vorlage}.yaml"
        if not re.fullmatch(r"[a-z0-9-]+", vorlage or "") or not path.exists():
            names = ", ".join(t["name"] for t in self.templates())
            raise ZentraleError(f"Vorlage {vorlage!r} gibt es nicht ({names})")
        if not angaben.get("name"):
            raise ZentraleError("Bitte den Namen des Betriebs angeben")
        template = yaml.safe_load(path.read_text("utf-8"))
        answers = dict(angaben)
        answers["id"] = slugify(answers.get("id") or answers["name"])
        data = build_from_template(template, answers)
        for key in ("faq", "regeln", "abfragen"):
            if key in angaben and angaben[key] is not None:
                data[key] = angaben[key]
        async with self._lock:
            target = self.tenants_dir / f"{data['id']}.yaml"
            if target.exists():
                raise ZentraleError(f"Die ID {data['id']!r} gibt es schon. Bitte eine andere.")
            try:
                self._validate_all(None, data)
            except TenantError as exc:
                raise ZentraleError(str(exc)) from exc
            self.tenants_dir.mkdir(parents=True, exist_ok=True)
            header = (f"# Erstellt in der INLAY Steuerzentrale aus der Vorlage '{vorlage}'.\n"
                      "# Alles, was hier steht, darf der Agent am Telefon sagen.\n\n")
            self._write(data, target, header)
            self._reload()
        return {"ok": True, "id": data["id"], "hinweis": self._placeholder_hint(data)}

    async def create_from_data(self, data: dict, source: str = "Entwurf") -> dict:
        """Speichert einen fertigen Betrieb (z. B. aus einem Entwurf oder Beispiel)."""
        data = {k: v for k, v in dict(data).items() if k in EDITABLE or k == "id"}
        data["id"] = slugify(str(data.get("id") or data.get("name") or ""))
        async with self._lock:
            base = data["id"]
            for n in range(2, 50):
                if not (self.tenants_dir / f"{data['id']}.yaml").exists():
                    break
                data["id"] = f"{base}-{n}"
            try:
                self._validate_all(None, data)
            except TenantError as exc:
                raise ZentraleError(str(exc)) from exc
            self.tenants_dir.mkdir(parents=True, exist_ok=True)
            header = (f"# Erstellt in der INLAY Steuerzentrale ({source}).\n"
                      "# Alles, was hier steht, darf der Agent am Telefon sagen.\n\n")
            self._write(data, self.tenants_dir / f"{data['id']}.yaml", header)
            self._reload()
        return {"ok": True, "id": data["id"], "hinweis": self._placeholder_hint(data)}

    async def load_example(self, examples_dir: Path | None = None) -> dict:
        """Legt die Beispiel-Pizzeria an (oder gibt die vorhandene zurück)."""
        if self.registry.by_id("pizzeria-roma"):
            return {"ok": True, "id": "pizzeria-roma", "hinweis": "Gibt es schon"}
        folders = [Path(examples_dir)] if examples_dir else \
            [Path("beispiele"), Path(__file__).resolve().parents[2] / "beispiele"]
        path = next((f / "pizzeria-roma.yaml" for f in folders
                     if (f / "pizzeria-roma.yaml").exists()), None)
        if path is None:
            raise ZentraleError("Beispiel-Datei beispiele/pizzeria-roma.yaml fehlt")
        data = yaml.safe_load(path.read_text("utf-8"))
        return await self.create_from_data(data, "Beispiel")

    @staticmethod
    def _placeholder_hint(data: dict) -> str:
        numbers = data.get("telefonnummern") or []
        if any(_PLACEHOLDER.match(str(n)) for n in numbers):
            return ("Die Telefonnummer ist noch ein Platzhalter aus der Vorlage. Trage die "
                    "echte INLAY-Nummer von Telnyx ein, bevor der Betrieb live geht.")
        return ""

    async def update_tenant(self, tenant_id: str, aenderungen: dict) -> dict:
        """Ändert Felder eines Betriebs. Jedes genannte Feld wird komplett ersetzt.

        ``None`` als Wert entfernt das Feld. Alles wird vor dem Speichern geprüft.
        """
        if not isinstance(aenderungen, dict) or not aenderungen:
            raise ZentraleError("Keine Änderungen angegeben")
        unknown = set(aenderungen) - EDITABLE
        if unknown:
            raise ZentraleError(
                f"Diese Felder gibt es nicht: {', '.join(sorted(unknown))}. "
                f"Erlaubt: {', '.join(sorted(EDITABLE))}"
            )
        async with self._lock:
            path = self._path(tenant_id)
            data = copy.deepcopy(self._read_raw(tenant_id))
            for key, value in aenderungen.items():
                if value is None:
                    data.pop(key, None)
                else:
                    data[key] = value
            data["id"] = tenant_id
            try:
                self._validate_all(tenant_id, data)
            except TenantError as exc:
                raise ZentraleError(str(exc)) from exc
            header = self._header(path)
            self._backup(path)
            self._write(data, path, header)
            self._reload()
        return {"ok": True, "id": tenant_id, "geaendert": sorted(aenderungen),
                "hinweis": self._placeholder_hint(data)}

    async def save_yaml(self, tenant_id: str, text: str) -> dict:
        """Speichert den kompletten YAML-Text eines Betriebs (für Profis)."""
        try:
            data = yaml.safe_load(text) or {}
        except yaml.YAMLError as exc:
            raise ZentraleError(f"Kein gültiges YAML: {exc}") from exc
        if not isinstance(data, dict):
            raise ZentraleError("Erwartet Felder wie 'id: ...' und 'name: ...'")
        if data.get("id") != tenant_id:
            raise ZentraleError("Die 'id' in der Datei darf man hier nicht ändern")
        async with self._lock:
            path = self._path(tenant_id)
            try:
                self._validate_all(tenant_id, data)
            except TenantError as exc:
                raise ZentraleError(str(exc)) from exc
            self._backup(path)
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(path)
            self._reload()
        return {"ok": True, "id": tenant_id}

    @staticmethod
    def _header(path: Path) -> str:
        lines = []
        for line in path.read_text("utf-8").splitlines():
            if line.startswith("#") or not line.strip():
                lines.append(line)
            else:
                break
        return "\n".join(lines) + "\n" if lines else ""

    async def delete_tenant(self, tenant_id: str) -> dict:
        """Verschiebt den Betrieb in den Papierkorb (tenants/.papierkorb), nicht endgültig."""
        async with self._lock:
            path = self._path(tenant_id)
            trash = self.tenants_dir / ".papierkorb"
            trash.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
            shutil.move(str(path), trash / f"{path.stem}-{stamp}{path.suffix}")
            self._reload()
        return {"ok": True, "id": tenant_id,
                "hinweis": "Im Papierkorb tenants/.papierkorb, kann wiederhergestellt werden."}

    async def reload(self) -> dict:
        async with self._lock:
            try:
                self._reload()
            except (TenantError, OSError, yaml.YAMLError) as exc:
                raise ZentraleError(f"Neu laden fehlgeschlagen, alte Daten bleiben: {exc}") \
                    from exc
        return {"ok": True, "betriebe": sorted(t.id for t in self.registry.all())}

    # ------------------------------------------------------------------ Wissen
    def _knowledge_name(self, tenant_id: str) -> str:
        return f"wissen/{tenant_id}.md"

    def read_knowledge(self, tenant_id: str) -> dict:
        self._path(tenant_id)
        path = self.tenants_dir / self._knowledge_name(tenant_id)
        return {"id": tenant_id, "datei": self._knowledge_name(tenant_id),
                "text": path.read_text("utf-8") if path.exists() else ""}

    async def write_knowledge(self, tenant_id: str, text: str) -> dict:
        """Speichert Zusatzwissen (Speisekarte, Preisliste ...) als Datei und verknüpft sie."""
        text = (text or "").strip()
        name = self._knowledge_name(tenant_id)
        path = self.tenants_dir / name
        async with self._lock:
            raw_path = self._path(tenant_id)
            data = self._read_raw(tenant_id)
            files = [f for f in (data.get("wissen_dateien") or []) if f != name]
            if text:
                files.append(name)
            new = dict(data)
            if files:
                new["wissen_dateien"] = files
            else:
                new.pop("wissen_dateien", None)
            path.parent.mkdir(parents=True, exist_ok=True)
            old = path.read_text("utf-8") if path.exists() else None
            if text:
                path.write_text(text + "\n", encoding="utf-8")
            elif path.exists():
                path.unlink()
            try:
                self._validate_all(tenant_id, new)
            except TenantError as exc:
                # Alte Wissensdatei wiederherstellen.
                if old is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_text(old, encoding="utf-8")
                raise ZentraleError(str(exc)) from exc
            if new != data:
                header = self._header(raw_path)
                self._backup(raw_path)
                self._write(new, raw_path, header)
            self._reload()
        return {"ok": True, "id": tenant_id, "zeichen": len(text)}

    # ------------------------------------------------------- Anrufe, Abrechnung
    def calls(self, tenant_id: str, limit: int = 50) -> list[dict]:
        self._tenant(tenant_id)
        out = []
        for call in self.store.list(tenant_id)[: max(1, min(int(limit), 500))]:
            out.append({
                "call_id": call.get("call_id"),
                "beginn": call.get("beginn"),
                "anrufer": call.get("anrufer"),
                "dauer_sekunden": call.get("dauer_sekunden", 0),
                "anliegen": call.get("anliegen", []),
                "zusammenfassung": call.get("zusammenfassung", ""),
                "uebergeben_an": call.get("uebergeben_an", ""),
                "verlauf": call.get("verlauf", []),
            })
        return out

    def billing(self, monat: str | None = None) -> dict:
        month = _month(monat)
        rows = [invoice(t, month, self.store.usage(t.id, month)).to_dict()
                for t in self.registry.all()]
        total = sum(float(r["summe_netto"]) for r in rows)
        return {"monat": month, "zeilen": rows, "summe_netto": f"{total:.2f}",
                "pakete": {k: {"name": p.name, "grundpreis": str(p.grundpreis),
                               "inklusiv_minuten": p.inklusiv_minuten,
                               "minutenpreis": str(p.minutenpreis)}
                           for k, p in PLAN_PRICES.items()}}

    # ------------------------------------------------------------- Anbindungen
    async def test_webhook(self, tenant_id: str) -> dict:
        """Schickt einen Beispiel-Anruf an alle Webhooks (Make, n8n, Zapier, CRM)."""
        from ..calls import CallRecord, Request
        from ..notify import send_webhook

        tenant = self._tenant(tenant_id)
        if not tenant.webhooks:
            raise ZentraleError("Für diesen Betrieb ist noch kein Webhook eingetragen")
        record = CallRecord(call_id=f"test-{int(time.time())}", tenant_id=tenant.id,
                            tenant_name=tenant.name, anrufer="+491700000000")
        record.add_request(Request(art="rueckruf", name="Max Test", telefon="+491700000000",
                                   beschreibung="Testnachricht aus der INLAY Steuerzentrale"))
        record.zusammenfassung = "TEST: Max Test bittet um Rückruf."
        record.finish()
        async with httpx.AsyncClient(timeout=10) as client:
            ok = await send_webhook(record, tenant, client)
        return {"ok": ok, "webhooks": tenant.webhooks,
                "hinweis": "" if ok else "Mindestens ein Webhook hat nicht mit 2xx geantwortet"}

    async def system_check(self) -> list[dict]:
        from ..check import run_checks

        async with httpx.AsyncClient(timeout=15) as client:
            results = await run_checks(self.settings, client)
        return [{"name": r.name, "ok": r.ok, "detail": r.detail} for r in results]

    def options(self) -> dict:
        """Erlaubte Werte, damit Oberfläche und Claude gültige Eingaben bauen."""
        return {"pakete": list(PLANS), "wochentage": WEEKDAYS,
                "anliegen_arten": list(QUESTION_KINDS), "felder": sorted(EDITABLE)}

    # ---------------------------------------------------------- Testgespräch
    async def phone_test(self, tenant_id: str, verlauf: list[dict]) -> dict:
        """Ein Schritt im Text-Test mit dem Telefon-Agenten (ohne Telefon, fast kostenlos).

        ``verlauf`` ist eine Liste von {"rolle": "anrufer"|"agent", "text": ...}.
        """
        from anthropic import AsyncAnthropic

        from ..calls import CallRecord
        from ..prompt import build_system_prompt
        from ..speech import speakable

        if not self.settings.anthropic_api_key:
            raise ZentraleError("ANTHROPIC_API_KEY fehlt in der .env")
        tenant = self._tenant(tenant_id)
        record = CallRecord(call_id="zentrale-test", tenant_id=tenant.id,
                            tenant_name=tenant.name, anrufer="+491700000000")
        messages: list[dict] = [{"role": "user", "content": "(Anruf wird angenommen)"},
                                {"role": "assistant", "content": tenant.begruessung}]
        for turn in verlauf[-40:]:
            role = "user" if turn.get("rolle") == "anrufer" else "assistant"
            text = str(turn.get("text", "")).strip()[:2000]
            if not text:
                continue
            if messages and messages[-1]["role"] == role:
                messages[-1]["content"] += "\n" + text
            else:
                messages.append({"role": role, "content": text})
        if messages[-1]["role"] != "user":
            raise ZentraleError("Bitte zuerst etwas als Anrufer schreiben")
        client = AsyncAnthropic(api_key=self.settings.anthropic_api_key)
        # Im Text-Test gibt es keine Werkzeuge: Claude soll beschreiben, was es tun würde.
        system = build_system_prompt(tenant, caller=record.anrufer) + (
            "\n\nDies ist ein Text-Test ohne Werkzeuge. Wenn du ein Anliegen erfassen, "
            "weiterleiten oder auflegen würdest, schreibe das in eckigen Klammern dazu."
        )
        response = await client.messages.create(
            model=self.settings.anthropic_model, max_tokens=400, system=system,
            messages=messages,
        )
        text = " ".join(b.text for b in response.content if b.type == "text").strip()
        return {"antwort": speakable(text), "roh": text}


def to_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)
