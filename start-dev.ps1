Set-Location $PSScriptRoot

if (-not (Test-Path "backend/.env")) {
    Write-Host "Missing backend/.env"
    Write-Host "Copy backend/.env.example to backend/.env and set GROQ_API_KEY."
    exit 1
}

Write-Host "Starting SmartScan in Docker dev mode (live reload, no image rebuild)."
Write-Host "Rebuild only if you change requirements.txt or a Dockerfile: add --build"
docker compose -f docker-compose.yml -f docker-compose.dev.yml up @args
