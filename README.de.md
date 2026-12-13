# INLAY – KI-Telefonassistent für lokale Betriebe

> **English version:** [README.md](README.md) · **Tech stack:** [TECH-STACK.md](TECH-STACK.md)
>
> **Über dieses Projekt:** INLAY ist ein Projekt von Tom Jander (Gründer von Inlay). Es zeigt, wie ein KI-Telefonagent
> für kleine Betriebe aufgebaut sein kann: Sprache rein, Sprache raus, Anliegen strukturiert erfassen und
> per E-Mail oder Webhook weitergeben. Der Code ist zum **Ansehen** öffentlich. Kopieren, Nutzen und Weiterverwenden
> sind ohne Genehmigung nicht erlaubt, siehe [LICENSE](LICENSE).
>
> **Was du hier siehst:** Architektur, Agent-Logik, Werkzeuge (Termine, Anliegen, Weiterleitung), Dashboard und
> Steuerzentrale, mit über 100 automatischen Tests. Ein Überblick steht unten unter „So funktioniert ein Anruf“.

INLAY nimmt Anrufe für Restaurants, Werkstätten, Salons, Handwerker und andere Betriebe an.
Der Agent spricht mit natürlicher Stimme, beantwortet freigegebene Fragen, nimmt Rückrufe,
Terminwünsche, Bestellungen und Reservierungen auf, bucht auf Wunsch fest im Google Kalender
und schickt dem Betrieb nach jedem Anruf eine Zusammenfassung per E-Mail oder an sein System.

**Kosten:** etwa 2 bis 3 Cent pro Gesprächsminute (Telnyx, Soniox, Claude Haiku 5.5,
ElevenLabs Flash; Listenpreise Dezember 2026). Siehe [docs/kosten.md](docs/kosten.md).

## Loslegen

| Schritt | Anleitung |
| --- | --- |
| 0. Steuerzentrale im Browser (alles per Klick oder mit Claude) | [docs/steuerzentrale.md](docs/steuerzentrale.md) |
| 0b. Gratis online stellen zum Testen (Render) | [docs/online-stellen.md](docs/online-stellen.md) |
| 1. Konten anlegen und Server einrichten | [docs/einrichtung.md](docs/einrichtung.md) |
| 2. Infos vom Kunden einholen | [docs/kundenfragebogen.md](docs/kundenfragebogen.md) |
| 3. Kunden anlegen und anpassen | [docs/neuer-betrieb.md](docs/neuer-betrieb.md) |
| 4. Sein System anbinden (Make, n8n, CRM) | [docs/anbindungen.md](docs/anbindungen.md) |
| 5. Termine fest buchen (optional) | [docs/kalender.md](docs/kalender.md) |
| 6. Monatlich abrechnen | [docs/abrechnung.md](docs/abrechnung.md) |
| Datenschutz | [docs/dsgvo.md](docs/dsgvo.md) |

Auf einem frischen Ubuntu-Server reicht:

```bash
git clone https://github.com/atomictom13-art/inlay.git && cd inlay
bash installieren.sh
```

## Alle Befehle

Alles läuft über einen Befehl, `uv run inlay …`:

| Befehl | Was er tut |
| --- | --- |
| `inlay einrichten` | Schlüssel Schritt für Schritt in die `.env` eintragen |
| `inlay check` | Prüft alle Schlüssel, Nummern, Kalender und den Mailversand |
| `inlay neu` | Neuen Betrieb aus einer Branchen-Vorlage anlegen |
| `inlay test <betrieb>` | Mit dem Agenten schreiben, ohne Telefon (kostet fast nichts) |
| `inlay neu-laden` | Geänderte Betriebe live schalten, ohne Neustart |
| `inlay abrechnung 2026-12` | Minuten und Beträge je Betrieb für einen Monat |
| `inlay` | Server starten (im Docker-Container passiert das von selbst) |

## So funktioniert ein Anruf

```
Anrufer ──► Telnyx-Nummer ──TeXML──► INLAY /telnyx/texml
                │                          │ antwortet: "verbinde Audio mit wss://…/ws"
                └──── Audio (WebSocket) ───► INLAY /ws
                                             Soniox (Sprache → Text)
                                             Claude Haiku 5.5 (Antwort + Werkzeuge)
                                             ElevenLabs Flash (Text → Stimme)
                                          ◄── Audio zurück
Nach dem Auflegen: Zusammenfassung ──► E-Mail / Webhook / Dashboard
```

Die Geschäftsnummer des Betriebs leitet (immer, bei besetzt oder nach Ladenschluss) auf
eine INLAY-Nummer bei Telnyx um. Jede INLAY-Nummer gehört zu genau einem Betrieb.

## Was der Agent kann

- Feste Begrüßung mit KI-Hinweis (EU AI Act), Antworten nur aus freigegebenen Infos
- Natürliche Gesprächsführung: kurze Sätze, fragt bei Unklarem nach, lässt Namen
  buchstabieren, bestätigt Nummern, fasst vor dem Speichern zusammen
- Liest Telefonnummern, Uhrzeiten, Preise und Abkürzungen richtig vor
- Erkennt Fachbegriffe und Namen des Betriebs besser (Kontext für die Spracherkennung)
- Pro Betrieb anpassbar: Ton, häufige Fragen, Zusatzwissen (Speisekarte, Preisliste),
  Pflichtfragen je Anliegen, eigene Regeln, eigene Stimme
- Rückrufe, Terminwünsche, Bestellungen, Reservierungen erfassen; Termine fest im Google
  Kalender buchen
- Weiterleitung an Mitarbeiter während der Öffnungszeiten
- Stille Anrufer: einmal nachfragen, dann freundlich auflegen
- Notfälle: verweist sofort auf die 112
- Zusammenfassung per E-Mail und an beliebig viele Webhooks (signiert, mit Wiederholung),
  Dashboard pro Betrieb
- Minutenabrechnung nach Paket, Löschfrist für Gesprächsdaten, Höchstdauer pro Anruf

## Projektaufbau

| Pfad | Inhalt |
| --- | --- |
| `inlay/cli.py` | Der Befehl `inlay` mit allen Unterbefehlen |
| `inlay/server.py` | Webserver: TeXML-Webhook, Audio-WebSocket, Dashboard, `/health` |
| `inlay/zentrale/` | Steuerzentrale unter `/zentrale`: Fenster-Oberfläche, Schnittstelle und Claude-Assistent mit Werkzeugen |
| `inlay/bot.py` | Ein Telefonat als Pipecat-Pipeline |
| `inlay/prompt.py` | Anweisungen für den Agenten, gebaut aus den Daten des Betriebs |
| `inlay/speech.py` | Text gut vorlesbar machen (Nummern, Uhrzeiten, Abkürzungen) |
| `inlay/services.py` | Spracherkennung, Claude und Stimme einrichten |
| `inlay/tools.py` | Werkzeuge des Agenten: Anliegen, Termine, Weiterleitung, Auflegen |
| `inlay/tenants.py` | Betriebe aus `tenants/*.yaml` laden und prüfen |
| `inlay/notify.py` | Zusammenfassung, E-Mail, Webhook |
| `inlay/storage.py` | Anrufe speichern, nach Frist löschen, Minuten zählen |
| `inlay/calendar_google.py` | Google Kalender: freie Zeiten, Termin eintragen |
| `inlay/billing.py` | Abrechnung nach Paket |
| `inlay/einrichten.py`, `inlay/neu.py`, `inlay/chat.py`, `inlay/check.py` | Die Assistenten hinter `inlay einrichten`, `neu`, `test`, `check` |
| `tenants/` | Ein YAML pro Kunde (bleibt auf dem Server, nicht im Repository), Wissensdateien in `tenants/wissen/` |
| `vorlagen/` | Vorlagen: Restaurant, Friseur, Handwerker, Kfz-Werkstatt, Allgemein |

## Entwickeln

Voraussetzung: Python 3.11 bis 3.14 und [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest        # Tests
uv run ruff check .  # Stil
```

Für echte Anrufe lokal braucht Telnyx eine öffentliche HTTPS-Adresse, z. B. mit
`ngrok http 8000`; die ngrok-Adresse kommt dann in `INLAY_PUBLIC_HOST`.

Schlüssel gehören nur in die `.env` auf dem Server, nie ins Repository.

## Lizenz und Nutzung

Der Quellcode ist öffentlich einsehbar, aber **nicht frei nutzbar**. Erlaubt ist das Lesen und Verlinken.
Kopieren, Ausführen, Verändern oder Weiterverwenden braucht eine schriftliche Genehmigung des Urhebers.
Details stehen in [LICENSE](LICENSE).

## Stand

Alles ist mit über 100 automatischen Tests abgesichert, aber noch nicht am echten Telefon:
Sprachqualität, Antwortzeit, Unterbrechen und Weiterleitung über Telnyx werden beim ersten
Testanruf geprüft.
