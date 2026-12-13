"""Ein Befehl für alles: ``uv run inlay <befehl>``.

    inlay                  Server starten (wie "inlay start")
    inlay einrichten       Schlüssel Schritt für Schritt in die .env eintragen
    inlay check            Prüfen, ob alle Schlüssel, Nummern und Kalender funktionieren
    inlay neu              Neuen Betrieb aus einer Branchen-Vorlage anlegen
    inlay test <betrieb>   Mit dem Agenten eines Betriebs schreiben (ohne Telefon)
    inlay neu-laden        Geänderte Betriebe live schalten, ohne Neustart
    inlay abrechnung JJJJ-MM   Minuten und Beträge je Betrieb für einen Monat
"""

from __future__ import annotations

import sys
from pathlib import Path

HELP = __doc__.split("\n", 2)[2]


def _tenant_file(name: str) -> str:
    """Erlaubt "inlay test pizzeria-roma" statt des ganzen Pfads."""
    path = Path(name)
    if path.exists():
        return str(path)
    for candidate in (Path("tenants") / name, Path("tenants") / f"{name}.yaml"):
        if candidate.exists():
            return str(candidate)
    return name


def reload_remote() -> int:
    """Ruft /admin/neu-laden auf dem eigenen Server auf (Domain und Passwort aus der .env)."""
    import httpx
    from dotenv import load_dotenv

    from .config import load_settings

    load_dotenv()
    settings = load_settings()
    if not settings.public_host or not settings.admin_token:
        print("INLAY_PUBLIC_HOST oder INLAY_ADMIN_TOKEN fehlt in der .env (inlay einrichten).")
        return 1
    url = f"https://{settings.public_host}/admin/neu-laden"
    try:
        response = httpx.post(url, params={"token": settings.admin_token}, timeout=20)
    except httpx.HTTPError as exc:
        print(f"Server nicht erreichbar ({url}): {exc}")
        return 1
    if response.status_code == 200:
        names = ", ".join(response.json().get("betriebe", []))
        print(f"Neu geladen. Aktive Betriebe: {names}")
        return 0
    try:
        detail = response.json().get("detail", "")
    except ValueError:
        detail = response.text[:200]
    print(f"Nicht geladen ({response.status_code}): {detail}")
    print("Die bisherigen Betriebe bleiben aktiv. Fehler in der Datei beheben und nochmal.")
    return 1


def main(argv: list[str] | None = None) -> None:
    args = list(sys.argv[1:] if argv is None else argv)
    command = args.pop(0) if args else "start"

    if command in ("start", "server"):
        from .server import main as run
        run()
    elif command == "einrichten":
        from .einrichten import main as run
        raise SystemExit(run())
    elif command == "check":
        from .check import main as run
        run()
    elif command == "neu":
        from .neu import main as run
        raise SystemExit(run())
    elif command in ("test", "chat"):
        if len(args) != 1:
            print("Aufruf: inlay test <betrieb>, z. B. inlay test pizzeria-roma")
            raise SystemExit(2)
        from .chat import main as run
        sys.argv = ["inlay test", _tenant_file(args[0])]
        run()
    elif command == "neu-laden":
        raise SystemExit(reload_remote())
    elif command == "abrechnung":
        from .billing import main as run
        sys.argv = ["inlay abrechnung", *args]
        run()
    elif command in ("hilfe", "help", "-h", "--help"):
        print(HELP)
    else:
        print(f"Unbekannter Befehl: {command}\n")
        print(HELP)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
