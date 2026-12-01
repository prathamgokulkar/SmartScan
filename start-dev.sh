#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [[ ! -f backend/.env ]]; then
  echo "Missing backend/.env"
  echo "Copy backend/.env.example to backend/.env and set GROQ_API_KEY."
  exit 1
fi

echo "Starting SmartScan in Docker dev mode (live reload, no image rebuild)."
echo "Rebuild only if you change requirements.txt or a Dockerfile: add --build"
docker compose -f docker-compose.yml -f docker-compose.dev.yml up "$@"
