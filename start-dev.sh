#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [[ ! -f backend/.env ]]; then
  echo "Missing backend/.env"
  echo "Copy backend/.env.example to backend/.env and set GROQ_API_KEY."
  exit 1
fi

docker compose up --build "$@"
