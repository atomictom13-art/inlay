# Neuen Betrieb anlegen

Pro Kunde gibt es eine Datei in `tenants/`. Am einfachsten legst du sie mit dem
Assistenten an. Er fragt alles Wichtige ab, prüft es und schreibt die Datei:

```bash
uv run inlay neu
```

Vorlagen je Branche liegen in `vorlagen/`: `restaurant`, `friseur`, `handwerker`,
`kfz-werkstatt` und `allgemein`. Für eine neue Branche kopierst du eine Vorlage, passt sie an,
und ab dann bietet der Assistent sie mit an.

## Ablauf mit dem Kunden

1. **Infos sammeln** mit dem [Fragebogen](kundenfragebogen.md): Öffnungszeiten, Leistungen,
   häufige Fragen mit freigegebenen Antworten, Zusatzfragen, Grenzen, Weiterleitung,
   wohin die Anrufe gehen.
2. **Datei anlegen** mit `uv run inlay neu`, danach Ton, Regeln und
   Zusatzfragen direkt in der Datei verfeinern (Felder unten).
3. **Prüfen:** `uv run inlay check`
4. **Als Text testen:** `uv run inlay test <betrieb>`.
   Spiel typische, schwierige und unklare Fragen durch. Kostet fast nichts.
5. **Nummer zuordnen:** Telnyx-Nummer kaufen, in `telefonnummern` eintragen, Datei auf den
   Server legen und live schalten, ohne Neustart (laufende Anrufe bleiben):
   `uv run inlay neu-laden`.
   Bei einem Fehler in der Datei bleibt alles wie vorher, und die Antwort sagt, was falsch ist.
6. **Testanrufe** mit dem Kunden, auch mit Hintergrundlärm, Namen, Nummern und Unterbrechen.
7. **Umleitung schalten:** Der Kunde stellt bei seinem Telefonanbieter eine Rufumleitung
   auf die INLAY-Nummer ein (immer, bei besetzt oder nach Ladenschluss).
8. **AV-Vertrag** mit dem Kunden unterschreiben (siehe [dsgvo.md](dsgvo.md)).

## Felder

| Feld | Pflicht | Bedeutung |
| --- | --- | --- |
| `id` | ja | Kurze, eindeutige Kennung, z. B. `pizzeria-roma` |
| `name` | ja | Name, wie der Agent ihn sagt |
| `branche` | nein | Hilft dem Agenten beim Ton |
| `telefonnummern` | ja | INLAY-Nummer(n) bei Telnyx im Format `+49…` |
| `begruessung` | ja | Erster Satz. Muss sagen, dass eine KI spricht |
| `zeitzone` | nein | Standard `Europe/Berlin` |
| `adresse` | nein | |
| `oeffnungszeiten` | nein | `mo` bis `so`, z. B. `"08:00-12:00, 14:00-18:00"` oder `geschlossen` |
| `leistungen` | nein | Liste |
| `faq` | nein | Liste aus `frage` und `antwort` |
| `regeln` | nein | Eigene Regeln, z. B. "Keine Preise für Reparaturen nennen" |
| `uebergabe.nummer` | nein | Nummer für Weiterleitung an einen Menschen |
| `uebergabe.nur_waehrend_oeffnungszeiten` | nein | Standard `true` |
| `benachrichtigung.email` | nein | Empfänger der Zusammenfassung |
| `benachrichtigung.webhook` | nein | Eine oder mehrere URLs, die jeden Anruf als JSON bekommen (Make, Zapier, n8n, CRM), siehe [anbindungen.md](anbindungen.md) |
| `benachrichtigung.webhook_geheimnis_variable` | nein | Name einer Variable in der `.env`, mit deren Wert jeder Webhook signiert wird |
| `ton` | nein | Wie der Agent klingen soll, z. B. "locker, per Du" |
| `wissen` | nein | Längerer freigegebener Text, z. B. Preisliste |
| `wissen_dateien` | nein | Dateien unter `tenants/` (`.md` oder `.txt`), z. B. `wissen/roma-karte.md` |
| `abfragen` | nein | Zusatzfragen je Anliegen, z. B. `reservierung: [Personenzahl, Uhrzeit]` |
| `stimme.voice_id` | nein | Eigene ElevenLabs-Stimme |
| `paket` | nein | `basic` (Standard), `premium`, `elite` oder `flex`, für die Abrechnung |
| `kalender` | nein | Google Kalender für feste Buchungen, siehe [kalender.md](kalender.md) |

## Den Agenten mit Wissen füttern

- **Kurze Fakten** gehören in `faq`: Der Agent sagt genau diese Antwort.
- **Längeres Wissen** wie Speisekarte, Preisliste, Allergene oder Lieferzonen kommt als
  Textdatei nach `tenants/wissen/` und unter `wissen_dateien` in die YAML-Datei. Einfach aus
  Word oder PDF kopieren, Überschriften und Listen sind in Ordnung. Höchstens 40.000 Zeichen
  (etwa 15 Seiten). Mehr macht jeden Anruf etwas teurer und langsamer, darum nur das
  aufnehmen, was Anrufer wirklich fragen.
- **Was nie gesagt werden darf** und Sonderfälle gehören in `regeln`.
- **Was bei einem Anliegen immer gefragt werden muss** steht in `abfragen`. Der Agent kann
  das Anliegen erst speichern, wenn er die Antworten hat. Sie stehen dann einzeln in der
  E-Mail, im Dashboard und im Webhook unter `details`.

Beim Start prüft INLAY jede Datei. Fehler (falsches Nummernformat, Begrüßung ohne
KI-Hinweis, unlesbare Öffnungszeiten) stehen im Log, und der Server startet nicht,
bis sie behoben sind.

## Webhook-Format

```json
{
  "event": "call.completed",
  "call": {
    "call_id": "v3:…",
    "tenant_id": "beispiel-werkstatt",
    "anrufer": "+491701234567",
    "beginn": "2026-12-02T10:15:00+00:00",
    "ende": "2026-12-02T10:17:12+00:00",
    "dauer_sekunden": 132,
    "anliegen": [
      {"art": "terminwunsch", "name": "Anna Schmidt", "telefon": "+491707654321",
       "beschreibung": "Reifenwechsel VW Golf", "wunschtermin": "Dienstag vormittag",
       "details": {"Automarke, Modell und Baujahr": "VW Golf 7, 2016"}}
    ],
    "uebergeben_an": "",
    "zusammenfassung": "Termin bestätigen: Anna Schmidt …",
    "verlauf": [{"rolle": "agent", "text": "Guten Tag …"}, {"rolle": "anrufer", "text": "…"}]
  }
}
```
