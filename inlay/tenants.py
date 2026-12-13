"""Betriebe (Kunden) aus YAML-Dateien laden.

Jeder Betrieb ist eine Datei in ``tenants/``. Sie enthält alles, was der Agent
wissen und tun darf: Öffnungszeiten, Leistungen, FAQ, Regeln, Übergabe-Nummer
und wohin Zusammenfassungen geschickt werden.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

WEEKDAYS = ["mo", "di", "mi", "do", "fr", "sa", "so"]
WEEKDAY_NAMES = {
    "mo": "Montag",
    "di": "Dienstag",
    "mi": "Mittwoch",
    "do": "Donnerstag",
    "fr": "Freitag",
    "sa": "Samstag",
    "so": "Sonntag",
}
CLOSED_WORDS = {"", "geschlossen", "zu", "closed", "-"}
_SPAN = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$")
_E164 = re.compile(r"^\+[1-9]\d{6,14}$")
PLANS = ("basic", "premium", "elite", "flex")
# Arten von Anliegen, für die ein Betrieb eigene Pflichtfragen festlegen kann.
QUESTION_KINDS = ("rueckruf", "terminwunsch", "bestellung", "reservierung", "sonstiges", "termin")
# Obergrenze für Zusatzwissen (etwa 10.000 Tokens). Mehr macht jeden Anruf teurer und langsamer.
MAX_KNOWLEDGE_CHARS = 40_000
_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")


class TenantError(ValueError):
    """Fehler in der Konfiguration eines Betriebs."""


@dataclass(frozen=True)
class Span:
    start: time
    end: time

    def contains(self, t: time) -> bool:
        return self.start <= t < self.end

    def __str__(self) -> str:
        return f"{self.start:%H:%M} bis {self.end:%H:%M} Uhr"


@dataclass(frozen=True)
class FAQ:
    frage: str
    antwort: str


@dataclass(frozen=True)
class CalendarConfig:
    """Google-Kalender des Betriebs (optional)."""

    kalender_id: str
    termin_dauer_minuten: int = 60
    raster_minuten: int = 30
    vorlauf_stunden: int = 2
    max_tage_voraus: int = 14
    buchen: bool = True


@dataclass
class Tenant:
    id: str
    name: str
    branche: str
    telefonnummern: list[str]
    begruessung: str
    zeitzone: str = "Europe/Berlin"
    adresse: str = ""
    oeffnungszeiten: dict[str, list[Span]] = field(default_factory=dict)
    leistungen: list[str] = field(default_factory=list)
    faq: list[FAQ] = field(default_factory=list)
    regeln: list[str] = field(default_factory=list)
    uebergabe_nummer: str = ""
    uebergabe_nur_geoeffnet: bool = True
    email: list[str] = field(default_factory=list)
    webhooks: list[str] = field(default_factory=list)
    webhook_secret_env: str = ""
    voice_id: str = ""
    paket: str = "basic"
    kalender: CalendarConfig | None = None
    ton: str = ""
    wissen: str = ""
    abfragen: dict[str, list[str]] = field(default_factory=dict)

    @property
    def webhook_secret(self) -> str:
        """Geheimnis zum Signieren der Webhooks. Steht in der .env, nie in der YAML-Datei."""
        return os.environ.get(self.webhook_secret_env, "") if self.webhook_secret_env else ""

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.zeitzone)

    def now(self) -> datetime:
        return datetime.now(self.tz)

    def is_open(self, when: datetime | None = None) -> bool:
        when = (when or self.now()).astimezone(self.tz)
        day = WEEKDAYS[when.weekday()]
        return any(span.contains(when.time()) for span in self.oeffnungszeiten.get(day, []))

    def hours_text(self) -> str:
        lines = []
        for day in WEEKDAYS:
            spans = self.oeffnungszeiten.get(day, [])
            text = " und ".join(str(s) for s in spans) if spans else "geschlossen"
            lines.append(f"{WEEKDAY_NAMES[day]}: {text}")
        return "\n".join(lines)

    def can_transfer(self, when: datetime | None = None) -> bool:
        if not self.uebergabe_nummer:
            return False
        if self.uebergabe_nur_geoeffnet:
            return self.is_open(when)
        return True


def _parse_spans(day: str, value: object) -> list[Span]:
    if value is None or (isinstance(value, str) and value.strip().lower() in CLOSED_WORDS):
        return []
    parts = value if isinstance(value, list) else str(value).split(",")
    spans = []
    for part in parts:
        match = _SPAN.match(str(part))
        if not match:
            raise TenantError(f"Öffnungszeit für '{day}' unlesbar: {part!r} (Format 08:00-17:00)")
        h1, m1, h2, m2 = (int(x) for x in match.groups())
        start, end = time(h1, m1), time(h2, m2) if h2 < 24 else time(23, 59, 59)
        if end <= start:
            raise TenantError(f"Öffnungszeit für '{day}' endet vor dem Beginn: {part!r}")
        spans.append(Span(start, end))
    return spans


def _as_list(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value]


def _load_knowledge(data: dict, base_dir: Path | None, where: str) -> str:
    """Freitext unter ``wissen`` plus Inhalt der Dateien unter ``wissen_dateien``."""
    parts = []
    text = str(data.get("wissen") or "").strip()
    if text:
        parts.append(text)
    files = _as_list(data.get("wissen_dateien"))
    if files and base_dir is None:
        raise TenantError(f"'wissen_dateien'{where} geht nur in Dateien unter tenants/")
    for name in files:
        root = Path(base_dir).resolve()
        path = (root / name).resolve()
        if not path.is_relative_to(root):
            raise TenantError(f"Wissensdatei {name!r}{where} muss unter tenants/ liegen")
        if path.suffix.lower() not in (".md", ".txt"):
            raise TenantError(f"Wissensdatei {name!r}{where}: nur .md oder .txt")
        if not path.is_file():
            raise TenantError(f"Wissensdatei {name!r}{where} nicht gefunden")
        content = path.read_text(encoding="utf-8").strip()
        if content:
            parts.append(content)
    knowledge = "\n\n".join(parts)
    if len(knowledge) > MAX_KNOWLEDGE_CHARS:
        raise TenantError(
            f"Zusatzwissen{where} ist zu lang ({len(knowledge)} Zeichen, höchstens "
            f"{MAX_KNOWLEDGE_CHARS}). Kürze es auf das, was Anrufer wirklich fragen."
        )
    return knowledge


def _parse_questions(raw: object, where: str) -> dict[str, list[str]]:
    if not raw:
        return {}
    if not isinstance(raw, dict):
        raise TenantError(f"'abfragen'{where} muss je Anliegen eine Liste von Fragen sein")
    out = {}
    for kind, questions in raw.items():
        kind = str(kind).lower()
        if kind not in QUESTION_KINDS:
            raise TenantError(
                f"Unbekannte Anliegen-Art {kind!r} unter 'abfragen'{where} "
                f"({', '.join(QUESTION_KINDS)})"
            )
        items = [q.strip() for q in _as_list(questions) if q and q.strip()]
        if items:
            out[kind] = items
    return out


def parse_tenant(data: dict, source: str = "", base_dir: Path | None = None) -> Tenant:
    """Prüft die Rohdaten eines Betriebs und baut daraus einen ``Tenant``.

    ``base_dir`` ist der Ordner der YAML-Datei; daraus werden ``wissen_dateien`` gelesen.
    """
    where = f" in {source}" if source else ""
    for key in ("id", "name", "telefonnummern", "begruessung"):
        if not data.get(key):
            raise TenantError(f"Pflichtfeld '{key}' fehlt{where}")

    numbers = _as_list(data["telefonnummern"])
    for number in numbers:
        if not _E164.match(number):
            raise TenantError(f"Nummer {number!r}{where} muss im Format +49... sein")

    greeting = str(data["begruessung"]).strip()
    if not re.search(r"\b(KI|künstliche Intelligenz|digitale[rn]? Assistent)", greeting, re.I):
        raise TenantError(
            f"Die Begrüßung{where} muss sagen, dass eine KI spricht (EU AI Act, Art. 50)"
        )

    hours_raw = data.get("oeffnungszeiten") or {}
    unknown = set(hours_raw) - set(WEEKDAYS)
    if unknown:
        raise TenantError(f"Unbekannte Wochentage{where}: {sorted(unknown)} (mo, di, ... so)")
    hours = {day: _parse_spans(day, hours_raw.get(day)) for day in WEEKDAYS}

    faq = []
    for item in data.get("faq") or []:
        if not item.get("frage") or not item.get("antwort"):
            raise TenantError(f"FAQ-Eintrag{where} braucht 'frage' und 'antwort'")
        faq.append(FAQ(str(item["frage"]).strip(), str(item["antwort"]).strip()))

    handover = data.get("uebergabe") or {}
    handover_number = str(handover.get("nummer") or "")
    if handover_number and not _E164.match(handover_number):
        raise TenantError(f"Übergabe-Nummer{where} muss im Format +49... sein")

    notify = data.get("benachrichtigung") or {}
    webhooks = _as_list(notify.get("webhook"))
    for url in webhooks:
        if not re.match(r"^https?://\S+$", url):
            raise TenantError(f"Webhook {url!r}{where} muss mit https:// beginnen")
    secret_env = str(notify.get("webhook_geheimnis_variable") or "")
    if secret_env and not _ENV_NAME.match(secret_env):
        raise TenantError(
            f"'webhook_geheimnis_variable'{where} ist der NAME einer Variable in der .env, "
            "z. B. ROMA_WEBHOOK_SECRET, nicht das Geheimnis selbst"
        )
    tz = str(data.get("zeitzone") or "Europe/Berlin")
    try:
        ZoneInfo(tz)
    except Exception as exc:
        raise TenantError(f"Unbekannte Zeitzone {tz!r}{where}") from exc

    plan = str(data.get("paket") or "basic").lower()
    if plan not in PLANS:
        raise TenantError(f"Unbekanntes Paket {plan!r}{where} (basic, premium, elite, flex)")

    calendar = None
    cal = data.get("kalender")
    if cal:
        if str(cal.get("typ", "google")).lower() != "google":
            raise TenantError(f"Kalender-Typ{where}: bisher nur 'google'")
        if not cal.get("kalender_id"):
            raise TenantError(f"Kalender{where} braucht 'kalender_id'")
        try:
            calendar = CalendarConfig(
                kalender_id=str(cal["kalender_id"]),
                termin_dauer_minuten=int(cal.get("termin_dauer_minuten", 60)),
                raster_minuten=int(cal.get("raster_minuten", 30)),
                vorlauf_stunden=int(cal.get("vorlauf_stunden", 2)),
                max_tage_voraus=int(cal.get("max_tage_voraus", 14)),
                buchen=bool(cal.get("buchen", True)),
            )
        except (TypeError, ValueError) as exc:
            raise TenantError(f"Kalender-Einstellung{where} ist keine Zahl") from exc
        if not 5 <= calendar.termin_dauer_minuten <= 600 or calendar.raster_minuten < 5:
            raise TenantError(f"Kalender{where}: Termindauer 5 bis 600, Raster ab 5 Minuten")

    return Tenant(
        id=str(data["id"]),
        name=str(data["name"]),
        branche=str(data.get("branche") or ""),
        telefonnummern=numbers,
        begruessung=greeting,
        zeitzone=tz,
        adresse=str(data.get("adresse") or ""),
        oeffnungszeiten=hours,
        leistungen=_as_list(data.get("leistungen")),
        faq=faq,
        regeln=_as_list(data.get("regeln")),
        uebergabe_nummer=handover_number,
        uebergabe_nur_geoeffnet=bool(handover.get("nur_waehrend_oeffnungszeiten", True)),
        email=_as_list(notify.get("email")),
        webhooks=webhooks,
        webhook_secret_env=secret_env,
        voice_id=str((data.get("stimme") or {}).get("voice_id") or ""),
        paket=plan,
        kalender=calendar,
        ton=str(data.get("ton") or "").strip(),
        wissen=_load_knowledge(data, base_dir, where),
        abfragen=_parse_questions(data.get("abfragen"), where),
    )


class TenantRegistry:
    """Alle Betriebe, nachschlagbar per ID oder angerufener Nummer."""

    def __init__(self, tenants: list[Tenant]):
        self._by_id: dict[str, Tenant] = {}
        self._by_number: dict[str, Tenant] = {}
        for tenant in tenants:
            if tenant.id in self._by_id:
                raise TenantError(f"Betriebs-ID doppelt vergeben: {tenant.id}")
            self._by_id[tenant.id] = tenant
            for number in tenant.telefonnummern:
                if number in self._by_number:
                    raise TenantError(f"Nummer {number} ist zwei Betrieben zugeordnet")
                self._by_number[number] = tenant

    @classmethod
    def load(cls, directory: Path) -> TenantRegistry:
        tenants = []
        for path in sorted(Path(directory).glob("*.y*ml")):
            try:
                with path.open(encoding="utf-8") as fh:
                    data = yaml.safe_load(fh) or {}
            except yaml.YAMLError as exc:
                # Meist ein fehlendes Leerzeichen oder Anführungszeichen.
                raise TenantError(f"{path.name} ist kein gültiges YAML: {exc}") from exc
            if not isinstance(data, dict):
                raise TenantError(f"{path.name}: erwartet Felder wie 'id: ...' und 'name: ...'")
            tenants.append(parse_tenant(data, source=path.name, base_dir=path.parent))
        return cls(tenants)

    def by_id(self, tenant_id: str) -> Tenant | None:
        return self._by_id.get(tenant_id)

    def by_number(self, number: str) -> Tenant | None:
        return self._by_number.get(normalize_number(number))

    def all(self) -> list[Tenant]:
        return list(self._by_id.values())

    def __len__(self) -> int:
        return len(self._by_id)


def normalize_number(number: str, national: bool = False) -> str:
    """Bringt eine Nummer in die Form +49..., z. B. aus 'sip:+4930...@...' oder '004930...'.

    Mit ``national=True`` wird auch eine deutsche Schreibweise wie '030 123456' umgewandelt.
    """
    number = (number or "").strip()
    if number.startswith("sip:"):
        number = number[4:].split("@", 1)[0]
    digits = re.sub(r"[^\d+]", "", number)
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    elif national and digits.startswith("0"):
        digits = "+49" + digits[1:]
    return digits
