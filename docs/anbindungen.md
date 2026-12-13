# Systeme des Kunden anbinden

Jeder Betrieb arbeitet mit anderen Programmen: Kassensystem, Reservierungsbuch, CRM,
Handwerkersoftware, Google Tabelle oder einfach E-Mail. INLAY muss nicht jedes davon
einzeln kennen. Es gibt drei Wege, sortiert vom einfachsten:

| Weg | Wann | Aufwand |
| --- | --- | --- |
| **E-Mail** | Kunde will nur Bescheid wissen | keiner, nur Adresse eintragen |
| **Google Kalender** | Termine sollen fest gebucht werden | 15 Minuten, siehe [kalender.md](kalender.md) |
| **Webhook + Make/Zapier/n8n** | Daten sollen automatisch in ein anderes System | 15 bis 60 Minuten je Kunde |

## Webhook: so kommt jeder Anruf in jedes System

Nach jedem Anruf schickt INLAY alle Daten als JSON an die URL(s) unter
`benachrichtigung.webhook` (Format: [neuer-betrieb.md](neuer-betrieb.md#webhook-format)).
Ein Automatisierungs-Dienst nimmt das entgegen und schreibt es in das Zielsystem. Die
eigentliche Verbindung klickst du dort zusammen, ohne Programmieren.

| Dienst | Gut für | Kosten (grob) |
| --- | --- | --- |
| [Make](https://www.make.com) | Einstieg, viele deutsche Apps, Server in der EU | Gratis-Stufe, danach ab etwa 10 € im Monat |
| [n8n](https://n8n.io) | Viele Kunden, eigener Server, keine Kosten pro Ausführung | selbst gehostet kostenlos |
| [Zapier](https://zapier.com) | Die meisten Apps | teurer |

### Beispiel mit Make: Anrufe in eine Google Tabelle

1. In Make ein neues Szenario anlegen, erstes Modul **Webhooks → Custom webhook**.
   Make zeigt eine URL wie `https://hook.eu2.make.com/abc123`.
2. Diese URL in die YAML-Datei des Betriebs eintragen:
   ```yaml
   benachrichtigung:
     webhook:
       - https://hook.eu2.make.com/abc123
   ```
   und live schalten mit `uv run inlay neu-laden`.
3. Einen Testanruf machen, oder im Terminal mit `uv run inlay test <betrieb>` ein Anliegen erfassen lassen
   und auf dem Server einen echten Anruf abwarten. Make erkennt dann die Felder.
4. Zweites Modul **Google Sheets → Add a row**. Spalten zuordnen, z. B.
   `call.anliegen[].name`, `call.anliegen[].telefon`, `call.zusammenfassung`.
5. Szenario einschalten.

Andere Ziele gehen genauso, nur das zweite Modul ist ein anderes: HubSpot, Pipedrive,
Salesforce, Trello, Slack, Microsoft Teams, WhatsApp Business, SMS, Lexoffice, sevDesk,
Notion, Airtable. Für Branchensoftware ohne eigenes Modul (z. B. viele Kassensysteme oder
Handwerkerprogramme) nimmt man das Modul **HTTP**, wenn die Software eine API hat, oder
**E-Mail**, wenn sie Aufträge per Mail annimmt.

### Mehrere Ziele

Unter `webhook` dürfen mehrere URLs stehen. INLAY schickt an alle gleichzeitig und
versucht es bei Server-Fehlern (5xx) oder Zeitüberschreitung bis zu dreimal.

### Signatur: Prüfen, dass die Daten wirklich von INLAY kommen

Wer die Webhook-URL kennt, könnte falsche Anrufe schicken. Dagegen hilft eine Signatur:

1. Ein langes Zufallsgeheimnis erzeugen: `openssl rand -hex 32`
2. In die `.env` auf dem Server, z. B. `ROMA_WEBHOOK_SECRET=…`
3. In die YAML-Datei nur den **Namen** der Variable:
   ```yaml
   benachrichtigung:
     webhook_geheimnis_variable: ROMA_WEBHOOK_SECRET
   ```

Jeder Webhook hat dann zwei Header:

- `X-Inlay-Timestamp`: Unix-Zeit in Sekunden
- `X-Inlay-Signature`: `sha256=` plus HMAC-SHA256 über `"<Timestamp>.<Body>"` mit dem Geheimnis

Der Empfänger rechnet dasselbe nach und verwirft Anfragen mit falscher Signatur oder einem
Zeitstempel, der älter als fünf Minuten ist. In n8n geht das mit einem **Crypto**-Knoten,
in Make mit der Funktion `sha256` im Modus HMAC.

## Was pro Kunde angepasst wird

| Wunsch des Kunden | Wo |
| --- | --- |
| Andere Öffnungszeiten, Adresse, Leistungen | YAML-Datei |
| Fragen, die der Agent beantworten soll | `faq` |
| Speisekarte, Preisliste, lange Infos | `wissen_dateien` |
| Bestimmte Angaben immer abfragen (Personenzahl, Kennzeichen, Adresse) | `abfragen` |
| Locker oder förmlich, duzen | `ton` |
| Darf X nie sagen, Sonderfälle | `regeln` |
| Weiterleitung an Chef oder Filiale | `uebergabe` |
| Termine fest buchen | `kalender` |
| Daten in sein System | `webhook` + Make/n8n |
| Eigene Stimme | `stimme.voice_id` |

Was darüber hinausgeht (z. B. Bestellungen live gegen ein Warenwirtschaftssystem prüfen),
braucht ein eigenes Werkzeug im Code (`inlay/tools.py`). Das lohnt sich erst, wenn mehrere
Kunden dasselbe System nutzen.
