"""Anpassung pro Betrieb: Zusatzwissen, Zusatzfragen, Ton, Vorlagen, Einrichtungs-Assistent."""

from pathlib import Path

import pytest
import yaml

from inlay.calls import CallRecord
from inlay.neu import build_from_template, list_templates, main, save_tenant, slugify
from inlay.prompt import build_system_prompt
from inlay.tenants import MAX_KNOWLEDGE_CHARS, TenantError, TenantRegistry, parse_tenant
from inlay.tools import CallTools

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "vorlagen"


def test_knowledge_text_and_file(raw_tenant, tmp_path):
    (tmp_path / "wissen").mkdir()
    (tmp_path / "wissen" / "karte.md").write_text("Pizza Margherita 9,50 Euro", "utf-8")
    raw_tenant["wissen"] = "Hunde sind willkommen."
    raw_tenant["wissen_dateien"] = ["wissen/karte.md"]
    tenant = parse_tenant(raw_tenant, base_dir=tmp_path)
    prompt = build_system_prompt(tenant)
    assert "Hunde sind willkommen." in prompt and "Margherita 9,50" in prompt


@pytest.mark.parametrize("name,content,error", [
    ("../geheim.md", "x", "unter tenants"),
    ("fehlt.md", None, "nicht gefunden"),
    ("bild.png", "x", "nur .md"),
])
def test_knowledge_file_errors(raw_tenant, tmp_path, name, content, error):
    base = tmp_path / "tenants"
    base.mkdir()
    if content is not None:
        (base / name).write_text(content, "utf-8")
    raw_tenant["wissen_dateien"] = [name]
    with pytest.raises(TenantError, match=error):
        parse_tenant(raw_tenant, base_dir=base)


def test_knowledge_too_long(raw_tenant):
    raw_tenant["wissen"] = "x" * (MAX_KNOWLEDGE_CHARS + 1)
    with pytest.raises(TenantError, match="zu lang"):
        parse_tenant(raw_tenant)


def test_tone_and_questions_in_prompt(raw_tenant):
    raw_tenant["ton"] = "Locker und per Du."
    raw_tenant["abfragen"] = {"reservierung": ["Anzahl Personen", "Uhrzeit"]}
    prompt = build_system_prompt(parse_tenant(raw_tenant))
    assert "Locker und per Du." in prompt
    assert "Bei Reservierung: frage zusätzlich nacheinander nach Anzahl Personen; Uhrzeit" in prompt


def test_unknown_question_kind(raw_tenant):
    raw_tenant["abfragen"] = {"pizza": ["Belag"]}
    with pytest.raises(TenantError, match="Anliegen-Art"):
        parse_tenant(raw_tenant)


async def test_capture_requires_details_when_questions_set(raw_tenant):
    raw_tenant["abfragen"] = {"reservierung": ["Anzahl Personen"]}
    tenant = parse_tenant(raw_tenant)
    record = CallRecord(call_id="c", tenant_id=tenant.id, tenant_name=tenant.name)
    tools = CallTools(tenant=tenant, record=record)
    args = {"art": "reservierung", "name": "Anna", "telefon": "0170 1234567",
            "beschreibung": "Tisch am Freitag"}
    result = await tools.capture_request(args)
    assert not result["ok"] and "Anzahl Personen" in result["fehlt"][0]
    result = await tools.capture_request({**args, "details": {"Anzahl Personen": 4}})
    assert result["ok"]
    assert record.anliegen[0].details == {"Anzahl Personen": "4"}
    # Andere Arten brauchen keine Details
    assert (await tools.capture_request({**args, "art": "rueckruf"}))["ok"]


def test_webhook_settings(raw_tenant, monkeypatch):
    raw_tenant["benachrichtigung"]["webhook"] = ["https://a.example/x", "https://b.example/y"]
    raw_tenant["benachrichtigung"]["webhook_geheimnis_variable"] = "WERKSTATT_SECRET"
    monkeypatch.setenv("WERKSTATT_SECRET", "abc")
    tenant = parse_tenant(raw_tenant)
    assert len(tenant.webhooks) == 2 and tenant.webhook_secret == "abc"

    raw_tenant["benachrichtigung"]["webhook_geheimnis_variable"] = "mein geheimes passwort"
    with pytest.raises(TenantError, match="NAME einer Variable"):
        parse_tenant(raw_tenant)
    raw_tenant["benachrichtigung"]["webhook_geheimnis_variable"] = ""
    raw_tenant["benachrichtigung"]["webhook"] = "ftp://x"
    with pytest.raises(TenantError, match="https"):
        parse_tenant(raw_tenant)


def test_all_templates_are_valid_and_distinct():
    templates = list_templates(TEMPLATES)
    assert {"restaurant", "friseur", "handwerker", "kfz-werkstatt", "allgemein"} <= set(templates)
    tenants = [
        parse_tenant(yaml.safe_load(p.read_text("utf-8")), source=p.name, base_dir=ROOT / "tenants")
        for p in templates.values()
    ]
    TenantRegistry(tenants)  # keine doppelten IDs oder Nummern


def test_slugify():
    assert slugify("Pizzeria Bella Ütopia!") == "pizzeria-bella-uetopia"


def test_build_from_template_replaces_name_in_greeting():
    template = yaml.safe_load((TEMPLATES / "restaurant.yaml").read_text("utf-8"))
    data = build_from_template(template, {
        "name": "Pizzeria Roma", "telefonnummer": "+4930111111", "email": "a@roma.de",
        "oeffnungszeiten": {"mo": "geschlossen", "di": "12:00-22:00"}, "faq": [],
        "uebergabe": "-",
    })
    tenant = parse_tenant(data)
    assert tenant.id == "pizzeria-roma" and "Pizzeria Roma" in tenant.begruessung
    assert tenant.faq == [] and tenant.uebergabe_nummer == "" and tenant.email == ["a@roma.de"]
    assert tenant.oeffnungszeiten["di"][0].start.hour == 12


def test_save_rejects_duplicate_number(tmp_path, raw_tenant):
    (tmp_path / "a.yaml").write_text(yaml.safe_dump(raw_tenant), "utf-8")
    data = dict(raw_tenant, id="anderer")
    with pytest.raises(TenantError, match="zwei Betrieben"):
        save_tenant(data, "kfz-werkstatt", tmp_path)


def test_wizard_end_to_end(tmp_path):
    answers = iter([
        "1",                     # Vorlage: allgemein (alphabetisch zuerst)
        "Fahrschule Blitz",      # Name
        "",                      # ID vorgeschlagen
        "Fahrschule",            # Branche
        "030 222 222",           # Nummer, deutsche Schreibweise
        "Hauptstr. 1, Köln",     # Adresse
        "", "", "", "", "", "", "",  # Öffnungszeiten aus Vorlage
        "Klasse B, Klasse A",    # Leistungen
        "Was kostet Klasse B?", "Grundgebühr 350 Euro.", "",  # eine FAQ
        "info@blitz.de",         # E-Mail
        "",                      # kein Webhook
        "-",                     # keine Weiterleitung
        "premium",               # Paket
        "Locker und herzlich",   # Ton
    ])
    out = []
    code = main(ask=lambda _q: next(answers), out=out.append,
                tenants_dir=tmp_path, templates_dir=TEMPLATES)
    assert code == 0, out
    tenant = TenantRegistry.load(tmp_path).by_id("fahrschule-blitz")
    assert tenant.ton == "Locker und herzlich" and tenant.telefonnummern == ["+4930222222"]
    assert tenant.paket == "premium" and tenant.leistungen == ["Klasse B", "Klasse A"]
    assert tenant.faq[0].antwort == "Grundgebühr 350 Euro." and "KI" in tenant.begruessung
    text = (tmp_path / "fahrschule-blitz.yaml").read_text("utf-8")
    assert text.startswith("# Erstellt mit inlay.neu")


def test_wizard_bad_number_is_not_saved(tmp_path):
    answers = iter(
        ["1", "Test", "", "", "12", "", *[""] * 7, "", "", "n", "", "", "-", "", ""]
    )
    out = []
    assert main(ask=lambda _q: next(answers), out=out.append,
                tenants_dir=tmp_path, templates_dir=TEMPLATES) == 1
    assert list(tmp_path.iterdir()) == []
    assert any("+49" in line for line in out)


def test_broken_yaml_names_file(tmp_path):
    (tmp_path / "kaputt.yaml").write_text("id: x\n  name: [y\n", "utf-8")
    with pytest.raises(TenantError, match="kaputt.yaml"):
        TenantRegistry.load(tmp_path)
