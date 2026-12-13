"""Testen ohne Telefon: mit dem Agenten eines Betriebs im Terminal chatten.

    uv run inlay test pizzeria-roma

Nutzt denselben Systemprompt und dieselben Werkzeuge wie am Telefon, nur als Text.
So lassen sich FAQ und Regeln eines neuen Kunden schnell und fast kostenlos prüfen.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv

from .calls import CallRecord, fallback_summary
from .config import load_settings
from .prompt import build_system_prompt
from .speech import speakable
from .tenants import parse_tenant
from .tools import CallTools


def _tool_defs(tools: CallTools) -> list[dict]:
    return [
        {
            "name": schema.name,
            "description": schema.description,
            "input_schema": {
                "type": "object",
                "properties": schema.properties,
                "required": schema.required,
            },
        }
        for schema in tools.schemas()
    ]


async def chat(path: Path) -> None:
    from anthropic import AsyncAnthropic

    load_dotenv()
    settings = load_settings()
    tenant = parse_tenant(yaml.safe_load(path.read_text("utf-8")), source=path.name,
                          base_dir=path.parent)
    record = CallRecord(call_id="chat", tenant_id=tenant.id, tenant_name=tenant.name,
                        anrufer="+491700000000")
    ended = False

    async def fake_transfer(number: str) -> bool:
        print(f"   [Weiterleitung an {number}]")
        return True

    async def end_call() -> None:
        nonlocal ended
        ended = True

    tools = CallTools(tenant=tenant, record=record, transfer=fake_transfer, end_call=end_call)
    handlers = {
        "anliegen_erfassen": tools.capture_request,
        "an_mitarbeiter_uebergeben": tools.handover,
        "gespraech_beenden": tools.finish,
    }
    if not settings.anthropic_api_key:
        print("ANTHROPIC_API_KEY fehlt in der .env. Ohne Schlüssel kann der Agent nicht antworten.")
        return
    if tenant.kalender:
        print("Hinweis: Im Text-Test bucht der Agent nicht im Kalender, er notiert nur Wünsche.")
    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    system = build_system_prompt(tenant, caller=record.anrufer)
    # Die API erwartet als erste Nachricht den Anrufer; die Begrüßung folgt darauf.
    messages: list[dict] = [
        {"role": "user", "content": "(Anruf wird angenommen)"},
        {"role": "assistant", "content": tenant.begruessung},
    ]
    print("Text-Test. Schreib wie ein Anrufer. Beenden mit Strg+C.\n")
    print(f"INLAY: {tenant.begruessung}")

    while not ended:
        try:
            user = input("Sie:   ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not user:
            continue
        messages.append({"role": "user", "content": user})
        while True:
            response = await client.messages.create(
                model=settings.anthropic_model, max_tokens=400, system=system,
                tools=_tool_defs(tools), messages=messages,
            )
            messages.append({"role": "assistant", "content": response.content})
            for block in response.content:
                if block.type == "text" and block.text.strip():
                    # So, wie die Stimme es vorlesen würde.
                    print(f"INLAY: {speakable(block.text.strip())}")
            calls = [b for b in response.content if b.type == "tool_use"]
            if not calls:
                break
            results = []
            for call in calls:
                result = await handlers[call.name](call.input)
                print(f"   [{call.name}: {json.dumps(result, ensure_ascii=False)}]")
                results.append({"type": "tool_result", "tool_use_id": call.id,
                                "content": json.dumps(result, ensure_ascii=False)})
            messages.append({"role": "user", "content": results})

    print("\n--- Erfasste Anliegen ---")
    print(fallback_summary(record))


def main() -> None:
    if len(sys.argv) != 2:
        print("Aufruf: inlay test <betrieb>")
        raise SystemExit(2)
    asyncio.run(chat(Path(sys.argv[1])))


if __name__ == "__main__":
    main()
