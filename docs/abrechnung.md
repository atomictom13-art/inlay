# Abrechnung

INLAY zählt nach jedem Anruf die Dauer pro Betrieb und rechnet nach dem Paket aus der
YAML-Datei (`paket:`) ab.

| Paket | Grundpreis | Inklusive | Jede weitere Minute |
| --- | --- | --- | --- |
| Basic | 79 € | 150 Min. | 0,20 € |
| Premium | 149 € | 600 Min. | 0,15 € |
| Elite | 359 € | 1.800 Min. | 0,13 € |
| Flex | 59 € | 0 Min. | 0,17 € |

Alle Preise netto. Gezählt wird sekundengenau, die Monatssumme wird auf volle Minuten
aufgerundet. Der Monat richtet sich nach UTC (ein Anruf um 00:30 Uhr deutscher Zeit am
Monatsersten zählt noch zum Vormonat).

## Monatsübersicht

Im Terminal:

```bash
uv run inlay abrechnung 2026-12
```

Oder als JSON für eine Buchhaltung oder Rechnungsvorlage:
`https://inlay.deine-domain.de/abrechnung/2026-12?token=<INLAY_ADMIN_TOKEN>`

## Daten

Die Zählung liegt in `data/usage/<betrieb>/<JJJJ-MM>.jsonl`: nur Anruf-ID, Beginn und
Dauer, keine Telefonnummern oder Inhalte. Diese Dateien werden nicht nach 30 Tagen gelöscht,
weil Abrechnungsdaten aufbewahrt werden müssen. Sichere den Ordner `data/` regelmäßig.

Die Preise stehen in `inlay/billing.py`. Ändern sich die Pakete, dort anpassen.
