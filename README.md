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
- Frontend: React + Vite, served by nginx in Docker (host port 5173)
- Backend: Python + FastAPI (port 8000)
- AI Orchestration: LangChain
- Vector Database: Qdrant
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

2. Start the stack

From this directory (`SmartScan/`):

```
docker compose up --build
```

Or run `./start-dev.sh`.

- App UI: http://localhost:5173
- Backend API: http://localhost:8000
- Backend health: http://localhost:8000/health
- Qdrant: http://localhost:6333/dashboard

Browser calls the backend at `http://localhost:8000` (`VITE_API_URL`). The backend reaches Qdrant at `http://qdrant:6333` on the Compose network.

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
