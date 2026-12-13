# Tech stack

Technologies used in INLAY, taken from the project's dependency and deployment files.

## Core
- **Python** 3.11 to 3.14, packaged with **uv** and built with **hatchling**
- **Pipecat** (`pipecat-ai`): real-time voice pipeline for one phone call
- **FastAPI** and **Uvicorn**: web server, audio WebSocket, dashboard and health check
- **Anthropic Python SDK**: calls to Claude (Haiku for phone calls, Opus for the control center)
- **httpx**, **PyYAML**, **cryptography**, **python-dotenv**, **python-multipart**

## Voice and telephony
- **Telnyx**: phone numbers and call routing (TeXML webhooks, WebSocket audio streams)
- **Soniox** or **Deepgram**: speech-to-text
- **ElevenLabs**: text-to-speech (Flash model)
- **Silero VAD**: voice activity detection

## Integrations
- **Google Calendar API** (service account): booking appointments
- **SMTP**: summary e-mails after each call
- **Webhooks**: signed outgoing requests to external systems such as Make, n8n or Zapier

## Deployment and tooling
- **Docker** and **Docker Compose**, with **Caddy** for automatic HTTPS
- **Render** (Blueprint in `render.yaml`) for the free test server
- **GitHub Actions** for CI (`.github/workflows/tests.yml`)
- **pytest** and **pytest-asyncio** for tests (over 100 automated tests), **ruff** for linting
