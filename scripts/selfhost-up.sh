#!/usr/bin/env bash
# Local-only upstream Flagsmith deployment for the TUNELOCK self-hosted demo.
# It intentionally does not touch TUNELOCK's Cloud credentials or repository.
set -euo pipefail

command -v docker >/dev/null || { echo 'Docker CLI not found. Start Docker Desktop/Engine and enable WSL integration.' >&2; exit 1; }
docker info >/dev/null 2>&1 || { echo 'Docker engine not running. Start Docker Desktop/Engine.' >&2; exit 1; }
docker compose version >/dev/null || { echo 'Docker Compose v2 is required.' >&2; exit 1; }
command -v curl >/dev/null || { echo 'curl is required.' >&2; exit 1; }

DIR="${1:-$HOME/flagsmith-local}"
mkdir -p "$DIR"
FILE="$DIR/compose.yaml"
if [[ ! -f "$FILE" ]]; then
  curl -fsSLo "$FILE" 'https://raw.githubusercontent.com/Flagsmith/flagsmith/main/docker-compose.yml'
  echo "Downloaded upstream Flagsmith Compose to $FILE"
else
  echo "Using existing $FILE (not overwriting local configuration)"
fi

docker compose -f "$FILE" config --quiet
printf '\nStarting upstream Flagsmith (LOCAL DEVELOPMENT ONLY; example credentials).\n'
docker compose -f "$FILE" up -d
docker compose -f "$FILE" ps
printf '\nNext: visit http://localhost:8000/signup and create a local organisation, project, and environment.\n'
printf 'Do not expose this upstream demo to the Internet.\n'
