# Kosten pro Minute

Listenpreise vom 02.12.2026, USD umgerechnet mit 1 € = 1,09 $, ohne MwSt.
Nach den ersten echten Anrufen mit den tatsächlichen Rechnungen vergleichen.

| Baustein | Anbieter | USD pro Minute |
| --- | --- | --- |
| Telefonie | Telnyx Voice API 0,002 + Media Streaming 0,0035 + SIP eingehend ab 0,0032 | ca. 0,0087 |
| Spracherkennung | Soniox stt-rt-v6 | 0,002 |
| Gespräch | Claude Haiku 5.5 ($0,10 / $0,50 pro 1 Mio. Tokens) | ca. 0,0015 (Annahme) |
| Stimme | ElevenLabs Flash ($0,04 pro 1.000 Zeichen, ca. 250 Zeichen/Min) | ca. 0,010 |
| **Summe** | | **ca. 0,022 $ = ca. 0,020 €** |

Dazu: Nummer ca. 1,35 $/Monat pro Kunde, Server 20 bis 50 €/Monat für alle Kunden.

Mit `STT_PROVIDER=deepgram` (Nova-3, 0,0048 bis 0,0058 $) steigt die Minute um etwa 0,3 Cent.

Kostenschutz im Code: Anrufe enden nach `INLAY_MAX_CALL_MINUTES` (Standard 15), Claude
antwortet mit höchstens 400 Tokens, Systemprompt wird zwischengespeichert.

Quellen: telnyx.com/pricing/voice-api, soniox.com/pricing, deepgram.com/pricing,
elevenlabs.io/pricing/api, Anthropic-Preisliste.
