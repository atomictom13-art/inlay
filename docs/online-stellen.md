# INLAY gratis online stellen (Render)

So läuft die Steuerzentrale mit echter Internet-Adresse (https). Dann geht auch das
Mikrofon auf dem Handy. Dauer: etwa 15 Minuten. Der Server ist kostenlos.

**Was kostet etwas?** Nur die Nutzung von Claude (Anthropic) und der Stimme (ElevenLabs),
je nachdem wie viel du testest. Ein Testgespräch kostet meist weniger als 1 Cent für Claude.

**Gut zu wissen:** Der Gratis-Server schläft nach 15 Minuten ohne Besuch ein. Beim nächsten
Öffnen dauert es etwa 1 Minute, bis er wach ist. Änderungen an Betrieben gehen bei einem
Neustart verloren. Zum Testen und Vorzeigen ist das perfekt, für echte Kunden später einen
richtigen Server nehmen (siehe README).

## 1. Schlüssel besorgen

1. **Claude:** Auf https://console.anthropic.com anmelden, unter „Billing“ etwas Guthaben
   aufladen (5 Dollar reichen lange), dann unter „API Keys“ einen Schlüssel erstellen und
   kopieren. Er beginnt mit `sk-ant-`.
2. **Stimme und Mikrofon:** Auf https://elevenlabs.io anmelden. Unten links auf dein Profil,
   „API Keys“, Schlüssel erstellen und kopieren. Unter „Voices“ eine deutsche Stimme
   aussuchen und ihre „Voice ID“ kopieren.
3. **Passwort für die Steuerzentrale:** Denk dir ein langes Passwort aus und schreib es auf.

## 2. Pull Request übernehmen

Auf GitHub den Pull Request „Steuerzentrale“ öffnen und unten auf **„Merge pull request“**
klicken, dann „Confirm merge“. Damit liegt alles im Hauptzweig.

## 3. Bei Render anlegen

1. Auf https://render.com auf **„Get Started“** und mit **GitHub** anmelden.
2. Render fragt, auf welche Repositories es zugreifen darf: **inlay** auswählen.
3. Im Dashboard oben **„New“** und dann **„Blueprint“** wählen.
4. Das Repository **inlay** auswählen, Zweig **main**. Render findet die Datei `render.yaml`.
5. Render fragt nach vier Werten. Trag ein:
   - `INLAY_ADMIN_TOKEN`: dein Passwort aus Schritt 1.3
   - `ANTHROPIC_API_KEY`: der Claude-Schlüssel
   - `ELEVENLABS_API_KEY`: der ElevenLabs-Schlüssel
   - `ELEVENLABS_VOICE_ID`: die Voice ID
6. Auf **„Apply“** klicken. Der erste Start dauert etwa 5 bis 10 Minuten.

## 4. Öffnen

Wenn bei Render „Live“ steht, oben auf die Adresse klicken (etwa
`https://inlay-xxxx.onrender.com`) und `/zentrale` anhängen:

`https://inlay-xxxx.onrender.com/zentrale`

Mit deinem Passwort anmelden. Die Beispiel-Pizzeria ist schon da. Auf dem Handy die
Adresse im Browser öffnen, links unten auf das grüne Mikrofon, grünen Hörer drücken und
sprechen. Beim ersten Mal „Mikrofon erlauben“ tippen.

**Tipp:** Im Handy-Browser „Zum Home-Bildschirm“ wählen, dann hast du ein App-Symbol.

## Wenn etwas nicht geht

- **Seite lädt lange:** Der Server wacht gerade auf, 1 Minute warten.
- **„Falsches Passwort“:** Bei Render im Dienst „inlay“ unter „Environment“ nachsehen, was
  bei `INLAY_ADMIN_TOKEN` steht.
- **Claude antwortet nicht:** Guthaben bei Anthropic prüfen.
- **Mikrofon geht nicht:** Im Browser auf das Schloss neben der Adresse tippen und das
  Mikrofon erlauben.
