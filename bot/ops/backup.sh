#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")/../.."
mkdir -p backups
stamp=$(date -u +%Y%m%dT%H%M%SZ)
docker compose exec -T db pg_dump -U metasystem -d metasystem -Fc > "backups/$stamp.dump.tmp"
mv "backups/$stamp.dump.tmp" "backups/$stamp.dump"
docker compose exec -T app python -m bot.manage export-deletions > backups/deletions.txt.tmp
mv backups/deletions.txt.tmp backups/deletions.txt
find backups -name '*.dump' -mtime +13 -delete
docker compose exec -T app python -m bot.manage cleanup
