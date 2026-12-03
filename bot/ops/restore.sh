#!/bin/sh
# Restore into stopped deployment. A CURRENT deletion journal is required.
set -eu
cd "$(dirname "$0")/../.."
test -f "$1"
test -f "$2"
docker compose stop app worker
journal=$(mktemp)
trap 'rm -f "$journal"' EXIT
chmod 600 "$journal"
cat "$2" > "$journal"
# Capture fsynced deletions after stopping the app, including deletions after the supplied export.
docker compose run --rm -T --no-deps app python -m bot.manage export-deletions-journal >> "$journal"
docker compose exec -T db pg_restore -U metasystem -d metasystem --clean --if-exists < "$1"
docker compose run --rm -T --no-deps app python -m bot.manage apply-deletions < "$journal"
docker compose up -d app worker
