"""Ablage der Anrufe als JSON-Dateien, mit automatischer Löschung (DSGVO)."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from .calls import CallRecord

_SAFE = re.compile(r"[^A-Za-z0-9_.-]")


class CallStore:
    """Speichert jeden Anruf als ``data/calls/<betrieb>/<datum>_<id>.json``.

    Zusätzlich gibt es ``data/usage/<betrieb>/<JJJJ-MM>.jsonl`` für die Abrechnung:
    nur Anruf-ID, Beginn und Dauer, keine Nummern oder Inhalte. Diese Dateien
    fallen nicht unter die Löschfrist (Aufbewahrungspflicht für Abrechnungsdaten).
    """

    def __init__(self, data_dir: Path, retention_days: int = 30):
        self.root = Path(data_dir) / "calls"
        self.usage_root = Path(data_dir) / "usage"
        self.retention_days = retention_days

    def add_usage(self, record: CallRecord) -> None:
        folder = self.usage_root / _SAFE.sub("_", record.tenant_id)
        folder.mkdir(parents=True, exist_ok=True)
        line = {"call_id": record.call_id, "beginn": record.beginn,
                "sekunden": record.dauer_sekunden}
        with (folder / f"{record.beginn[:7]}.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(line) + "\n")

    def usage(self, tenant_id: str, month: str) -> list[dict]:
        path = self.usage_root / _SAFE.sub("_", tenant_id) / f"{_SAFE.sub('_', month)}.jsonl"
        if not path.exists():
            return []
        lines = path.read_text("utf-8").splitlines()
        return [json.loads(line) for line in lines if line.strip()]

    def save(self, record: CallRecord) -> Path:
        folder = self.root / _SAFE.sub("_", record.tenant_id)
        folder.mkdir(parents=True, exist_ok=True)
        day = record.beginn[:10]
        path = folder / f"{day}_{_SAFE.sub('_', record.call_id)[:80]}.json"
        path.write_text(json.dumps(record.to_dict(), ensure_ascii=False, indent=2), "utf-8")
        return path

    def list(self, tenant_id: str) -> list[dict]:
        folder = self.root / _SAFE.sub("_", tenant_id)
        if not folder.exists():
            return []
        files = sorted(folder.glob("*.json"), reverse=True)
        return [json.loads(p.read_text("utf-8")) for p in files]

    def purge(self, now: float | None = None) -> int:
        """Löscht Anrufe, die älter als die Aufbewahrungsfrist sind. Gibt die Anzahl zurück."""
        if self.retention_days <= 0 or not self.root.exists():
            return 0
        cutoff = (now or time.time()) - self.retention_days * 86400
        removed = 0
        for path in self.root.glob("*/*.json"):
            if path.stat().st_mtime < cutoff:
                path.unlink()
                removed += 1
        return removed
