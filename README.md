# SmartScan: A Multi-Agent RAG System
A full-stack, AI-powered application for conversing with your financial documents. This system uses a multi-agent architecture to provide intelligent, fact-checked answers from both digital and scanned PDFs.

### Features
1. Hybrid PDF Processing: Handles both digitally native and scanned (image-based) PDFs seamlessly.
2. Multi-Agent Architecture: A robust backend built with specialized agents for Orchestration, Indexing, OCR, and Q&A.
3. Conversational Q&A: Ask complex questions in natural language and get answers based on the document's content.
4. Fact-Checked Responses: Includes a Validation Agent to check the AI's answers against the source text, reducing hallucinations.
5. Persistent Memory: Utilizes a Qdrant vector database running in Docker for fast, reliable, and isolated document memory.
6. Modern UI: A sleek, responsive chat interface built with React and Tailwind CSS.
7. Fast Inference: Powered by the high-speed Groq API for near-instantaneous LLM responses.

### Architecture
- Frontend: React + Vite; production image is nginx (host port 80) with `/api` proxied to the backend
- Backend: Python + FastAPI (port 8000; also reached via the frontend origin in production)
- AI Orchestration: LangChain
- Vector Database: Qdrant (Compose network only; dashboard on 6333 in **dev** overlay)
- Embedding Model: Hugging Face all-MiniLM-L6-v2
- Language Model (LLM): Groq API
- OCR Engine: Tesseract OCR
- PDF Parsing: PyMuPDF

## Quick Start (Docker Compose)

#### Prerequisites
- Docker Desktop must be installed and running.
- A Groq API key in `backend/.env`.

1. Configure environment variables

Copy [backend/.env.example](backend/.env.example) to `backend/.env` and set:

```
GROQ_API_KEY="gsk_YourSecretKeyHere"
```

Optional compose interpolation values are documented in [.env.example](.env.example).

2. Start the stack (dev, live reload)

From this directory (`SmartScan/`):

```
docker compose -f docker-compose.yml -f docker-compose.dev.yml up
```

Or run `./start-dev.sh` / `.\start-dev.ps1`.

This bind-mounts backend/frontend source into the containers. Uvicorn `--reload` and Vite HMR pick up code edits. Do **not** add `--build` unless you changed `requirements.txt` or a Dockerfile. Compose reuses `smartscan-backend` and `smartscan-frontend-dev`; the first dev start builds the Vite image once if it is missing.

Production-style nginx frontend (static build, same-origin `/api`, Qdrant and the API not published on the host):

```
docker compose -f docker-compose.yml up --build
```

- Dev UI: http://localhost:5173 (dev overlay). Production UI: http://localhost (port 80, or `HTTP_PORT`).
- Backend API on the host: http://localhost:8000 only with the **dev** overlay.
- Health: http://localhost:5173/health in dev, or http://localhost/health in production.
- Qdrant dashboard: only with the **dev** overlay (`http://localhost:6333/dashboard`)

The production frontend image leaves `VITE_API_URL` empty so the browser calls `/api` on the same host. nginx proxies `/api` and `/health` to `backend:8000` (SSE buffering off, 12MB upload limit). Dev Vite still uses `http://localhost:8000`.

Qdrant listens only on the Compose network in production compose. Do not publish `6333` on AWS.

**AWS:** follow [docs/aws-deploy.md](docs/aws-deploy.md). The first deploy is one `t3.medium` in `ap-south-1` plus this Compose file. Set `PUBLIC_APP_URL` to that instance's public address. Do not start NAT, a load balancer, or EFS on the $100 credit.

**Check the answers still match your receipts:** [docs/one-user-engineering.md](docs/one-user-engineering.md). After the PDFs are indexed, from `backend/` run `python -m evals.run_eval`.

### API Endpoints
- GET /health: Liveness check.
- POST /api/process-invoice: Clears the old session and indexes a new PDF.
- POST /api/query: Receives a question and streams an AI-generated answer (SSE).
- POST /api/clear-store: Manually clears the vector database.

### Optional: native (non-Compose) development
Use this only if you want Vite and Uvicorn on the host. Qdrant can still run via Compose.

1. Start Qdrant: `docker compose up -d qdrant`
2. Backend (conda/venv), from `backend/`: `uvicorn main:app --reload`  
   Defaults: `QDRANT_URL=http://localhost:6333`, `ALLOWED_ORIGINS=http://localhost:5173`
3. Frontend, from `frontend/`: `npm install && npm run dev`  
   Default API base: `VITE_API_URL=http://localhost:8000`

Host OCR still needs Tesseract and Poppler on PATH (or a conda env that provides them).

```
Project Structure
SmartScan/
├── docker-compose.yml
├── frontend/
│   ├── Dockerfile
│   ├── nginx.conf
│   ├── src/
│   └── package.json
└── backend/
    ├── Dockerfile
    ├── .env
    ├── main.py
    ├── requirements.txt
    └── src/
        ├── agents/
        └── core/
```
