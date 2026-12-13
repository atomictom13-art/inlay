"""Nach dem Anruf: Zusammenfassung erstellen und an den Betrieb schicken."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import smtplib
import time
from email.message import EmailMessage

import httpx
from loguru import logger

from .calls import CallRecord, fallback_summary
from .config import Settings
from .tenants import Tenant

SUMMARY_SYSTEM = (
    "Du fasst ein Telefonat für das Team eines Betriebs zusammen. Schreibe auf Deutsch, "
    "sachlich und kurz: höchstens fünf Zeilen. Nenne zuerst, was das Team tun muss "
    "(z. B. zurückrufen, Termin bestätigen), dann Name und Nummer des Anrufers, dann "
    "das Anliegen. Erfinde nichts, was nicht im Gespräch vorkommt."
)


async def summarize(record: CallRecord, settings: Settings) -> str:
    """Kurze Zusammenfassung mit Claude. Fällt bei Fehlern auf eine feste Vorlage zurück."""
    if not record.verlauf or not settings.anthropic_api_key:
        return fallback_summary(record)
    try:
        from anthropic import AsyncAnthropic

        lines = [f"{m['rolle']}: {m['text']}" for m in record.verlauf]
        requests = fallback_summary(record)
        client = AsyncAnthropic(api_key=settings.anthropic_api_key)
        response = await client.messages.create(
            model=settings.anthropic_model,
            max_tokens=600,
            system=SUMMARY_SYSTEM,
            messages=[{
                "role": "user",
                "content": "Gespräch:\n" + "\n".join(lines) + "\n\nErfasste Anliegen:\n"
                + requests,
            }],
        )
        if response.stop_reason == "refusal":
            return fallback_summary(record)
        text = "".join(b.text for b in response.content if getattr(b, "type", "") == "text")
        return text.strip() or fallback_summary(record)
    except Exception as exc:  # Netzwerk, Kontingent, ...: der Betrieb bekommt trotzdem Infos
        logger.warning(f"KI-Zusammenfassung fehlgeschlagen, nutze Vorlage: {exc}")
        return fallback_summary(record)


def build_email(record: CallRecord, tenant: Tenant, sender: str) -> EmailMessage:
    kinds = ", ".join(sorted({r.label for r in record.anliegen})) or "Anruf"
    msg = EmailMessage()
    msg["Subject"] = f"INLAY: {kinds} von {record.anrufer or 'unbekannt'}"
    msg["From"] = sender
    msg["To"] = ", ".join(tenant.email)
    minutes, seconds = divmod(record.dauer_sekunden, 60)
    body = [
        f"Neuer Anruf für {tenant.name}",
        f"Anrufer: {record.anrufer or 'unbekannt'}",
        f"Dauer: {minutes}:{seconds:02d} Min.",
        "",
        record.zusammenfassung or fallback_summary(record),
    ]
    if record.verlauf:
        body += ["", "--- Gesprächsverlauf ---"]
        body += [
            f"{'Anrufer' if m['rolle'] == 'anrufer' else 'INLAY'}: {m['text']}"
            for m in record.verlauf
        ]
    body += ["", "Diese Nachricht wurde automatisch von INLAY erstellt."]
    msg.set_content("\n".join(body))
    return msg


def _send_smtp(msg: EmailMessage, settings: Settings) -> None:
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as smtp:
        smtp.starttls()
        if settings.smtp_user:
            smtp.login(settings.smtp_user, settings.smtp_password)
        smtp.send_message(msg)


async def send_email(record: CallRecord, tenant: Tenant, settings: Settings) -> bool:
    if not tenant.email or not settings.smtp_host:
        return False
    msg = build_email(record, tenant, settings.smtp_from or settings.smtp_user)
    try:
        await asyncio.to_thread(_send_smtp, msg, settings)
        return True
    except Exception as exc:
        logger.error(f"E-Mail an {tenant.email} fehlgeschlagen: {exc}")
        return False


def sign_webhook(secret: str, timestamp: str, body: bytes) -> str:
    """HMAC-SHA256 über ``"{timestamp}.{body}"``, als Hex. So prüft der Empfänger die Herkunft."""
    mac = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256)
    return "sha256=" + mac.hexdigest()


async def send_webhook(
    record: CallRecord, tenant: Tenant, client: httpx.AsyncClient | None = None
) -> bool:
    """Schickt den Anruf als JSON an alle Webhooks des Betriebs (Make, Zapier, n8n, CRM ...)."""
    if not tenant.webhooks:
        return False
    body = json.dumps(
        {"event": "call.completed", "call": record.to_dict()}, ensure_ascii=False
    ).encode("utf-8")
    headers = {"Content-Type": "application/json", "User-Agent": "INLAY"}
    secret = tenant.webhook_secret
    if secret:
        timestamp = str(int(time.time()))
        headers["X-Inlay-Timestamp"] = timestamp
        headers["X-Inlay-Signature"] = sign_webhook(secret, timestamp, body)
    own = client is None
    client = client or httpx.AsyncClient(timeout=10)
    try:
        results = await asyncio.gather(
            *(_post_with_retry(client, url, body, headers) for url in tenant.webhooks)
        )
        return all(results)
    finally:
        if own:
            await client.aclose()


async def _post_with_retry(
    client: httpx.AsyncClient, url: str, body: bytes, headers: dict, attempts: int = 3
) -> bool:
    for attempt in range(attempts):
        try:
            response = await client.post(url, content=body, headers=headers)
            if response.status_code < 300:
                return True
            logger.error(f"Webhook {url} antwortete {response.status_code}")
            if response.status_code < 500 and response.status_code != 429:
                return False  # Fehler beim Empfänger, nochmal senden hilft nicht
        except httpx.HTTPError as exc:
            logger.error(f"Webhook {url} fehlgeschlagen: {exc}")
        if attempt < attempts - 1:
            await asyncio.sleep(2 * (attempt + 1))
    return False


async def deliver(record: CallRecord, tenant: Tenant, settings: Settings) -> None:
    """Zusammenfassung erstellen und über alle eingerichteten Wege verschicken."""
    record.zusammenfassung = await summarize(record, settings)
    await asyncio.gather(send_email(record, tenant, settings), send_webhook(record, tenant))
