#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-8080}"

echo "Starting Fluidflow Web UI at http://${HOST}:${PORT}"
exec env PHP_CLI_SERVER_WORKERS=4 \
  php -d upload_max_filesize=2G -d post_max_size=2G \
  -S "${HOST}:${PORT}" -t "${ROOT_DIR}/web"
