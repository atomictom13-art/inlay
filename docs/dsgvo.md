# DSGVO-Checkliste

Übersicht, keine Rechtsberatung. Vor dem ersten zahlenden Kunden einmal von einem
Datenschutz-Anwalt prüfen lassen.

INLAY verarbeitet Telefonate im Auftrag des Betriebs. Der Betrieb ist Verantwortlicher,
INLAY ist Auftragsverarbeiter.

## Was der Code schon tut

- **KI-Hinweis:** Die Begrüßung muss sagen, dass eine KI spricht, sonst startet der Server
  nicht (EU AI Act, Art. 50).
- **Keine Audio-Aufnahme:** Gespeichert werden nur Text-Mitschrift, Anliegen und
  Zusammenfassung (§ 201 StGB: kein Mitschnitt des gesprochenen Worts ohne Einwilligung).
- **Löschfrist:** Anrufdatensätze werden nach `INLAY_RETENTION_DAYS` (Standard 30) gelöscht.
- **Logs ohne Gesprächsinhalt:** Standard-Loglevel INFO. `LOG_LEVEL=DEBUG` nur kurz zur
  Fehlersuche, denn dann stehen Gesprächsinhalte im Log.
- **Zugriffsschutz:** Audio-WebSocket mit Token, Telnyx-Webhooks mit Signaturprüfung,
  Dashboard mit Admin-Token.
- **Getrennte Daten je Betrieb:** eigener Ordner pro Kunde.

## Was du organisatorisch brauchst

- [ ] AV-Vertrag (Art. 28 DSGVO) mit jedem Kunden, mit Liste der Unterauftragnehmer:
      Telnyx, Soniox (oder Deepgram), Anthropic, ElevenLabs, Server-Hoster, Mailanbieter.
- [ ] AV-Verträge bzw. Data Processing Addendum mit jedem dieser Anbieter abschließen
      (bieten alle als Standardvertrag an).
- [ ] Übermittlung in die USA absichern: EU-US Data Privacy Framework oder
      Standardvertragsklauseln je Anbieter prüfen und dokumentieren.
- [ ] Bei den Anbietern einstellen, dass Daten nicht zum Training genutzt werden, wo möglich
      EU-Regionen wählen.
- [ ] Technische und organisatorische Maßnahmen (TOMs) dokumentieren: Verschlüsselung (HTTPS,
      WSS), Zugriff nur für dich, Löschfrist, Backups.
- [ ] Verzeichnis von Verarbeitungstätigkeiten für INLAY anlegen.
- [ ] Textbaustein für die Datenschutzerklärung der Kunden ("Telefonassistent mit KI …").
- [ ] Ablauf für Auskunfts- und Löschanfragen: Datei unter `data/calls/<betrieb>/` finden
      und löschen.
