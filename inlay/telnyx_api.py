"""Telnyx: Webhook-Signatur prüfen, TeXML bauen, Anruf weiterleiten."""

from __future__ import annotations

import base64
import time
from urllib.parse import urlencode
from xml.sax.saxutils import escape, quoteattr

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from loguru import logger

API_BASE = "https://api.telnyx.com/v2"
SIGNATURE_TOLERANCE_SECONDS = 300


def verify_signature(
    public_key_b64: str,
    body: bytes,
    signature_b64: str | None,
    timestamp: str | None,
    now: float | None = None,
) -> bool:
    """Prüft die Ed25519-Signatur, mit der Telnyx jeden Webhook unterschreibt."""
    if not signature_b64 or not timestamp:
        return False
    try:
        age = abs((now or time.time()) - int(timestamp))
    except ValueError:
        return False
    if age > SIGNATURE_TOLERANCE_SECONDS:
        return False
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64))
        key.verify(base64.b64decode(signature_b64), f"{timestamp}|".encode() + body)
        return True
    except (InvalidSignature, ValueError):
        return False


def stream_texml(public_host: str, tenant_id: str, token: str) -> str:
    """TeXML-Antwort: verbindet den Anruf per WebSocket mit unserem Server."""
    query = urlencode({"tenant": tenant_id, "token": token})
    url = f"wss://{public_host}/ws?{query}"
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        "  <Connect>\n"
        f'    <Stream url={quoteattr(url)} bidirectionalMode="rtp"></Stream>\n'
        "  </Connect>\n"
        "</Response>\n"
    )


def say_texml(text: str) -> str:
    """TeXML-Antwort, die nur einen Satz sagt und auflegt (z. B. unbekannte Nummer)."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        f'  <Say language="de-DE">{escape(text)}</Say>\n'
        "  <Hangup/>\n"
        "</Response>\n"
    )


async def transfer_call(
    api_key: str, call_control_id: str, to_number: str, client: httpx.AsyncClient | None = None
) -> bool:
    """Leitet den laufenden Anruf an eine Telefonnummer weiter."""
    url = f"{API_BASE}/calls/{call_control_id}/actions/transfer"
    headers = {"Authorization": f"Bearer {api_key}"}
    own_client = client is None
    client = client or httpx.AsyncClient(timeout=10)
    try:
        response = await client.post(url, headers=headers, json={"to": to_number})
        if response.status_code >= 300:
            logger.error(f"Telnyx-Weiterleitung fehlgeschlagen: {response.status_code} "
                         f"{response.text[:300]}")
            return False
        return True
    except httpx.HTTPError as exc:
        logger.error(f"Telnyx-Weiterleitung fehlgeschlagen: {exc}")
        return False
    finally:
        if own_client:
            await client.aclose()
