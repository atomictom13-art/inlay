# Google Kalender anbinden

Mit Kalender bucht der Agent Termine fest: Er prüft freie Zeiten, schlägt zwei oder drei
vor und trägt den Termin nach Zusage direkt in den Kalender des Betriebs ein. Ohne Kalender
nimmt er nur einen Terminwunsch auf, den das Team bestätigt.

## Einmalig für INLAY: Google-Dienstkonto

Ein Dienstkonto reicht für alle Kunden.

1. [Google Cloud Console](https://console.cloud.google.com) → neues Projekt `inlay`.
2. *APIs & Dienste* → *Bibliothek* → **Google Calendar API** aktivieren.
3. *IAM & Verwaltung* → *Dienstkonten* → *Dienstkonto erstellen*, Name `inlay-kalender`.
   Keine Rollen nötig.
4. Beim Dienstkonto → *Schlüssel* → *Schlüssel hinzufügen* → *JSON*. Die Datei wird
   heruntergeladen.
5. Auf dem Server als `secrets/google.json` ablegen und in `.env` eintragen:
   `GOOGLE_SERVICE_ACCOUNT_FILE=/app/secrets/google.json` (Docker) bzw. den Pfad ohne Docker.

Die Datei ist ein Passwort: nie ins Repository, nie per Mail verschicken.

## Pro Betrieb

1. Der Betrieb öffnet seinen Google Kalender → Einstellungen des Kalenders →
   *Für bestimmte Personen freigeben* → die E-Mail-Adresse des Dienstkontos
   (`inlay-kalender@<projekt>.iam.gserviceaccount.com`) mit
   **"Änderungen an Terminen vornehmen"** hinzufügen.
2. Die Kalender-ID steht unter *Kalender integrieren* (bei Hauptkalendern ist es die
   Gmail-Adresse).
3. In der YAML-Datei des Betriebs:

```yaml
kalender:
  typ: google
  kalender_id: werkstatt.beispiel@gmail.com
  termin_dauer_minuten: 60
  raster_minuten: 30
  vorlauf_stunden: 2
  max_tage_voraus: 14
  buchen: true
```

4. `uv run inlay check` zeigt `Kalender <id>: OK`.

## Wie freie Zeiten berechnet werden

- Nur innerhalb der Öffnungszeiten aus der YAML-Datei, der ganze Termin muss hineinpassen.
- Alles, was im Kalender als "beschäftigt" steht, ist blockiert.
- Frühestens `vorlauf_stunden` ab jetzt, höchstens `max_tage_voraus` Tage im Voraus.
- Am Telefon werden höchstens fünf über den Tag verteilte Zeiten genannt.
- Direkt vor dem Eintragen prüft INLAY noch einmal, ob die Zeit frei ist.

Der Termin erscheint im Kalender als "Name: Anliegen" mit Telefonnummer in der Beschreibung
und steht außerdem in der Zusammenfassung als "Termin (gebucht)".

## Grenzen

- Ein Kalender pro Betrieb, alle Termine gleich lang. Mehrere Mitarbeiter oder
  unterschiedliche Leistungsdauern sind ein späterer Ausbau.
- Microsoft 365 und Buchungstools wie Cal.com sind noch nicht angebunden. Bis dahin
  geht das über den Webhook (z. B. mit Make oder n8n).
