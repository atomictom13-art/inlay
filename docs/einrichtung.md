# Server und Telnyx einrichten

Ziel: Ein Anruf auf deine Telnyx-Nummer landet beim INLAY-Agenten. Dauer etwa eine Stunde.
Die Menünamen im Telnyx-Portal können sich ändern, das Prinzip bleibt gleich.

## 1. Server

Empfehlung: eine kleine Linux-VM in Frankfurt (z. B. 2 vCPU, 4 GB RAM), mit einer
Domain, die auf die VM zeigt (z. B. `inlay.deine-domain.de`).

Am einfachsten mit dem Installationsskript. Es installiert Docker und uv, fragt deine
Schlüssel ab (`inlay einrichten`), trägt die Domain in die Caddyfile ein, startet alles und
prüft es:

```bash
git clone https://github.com/atomictom13-art/inlay.git && cd inlay
bash installieren.sh
```

Von Hand geht es so: `uv sync`, `uv run inlay einrichten`, `docker compose up -d --build`.
`https://inlay.deine-domain.de/health` zeigt unter `fehlende_variablen`, was noch fehlt.

## 2. Telnyx-Konto

1. Konto anlegen auf [telnyx.com](https://telnyx.com) und Guthaben aufladen.
2. **API Key:** Portal → *Keys & Credentials* → *API Keys* → neuen Schlüssel erstellen.
   In `.env` als `TELNYX_API_KEY`.
3. **Public Key:** Portal → *Keys & Credentials* → *Public Key*. In `.env` als
   `TELNYX_PUBLIC_KEY`. Damit prüft INLAY, dass Webhooks wirklich von Telnyx kommen.

## 3. Deutsche Nummer kaufen

Portal → *Numbers* → *Search & Buy*, Land Deutschland, Ortsnetz wählen.
Für deutsche Ortsnummern verlangt Telnyx einen Adressnachweis im Ortsnetz
(Requirements-Gruppe im Portal). Das dauert manchmal ein bis zwei Tage.

## 4. TeXML-Anwendung

1. Portal → *Voice* → *TeXML Applications* → *Add new*.
2. Name: `INLAY`.
3. *Voice Method*: **POST**, *Webhook URL*: `https://inlay.deine-domain.de/telnyx/texml`
4. Speichern.
5. Portal → *Numbers* → *My Numbers* → bei deiner Nummer die TeXML-Anwendung `INLAY`
   auswählen.

INLAY antwortet auf den Webhook selbst mit dem passenden TeXML und verbindet das Audio
mit `wss://inlay.deine-domain.de/ws`. Ein TeXML-Bin brauchst du nicht.

## 5. Nummer einem Betrieb zuordnen

Die gekaufte Nummer kommt in die YAML-Datei des Betriebs unter `telefonnummern`
(siehe [neuer-betrieb.md](neuer-betrieb.md)). Danach live schalten, ohne Neustart:
`uv run inlay neu-laden`.

## 6. Alles prüfen

```bash
uv run inlay check
```

Jede Zeile mit `[FEHL]` sagt, was noch fehlt (falscher Schlüssel, Nummer nicht im Konto,
Kalender nicht freigegeben …).

## 7. Testanruf

Ruf die Nummer an. Du solltest sofort die Begrüßung hören. Im Log
(`docker compose logs -f inlay`) steht `Anruf … von …` und am Ende
`Anruf … beendet nach …s`. Danach kommt die E-Mail an die Adresse aus der YAML-Datei.

Dashboard: `https://inlay.deine-domain.de/betriebe/<id>/anrufe?token=<INLAY_ADMIN_TOKEN>`

## Fehlersuche

| Problem | Ursache |
| --- | --- |
| Anruf klingelt, dann Ansage "Nummer nicht eingerichtet" | Nummer steht in keiner YAML-Datei, oder Format nicht `+49…` |
| Telnyx meldet Webhook-Fehler 401 | `TELNYX_PUBLIC_KEY` falsch, oder Serverzeit geht falsch |
| Stille nach dem Abheben | `INLAY_PUBLIC_HOST` falsch, oder WebSocket wird vom Proxy blockiert |
| Begrüßung kommt, dann keine Antwort | Schlüssel für Soniox, Anthropic oder ElevenLabs falsch: siehe Log |

## Später: Kosten weiter senken

- Statt Telnyx kann ein deutscher SIP-Trunk (z. B. sipgate) über einen eigenen SIP-Server
  angebunden werden. Lohnt sich erst bei vielen Kunden.
- `STT_PROVIDER=deepgram` ist eine Alternative, falls Soniox bei einem Kunden schlecht erkennt.
