#!/usr/bin/env bash
# Usage (Docker): ./backup.sh     -> writes ./backups/fxa-backup-<date>.tar.gz
set -euo pipefail
mkdir -p backups
docker compose exec -T app flask --app wsgi backup --out /data/backups
docker compose cp app:/data/backups/. ./backups/
echo "Copy ./backups off the server (another machine / cloud drive)."
