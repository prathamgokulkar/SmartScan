import os
import re
import shutil
import tempfile
from fastapi import Depends, FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

from src.schemas import AuthRequest, QueryRequest, QueryResponse, UploadResponse
from src.core.config import configure_langsmith
from src.core.access import require_api_key
from src.core.accounts import authenticate, issue_token, register_user, require_user
from src.core.ls_tracing import iterate_sync_generator
from src.core.vector_store_client import IndexUnavailable, delete_user_points, user_point_count, user_sources

load_dotenv()
configure_langsmith()

app = FastAPI(title="IntelliAgent AI API")


def _parse_allowed_origins() -> list[str]:
    origins = []
    public = (os.getenv("PUBLIC_APP_URL") or "").strip().strip("\"'").rstrip("/")
    if public:
        origins.append(public)
    raw = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173")
    origins.extend(
        origin.strip().strip("\"'") for origin in raw.split(",") if origin.strip()
    )
    seen = set()
    unique = []
    for origin in origins:
        if origin not in seen:
            seen.add(origin)
            unique.append(origin)
    return unique or ["http://localhost:5173"]


app.add_middleware(
    CORSMiddleware,
    allow_origins=_parse_allowed_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/")
def read_root():
    return {"message": "Hello from the IntelliAgent Backend!"}


@app.get("/health")
def health():
    return {"status": "ok"}


_INDEX_DOWN = "The document index is unavailable right now. Your files were not changed. Try again in a moment."
_MAX_UPLOADS = 8


def _safe_pdf_name(raw: str | None) -> str:
    base = os.path.basename((raw or "document.pdf").replace("\\", "/"))
    cleaned = re.sub(r"[^A-Za-z0-9._ -]", "_", base).strip("._ ")[:120]
    if not cleaned:
        cleaned = "document.pdf"
    if not cleaned.lower().endswith(".pdf"):
        cleaned += ".pdf"
    return cleaned


def _looks_like_pdf(path: str) -> bool:
    with open(path, "rb") as handle:
        return b"%PDF-" in handle.read(1024)


@app.post("/api/register", dependencies=[Depends(require_api_key)])
def register_endpoint(body: AuthRequest):
    user = register_user(body.username, body.password)
    return {"token": issue_token(user), "username": user["username"]}


@app.post("/api/login", dependencies=[Depends(require_api_key)])
def login_endpoint(body: AuthRequest):
    user = authenticate(body.username, body.password)
    return {"token": issue_token(user), "username": user["username"]}


@app.get("/api/me", dependencies=[Depends(require_api_key)])
def me_endpoint(user: dict = Depends(require_user)):
    return {"username": user["username"]}


@app.get("/api/index-status", dependencies=[Depends(require_api_key)])
def index_status(user: dict = Depends(require_user)):
    try:
        count = user_point_count(user["id"])
        files = user_sources(user["id"]) if count else []
    except IndexUnavailable:
        raise HTTPException(status_code=503, detail=_INDEX_DOWN)
    return {"count": count, "indexed": count > 0, "files": files, "username": user["username"]}


@app.post("/api/clear-store", dependencies=[Depends(require_api_key)])
def clear_store_endpoint(user: dict = Depends(require_user)):
    try:
        delete_user_points(user["id"])
    except IndexUnavailable:
        raise HTTPException(status_code=503, detail=_INDEX_DOWN)
    return {"success": True, "message": "Your documents were cleared."}


@app.post("/api/process-invoice", response_model=UploadResponse, dependencies=[Depends(require_api_key)])
async def process_invoice_endpoint(files: list[UploadFile] = File(...), user: dict = Depends(require_user)):
    from src.agents import indexing_agent

    if not files:
        raise HTTPException(status_code=400, detail="Upload at least one PDF.")
    if len(files) > _MAX_UPLOADS:
        raise HTTPException(status_code=400, detail=f"Upload at most {_MAX_UPLOADS} PDFs at a time.")

    staged: list[tuple[str, str]] = []
    try:
        for file in files:
            safe_name = _safe_pdf_name(file.filename)
            with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
                shutil.copyfileobj(file.file, tmp)
                tmp_path = tmp.name
            staged.append((tmp_path, safe_name))
            await file.close()
            if os.path.getsize(tmp_path) > 10 * 1024 * 1024:
                raise HTTPException(status_code=413, detail=f"File '{safe_name}' is larger than 10MB.")
            if not _looks_like_pdf(tmp_path):
                raise HTTPException(status_code=400, detail=f"File '{safe_name}' is not a PDF.")

        try:
            delete_user_points(user["id"])
        except IndexUnavailable:
            raise HTTPException(status_code=503, detail=_INDEX_DOWN)

        indexed_files = []
        for tmp_path, safe_name in staged:
            indexing_agent.process_and_store_pdf(
                tmp_path, original_filename=safe_name, user_id=user["id"]
            )
            indexed_files.append(safe_name)

        return {
            "success": True,
            "message": f"Successfully processed and indexed {len(indexed_files)} PDF(s).",
            "files": indexed_files,
        }
    except HTTPException:
        raise
    except IndexUnavailable:
        raise HTTPException(status_code=503, detail=_INDEX_DOWN)
    except Exception as exc:
        print(f"INTERNAL ERROR: {exc}")
        raise HTTPException(
            status_code=500,
            detail="Indexing failed before every file finished. Upload the PDFs again.",
        )
    finally:
        for tmp_path, _safe_name in staged:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)

from fastapi.responses import StreamingResponse

@app.post("/api/query", dependencies=[Depends(require_api_key)])
async def query_endpoint(request: QueryRequest, user: dict = Depends(require_user)):
    from src.agents import qa_agent
    question = (request.question or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="Question cannot be empty.")
    if len(question) > 4000:
        raise HTTPException(status_code=400, detail="Question is too long.")
    try:
        return StreamingResponse(
            iterate_sync_generator(
                qa_agent.stream_answer_query(question, request.chat_history, user_id=user["id"])
            ),
            media_type="text/event-stream",
        )
    except Exception as exc:
        print(f"INTERNAL ERROR: {exc}")
        raise HTTPException(
            status_code=503,
            detail="The answer service is unavailable right now. Try again in a moment.",
        )

