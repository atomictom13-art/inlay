"""Neuen Betrieb aus einer Branchen-Vorlage anlegen, mit Fragen im Terminal.

    uv run inlay neu

Fragt das Wichtigste ab (Name, Nummer, Zeiten, Leistungen, häufige Fragen, E-Mail),
prüft alles und schreibt ``tenants/<id>.yaml``. Feinheiten danach direkt in der Datei.
"""

from __future__ import annotations

import copy
import os
import re
import sys
from collections.abc import Callable
from pathlib import Path

import yaml

from .tenants import (
    PLANS,
    WEEKDAY_NAMES,
    WEEKDAYS,
    TenantError,
    TenantRegistry,
    normalize_number,
    parse_tenant,
)

# Relativ zum Ordner, in dem der Befehl läuft (dem Projektordner).
TEMPLATES_DIR = Path("vorlagen")
TENANTS_DIR = Path(os.getenv("INLAY_TENANTS_DIR", "tenants"))

Ask = Callable[[str], str]


def slugify(name: str) -> str:
    text = name.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:40] or "betrieb"


def list_templates(directory: Path = TEMPLATES_DIR) -> dict[str, Path]:
    return {p.stem: p for p in sorted(Path(directory).glob("*.yaml"))}


def build_from_template(template: dict, answers: dict) -> dict:
    """Setzt die Antworten in eine Vorlage ein. Leere Antworten behalten den Vorlagenwert."""
    data = copy.deepcopy(template)
    name = answers.get("name") or data["name"]
    old_name = data["name"]
    data["name"] = name
    data["id"] = answers.get("id") or slugify(name)
    # Begrüßung übernimmt den neuen Namen, der KI-Hinweis bleibt erhalten.
    data["begruessung"] = str(answers.get("begruessung") or data["begruessung"]).replace(
        old_name, name
    )
    for key in ("branche", "adresse", "paket", "ton"):
        if answers.get(key):
            data[key] = answers[key]
    if answers.get("telefonnummer"):
        data["telefonnummern"] = [normalize_number(answers["telefonnummer"], national=True)]
    hours = answers.get("oeffnungszeiten") or {}
    data.setdefault("oeffnungszeiten", {})
    for day, value in hours.items():
        if value:
            data["oeffnungszeiten"][day] = value
    if answers.get("leistungen"):
        data["leistungen"] = answers["leistungen"]
    if answers.get("faq") is not None:
        data["faq"] = answers["faq"]
    if answers.get("email"):
        data.setdefault("benachrichtigung", {})["email"] = [answers["email"]]
    if answers.get("webhook"):
        data.setdefault("benachrichtigung", {})["webhook"] = [answers["webhook"]]
    if answers.get("uebergabe") == "-":
        data.pop("uebergabe", None)
    elif answers.get("uebergabe"):
        data["uebergabe"] = {
            "nummer": normalize_number(answers["uebergabe"], national=True),
            "nur_waehrend_oeffnungszeiten": True,
        }
    return data


def to_yaml(data: dict, template_name: str) -> str:
    header = (
        f"# Erstellt mit inlay.neu aus der Vorlage '{template_name}'.\n"
        "# Alles, was hier steht, darf der Agent am Telefon sagen. Alles andere nicht.\n"
        "# Felder: docs/neuer-betrieb.md. Testen: uv run inlay test <id>\n\n"
    )
    return header + yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=100)


def save_tenant(data: dict, template_name: str, tenants_dir: Path = TENANTS_DIR) -> Path:
    """Prüft den Betrieb (auch gegen alle vorhandenen) und schreibt die Datei."""
    parse_tenant(data, source="neuer Betrieb", base_dir=tenants_dir)
    path = Path(tenants_dir) / f"{data['id']}.yaml"
    if path.exists():
        raise TenantError(f"{path.name} gibt es schon. Bitte eine andere ID wählen.")
    existing = TenantRegistry.load(tenants_dir).all()
    TenantRegistry([*existing, parse_tenant(data, base_dir=tenants_dir)])
    path.write_text(to_yaml(data, template_name), encoding="utf-8")
    return path


def _ask(ask: Ask, question: str, default: str = "") -> str:
    hint = f" [{default}]" if default else ""
    return ask(f"{question}{hint}: ").strip() or default


def interview(ask: Ask, out: Callable[[str], None],
              templates: dict[str, Path]) -> tuple[str, dict, dict]:
    """Stellt die Fragen und gibt (Vorlagenname, Vorlage, Antworten) zurück."""
    names = list(templates)
    out("Welche Vorlage passt am besten?")
    for i, name in enumerate(names, 1):
        out(f"  {i}. {name}")
    choice = _ask(ask, "Nummer der Vorlage", "1")
    try:
        template_name = names[int(choice) - 1]
    except (ValueError, IndexError):
        template_name = choice if choice in templates else names[0]
    template = yaml.safe_load(templates[template_name].read_text("utf-8"))

    answers: dict = {}
    answers["name"] = _ask(ask, "Name des Betriebs, wie der Agent ihn sagt", template["name"])
    answers["id"] = _ask(ask, "Kurze ID (ohne Leerzeichen)", slugify(answers["name"]))
    answers["branche"] = _ask(ask, "Branche", template.get("branche", ""))
    answers["telefonnummer"] = _ask(
        ask, "INLAY-Nummer bei Telnyx, z. B. 030 1234567", template["telefonnummern"][0]
    )
    answers["adresse"] = _ask(ask, "Adresse", template.get("adresse", ""))
    out("Öffnungszeiten, z. B. 08:00-12:00, 14:00-18:00 oder geschlossen.")
    hours = template.get("oeffnungszeiten") or {}
    answers["oeffnungszeiten"] = {
        day: _ask(ask, f"  {WEEKDAY_NAMES[day]}", str(hours.get(day) or "geschlossen"))
        for day in WEEKDAYS
    }
    services = _ask(ask, "Leistungen, mit Komma getrennt (leer = aus Vorlage)")
    if services:
        answers["leistungen"] = [s.strip() for s in services.split(",") if s.strip()]

    out("Häufige Fragen mit freigegebener Antwort. Leere Frage = fertig.")
    faq = []
    while True:
        question = _ask(ask, "  Frage")
        if not question:
            break
        answer = _ask(ask, "  Antwort")
        if answer:
            faq.append({"frage": question, "antwort": answer})
    if faq:
        answers["faq"] = faq
    elif _ask(ask, "Keine Fragen eingegeben. Beispiel-Fragen der Vorlage behalten? (j/n)",
              "n").lower().startswith("n"):
        answers["faq"] = []

    answers["email"] = _ask(ask, "E-Mail für die Zusammenfassungen")
    answers["webhook"] = _ask(ask, "Webhook-URL (Make, Zapier, n8n, CRM), leer = keiner")
    current = (template.get("uebergabe") or {}).get("nummer", "")
    answers["uebergabe"] = _ask(
        ask, "Nummer für Weiterleitung an einen Menschen (+49..., '-' = keine)", current
    )
    answers["paket"] = _ask(ask, f"Paket ({', '.join(PLANS)})", template.get("paket", "basic"))
    answers["ton"] = _ask(ask, "Wie soll der Agent klingen? (Enter = wie in der Vorlage)")
    return template_name, template, answers


def main(ask: Ask = input, out: Callable[[str], None] = print,
         tenants_dir: Path = TENANTS_DIR, templates_dir: Path = TEMPLATES_DIR) -> int:
    templates = list_templates(templates_dir)
    if not templates:
        out(f"Keine Vorlagen in {templates_dir} gefunden.")
        return 1
    out("Neuen Betrieb anlegen. Enter übernimmt den Wert in [Klammern].\n")
    template_name, template, answers = interview(ask, out, templates)
    data = build_from_template(template, answers)
    try:
        path = save_tenant(data, template_name, tenants_dir)
    except TenantError as exc:
        out(f"\nNicht gespeichert: {exc}")
        out("Bitte nochmal starten und korrigieren.")
        return 1
    out(f"\nGespeichert: {path}")
    out("Nächste Schritte:")
    out("  1. Datei öffnen und Regeln, Ton, Zusatzfragen (abfragen) prüfen")
    out(f"  2. Testen: uv run inlay test {data['id']}")
    out("  3. Live schalten: uv run inlay neu-laden  (oder Server neu starten)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
