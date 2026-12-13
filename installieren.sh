#!/usr/bin/env bash
# INLAY auf einem frischen Ubuntu- oder Debian-Server installieren und starten.
#
#   git clone https://github.com/atomictom13-art/inlay.git && cd inlay && bash installieren.sh
#
# Das Skript installiert Docker und uv (falls noch nicht da), fragt deine Schlüssel ab,
# startet INLAY und prüft am Ende alles. Du kannst es gefahrlos mehrmals ausführen.
set -euo pipefail
cd "$(dirname "$0")"

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
SUDO=""
[ "$(id -u)" -ne 0 ] && SUDO="sudo"

if ! command -v docker >/dev/null 2>&1; then
  say "1/5 Docker wird installiert ..."
  curl -fsSL https://get.docker.com | $SUDO sh
else
  say "1/5 Docker ist schon da."
fi

if ! command -v uv >/dev/null 2>&1; then
  say "2/5 uv wird installiert ..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
else
  say "2/5 uv ist schon da."
fi

say "3/5 Programm wird vorbereitet ..."
uv sync --quiet

say "4/5 Deine Schlüssel (Enter behält vorhandene Werte)"
uv run inlay einrichten

say "5/5 INLAY wird gestartet ..."
$SUDO docker compose up -d --build
$SUDO docker compose restart caddy >/dev/null
sleep 5

say "Prüfung"
uv run inlay check || true

cat <<'TEXT'

Fertig. Wenn oben noch [FEHL] steht: Schlüssel mit "uv run inlay einrichten" korrigieren
und dann "sudo docker compose up -d" ausführen.

Nützliche Befehle:
  uv run inlay neu           neuen Betrieb anlegen
  uv run inlay test <id>     mit dem Agenten schreiben
  uv run inlay neu-laden     Änderungen live schalten
  sudo docker compose logs -f inlay    Protokoll ansehen
TEXT
