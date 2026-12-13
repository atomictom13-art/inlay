# INLAY – AI phone assistant for local businesses

> **About this project:** I developed INLAY myself. It is an a working prototype of an AI phone agent for small and large businesses
> can be built: speech in, speech out, structured capture of requests, and hand-off by e-mail or webhook.
> The source code is public to **view**. Copying, running or reusing it requires written permission. See [LICENSE](LICENSE).
>
> German version: [README.de.md](README.de.md) · Tech stack: [TECH-STACK.md](TECH-STACK.md)

## What INLAY does

INLAY answers calls for restaurants, workshops, hair salons, tradespeople and other local businesses. The agent speaks with a
natural voice, answers questions from approved information, takes callback requests, appointment requests, orders and
reservations, books appointments in Google Calendar on request, and sends the business a summary by e-mail or to its own system
after every call.

**Cost:** roughly 2 to 3 cents per call minute (Telnyx, Soniox, Claude Haiku 5.5, ElevenLabs Flash; list prices as of December 2026).
See [docs/kosten.md](docs/kosten.md) (German).

## How a call works

```
Caller ──► Telnyx number ──TeXML──► INLAY /telnyx/texml
                │                        │ replies: "connect audio to wss://…/ws"
                └──── audio (WebSocket) ─► INLAY /ws
                                           Soniox (speech to text)
                                           Claude Haiku 5.5 (reply + tools)
                                           ElevenLabs Flash (text to speech)
                                        ◄── audio back
After the call: summary ──► e-mail / webhook / dashboard
```

The business's own number forwards to an INLAY number (always, or when busy or after closing time). Each INLAY number belongs to exactly one business.

## Features

- Fixed greeting with AI disclosure (EU AI Act), answers limited to approved information
- Natural call flow: short sentences, asks when unclear, has callers spell names, confirms numbers, summarises before saving
- Reads phone numbers, times, prices and abbreviations correctly
- Per-business settings: tone, common questions, extra knowledge (menu, price list), required questions per request type, custom rules, own voice
- Callbacks, appointments, orders and reservations; firm bookings in Google Calendar
- Transfer to staff during opening hours
- Silent callers: asks once, then ends the call politely
- Emergencies: refers callers to the emergency number immediately
- Summaries by e-mail and to any number of signed webhooks (with retries) and a dashboard per business
- Billing by minutes per plan, retention period for call data, maximum call length

## Project layout

| Path | Contents |
| --- | --- |
| `inlay/cli.py` | The `inlay` command with all subcommands |
| `inlay/server.py` | Web server: TeXML webhook, audio WebSocket, dashboard, `/health` |
| `inlay/zentrale/` | Control center under `/zentrale`: browser UI, API and Claude assistant with tools |
| `inlay/bot.py` | One phone call as a Pipecat pipeline |
| `inlay/prompt.py` | Instructions for the agent, built from the business's data |
| `inlay/tools.py` | The agent's tools: requests, appointments, transfer, hang-up |
| `inlay/tenants.py` | Loads and validates businesses from `tenants/*.yaml` |
| `inlay/notify.py` | Summary, e-mail, webhook |
| `inlay/storage.py` | Stores calls, deletes after the retention period, counts minutes |
| `inlay/calendar_google.py` | Google Calendar: free slots, creating appointments |
| `vorlagen/` | Templates for restaurant, hairdresser, tradespeople, car workshop, general |

Most inline comments and the docs are in German.

## Development

Requires Python 3.11 to 3.14 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest        # tests
uv run ruff check .  # style
```

For real calls locally, Telnyx needs a public HTTPS address, e.g. via `ngrok http 8000`.
Keys belong only in the `.env` file on the server, never in the repository.

See [TECH-STACK.md](TECH-STACK.md) for the full list of technologies.

## Status

The project has over 100 automated tests. It has not yet been tested on a real phone line: voice quality, response time,
interruptions and transfers over Telnyx still need checking on the first test call.
