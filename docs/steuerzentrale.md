# Steuerzentrale: INLAY im Browser steuern, mit Claude

Die Steuerzentrale ist deine Web-Oberfläche für alles rund um INLAY. Sie läuft auf
deinem eigenen Server mit und ist unter dieser Adresse erreichbar:

```
https://<deine-domain>/zentrale
```

Dort kannst du alles per Klick erledigen oder es einfach Claude sagen. Claude
(Claude Opus 5.5) arbeitet direkt in der Steuerzentrale: legt Kunden an, ändert sie,
pflegt Wissen, testet Webhooks, wertet Anrufe und Abrechnung aus und öffnet dir dabei
die passenden Fenster.

## Starten

Die Steuerzentrale ist Teil von INLAY. Du musst nichts extra installieren.

1. Auf dem Server prüfen, dass in der `.env` diese zwei Zeilen ausgefüllt sind:
   - `INLAY_ADMIN_TOKEN=` ein langes Passwort (z. B. mit `openssl rand -hex 24` erzeugen).
     Das ist dein Passwort für die Steuerzentrale.
   - `ANTHROPIC_API_KEY=` dein Schlüssel von console.anthropic.com. Ohne ihn geht alles
     außer Claude und dem Testgespräch.
2. INLAY neu starten, damit die neue Version läuft:
   ```bash
   cd inlay
   git pull
   docker compose up -d --build
   ```
3. Im Browser `https://<deine-domain>/zentrale` öffnen und mit dem Passwort aus
   `INLAY_ADMIN_TOKEN` anmelden.

Zum Ausprobieren auf dem eigenen Computer (ohne Server):

```bash
uv sync
INLAY_ADMIN_TOKEN=test uv run inlay
```

Dann `http://localhost:8000/zentrale` öffnen, Passwort `test`.

## Bedienen

- **Links das Menü** (am Handy unten die Leiste, der Rest unter „Mehr“): jeder Punkt
  öffnet ein Fenster. Fenster kann man verschieben (an der
  Titelleiste ziehen), in der Größe ändern (Ecke unten rechts), maximieren (Doppelklick auf
  die Titelleiste), minimieren und schließen.
- **Unten die Taskleiste:** alle offenen Fenster. „Anordnen“ legt alle nebeneinander.
- **Oben die Befehlszeile (Strg+K):** Auftrag eintippen und Enter, dann startet ein neuer
  Claude-Chat damit. Oder einen Kunden oder eine App suchen und öffnen.

| App | Was du dort machst |
| --- | --- |
| Live-Test | Den Agenten anrufen, mit Stimme oder getippt (siehe unten) |
| Claude | Aufträge geben. Jeder Chat ist ein eigenes Fenster, mehrere arbeiten gleichzeitig. |
| Übersicht | Zahlen des Monats, was noch fehlt, alle Kunden mit Einrichtungsstand |
| Kunden | Alle Betriebe suchen und öffnen |
| Kunde | Ein Betrieb mit Reitern: Allgemein, Öffnungszeiten, Häufige Fragen, Regeln & Zusatzfragen, Wissen, Anbindungen (E-Mail, Webhooks für Make/n8n/Zapier, Weiterleitung, Google Kalender), YAML |
| Neuer Kunde | Branche wählen, das Wichtigste eintragen, fertig |
| Anrufe | Anrufe eines Betriebs mit Zusammenfassung, Anliegen und Gesprächsverlauf |
| Abrechnung | Minuten und Beträge je Betrieb und Monat |
| Systemcheck | Prüft alle Schlüssel, Nummern, Kalender und den Mailversand |
| Was Claude tut | Alles, was Claude in allen Chats gerade tut |

Jede Änderung ist sofort live, ohne Neustart. Vorher wird alles geprüft (z. B. ob die
Begrüßung den KI-Hinweis hat oder eine Nummer schon vergeben ist). Fehlerhafte Eingaben
werden nicht gespeichert.

## Live-Test: den Agenten anrufen wie am Telefon

Im Menü „Live-Test“ (oder „Live-Test starten“ in der Übersicht).

1. **Wer geht ran?** Einen Betrieb wählen, **„Beispiel-Pizzeria laden“** klicken
   (Pizzeria Roma mit Speisekarte, Bestellung, Lieferung und Reservierung,
   Datei `beispiele/pizzeria-roma.yaml`) oder unten **ein eigenes Unternehmen
   beschreiben**: Name, Branche, Zeiten, Preise und was der Agent tun soll.
   „Agent daraus bauen“ lässt Claude daraus einen kompletten Betrieb entwerfen.
   Den Entwurf kannst du sofort testen und mit „Als Kunden speichern“ übernehmen.
2. **Grüner Hörer:** Der Agent meldet sich mit seiner Begrüßung. Dann sprichst du
   (Mikrofon-Knopf) oder tippst unten. Mit „Freisprechen“ hört er nach jeder Antwort
   automatisch wieder zu.
3. **Unterbrechen:** Einfach reinreden, während der Agent spricht. Er hört sofort auf,
   merkt sich, was du schon gehört hast, und geht auf das Neue ein. Oder auf die Kugel,
   das Mikrofon oder die Leertaste tippen. Ohne Kopfhörer kann das eigene Echo stören:
   dann „Reinreden erlaubt“ ausschalten und zum Unterbrechen tippen.
4. **Rechts** siehst du live, was der Agent verstanden hat: Warenkorb mit Preisen und
   Summe, erfasste Anliegen (so landen sie später in der E-Mail oder im Webhook) und die
   Speisekarte. Ein Klick auf ein Gericht bestellt es als Anrufer.

Der Live-Test nutzt denselben Systemprompt, dieselben Werkzeuge und dasselbe Modell
(`ANTHROPIC_MODEL`) wie echte Anrufe. Gespeichert wird nichts.

**Schnell:** Die Antwort kommt Satz für Satz. Der erste Satz klingt schon, während Claude
noch weiterschreibt (die Zahl an der Antwort ist die Zeit bis zum ersten Wort). Wann du
fertig bist, merkt der Agent an der Pause: Endet dein Satz offen („…und“, „äh“), wartet
er etwas länger.

**Stimme:** Mit `ELEVENLABS_API_KEY` und `ELEVENLABS_VOICE_ID` spricht der Agent mit
der echten Telefonstimme. Ohne Schlüssel nimmt er die Stimme des Browsers.

**Mikrofon:** Am Laptop hört Chrome oder Edge direkt mit (Spracherkennung des Browsers).
Am Handy (iPhone und Android) nimmt die Seite deine Sätze auf und lässt sie auf dem Server
erkennen (ElevenLabs Scribe, braucht `ELEVENLABS_API_KEY`). Der Browser fragt beim
ersten Mal, ob er das Mikrofon benutzen darf: einmal „Erlauben“ tippen. Die Seite muss
über `https://` laufen, sonst sperrt das Handy das Mikrofon. Geht gar nichts, ins Feld
unten tippen und das Mikrofon der Handy-Tastatur benutzen.

## Was Claude kann

Beispiele für Aufträge:

- „Leg einen neuen Friseursalon an: Salon Schön, Hauptstraße 5 in Köln, Di bis Sa 9 bis 18 Uhr.“
- „Füg bei Pizzeria Roma die Frage ‚Liefert ihr auch?‘ hinzu, Antwort: ja, im Umkreis von 5 km.“
- „Hier ist die Speisekarte von Roma: … Mach daraus Zusatzwissen.“
- „Trag bei Roma den Make-Webhook https://hook.eu1.make.com/… ein und teste ihn.“
- „Teste den Telefon-Agenten von Salon Schön mit drei typischen Anrufen.“
- „Wer hat diesen Monat mehr Minuten als im Paket?“

Claude sagt vorher kurz, was es vorhat, du siehst jeden Schritt als Karte im Chat, und
am Ende kommt eine Zusammenfassung. Ein Chat arbeitet auch weiter, wenn du sein Fenster
schließt. Löschen macht Claude nur nach deiner ausdrücklichen Bestätigung, und auch dann
landet der Betrieb nur im Papierkorb.

## Sicherheit und Daten

- Der Anthropic-Schlüssel bleibt auf dem Server. Der Browser sieht ihn nie.
- Anmeldung mit `INLAY_ADMIN_TOKEN`, danach hält ein geschütztes Cookie die Anmeldung
  12 Stunden. Die Steuerzentrale nur über HTTPS benutzen (macht Caddy automatisch).
- Vor jeder Änderung liegt eine Sicherung in `tenants/.sicherung/` (die letzten 20 je
  Betrieb). Gelöschte Betriebe liegen in `tenants/.papierkorb/`. Zum Wiederherstellen die
  Datei zurück nach `tenants/` kopieren und in der Steuerzentrale „neu laden“ (oder Claude
  bitten).
- Die Seite lädt keine Schriften oder Skripte von fremden Servern (DSGVO).
- Chat-Verläufe liegen nur im Arbeitsspeicher und sind nach einem Neustart weg.

## Kosten von Claude in der Steuerzentrale

Nur wenn du Claude etwas fragst. Claude Opus 5.5 kostet 4 $ pro Million Eingabe-Tokens und
20 $ pro Million Ausgabe-Tokens (Stand Dezember 2026). Ein typischer Auftrag wie „Kunde
anlegen“ liegt grob bei 5 bis 20 Cent. Unten im Chat-Fenster steht, wie viele Tokens der
Chat bisher verbraucht hat. Günstiger geht es mit `ZENTRALE_EFFORT=low` oder einem anderen
Modell in `ZENTRALE_MODEL` (z. B. `claude-sonnet-5-5`).

Die Telefonate selbst nutzen weiter `ANTHROPIC_MODEL` (Claude Haiku 5.5) und werden davon
nicht teurer.

## Für Entwickler

| Datei | Inhalt |
| --- | --- |
| `inlay/zentrale/service.py` | Alle Aktionen (lesen, anlegen, ändern, Wissen, Webhook-Test, Abrechnung) |
| `inlay/zentrale/agent.py` | Claude-Werkzeuge und die Werkzeug-Schleife (Messages API, Streaming) |
| `inlay/zentrale/api.py` | HTTP-Schnittstelle unter `/zentrale/api`, Anmeldung, Streaming der Claude-Antworten |
| `inlay/zentrale/static/` | Die Oberfläche (HTML, CSS, JavaScript, ohne Build-Schritt) |

Oberfläche und Claude nutzen dieselben Funktionen aus `service.py`. Claude kann deshalb
genau das, was die Oberfläche kann, und nichts anderes (keine Shell, keine Dateien
außerhalb von `tenants/`).
