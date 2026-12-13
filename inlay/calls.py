"""Daten eines einzelnen Anrufs: Anliegen, Verlauf, Ergebnis."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime

REQUEST_KINDS = ["rueckruf", "terminwunsch", "bestellung", "reservierung", "sonstiges"]
KIND_LABELS = {
    "rueckruf": "Rückruf",
    "terminwunsch": "Terminwunsch",
    "bestellung": "Bestellung",
    "reservierung": "Reservierung",
    "sonstiges": "Sonstiges",
    "termin": "Termin (gebucht)",
}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class Request:
    art: str
    name: str
    telefon: str
    beschreibung: str
    wunschtermin: str = ""
    details: dict[str, str] = field(default_factory=dict)
    erstellt: str = field(default_factory=_now)

    @property
    def label(self) -> str:
        return KIND_LABELS.get(self.art, self.art)


@dataclass
class CallRecord:
    call_id: str
    tenant_id: str
    tenant_name: str
    anrufer: str = ""
    angerufen: str = ""
    beginn: str = field(default_factory=_now)
    ende: str = ""
    anliegen: list[Request] = field(default_factory=list)
    uebergeben_an: str = ""
    verlauf: list[dict] = field(default_factory=list)
    zusammenfassung: str = ""

    def add_request(self, request: Request) -> None:
        self.anliegen.append(request)

    def finish(self, messages: list[dict] | None = None) -> None:
        self.ende = _now()
        if messages is not None:
            self.verlauf = transcript_from_messages(messages)

    @property
    def dauer_sekunden(self) -> int:
        if not self.ende:
            return 0
        start = datetime.fromisoformat(self.beginn)
        end = datetime.fromisoformat(self.ende)
        return max(0, int((end - start).total_seconds()))

    def to_dict(self) -> dict:
        data = asdict(self)
        data["dauer_sekunden"] = self.dauer_sekunden
        return data


def transcript_from_messages(messages: list[dict]) -> list[dict]:
    """Holt die gesprochenen Sätze (Anrufer und Agent) aus dem LLM-Kontext."""
    out = []
    for message in messages:
        role = message.get("role")
        if role not in ("user", "assistant"):
            continue
        content = message.get("content")
        if isinstance(content, str):
            text = content
        elif isinstance(content, list):
            text = " ".join(
                block.get("text", "")
                for block in content
                if isinstance(block, dict) and block.get("type") == "text"
            )
        else:
            text = ""
        text = text.strip()
        if text:
            out.append({"rolle": "anrufer" if role == "user" else "agent", "text": text})
    return out


def fallback_summary(record: CallRecord) -> str:
    """Zusammenfassung ohne KI, falls die KI-Zusammenfassung nicht klappt."""
    lines = []
    if record.anliegen:
        for req in record.anliegen:
            line = f"{req.label}: {req.name}, {req.telefon}. {req.beschreibung}"
            if req.wunschtermin:
                line += f" Wunschtermin: {req.wunschtermin}."
            if req.details:
                line += " " + "; ".join(f"{k}: {v}" for k, v in req.details.items()) + "."
            lines.append(line)
    else:
        lines.append("Kein Anliegen erfasst.")
    if record.uebergeben_an:
        lines.append(f"An {record.uebergeben_an} weitergeleitet.")
    return "\n".join(lines)
