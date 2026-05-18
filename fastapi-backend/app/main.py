"""
FastAPI application entry: routes, middleware, static files, WebSocket.
Run from project root: uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.openwebui_chats import router as openwebui_chats_router
from app.api.openwebui_knowledge import router as openwebui_knowledge_router
from app.api.openwebui_compat import router as openwebui_compat_router
from app.api.openwebui_routes import router as openwebui_router
from app.api.openwebui_tasks import router as openwebui_tasks_router
from app.api.v1 import api_v1_router
from app.api.websocket import router as websocket_router
from app.config import get_settings
from app.database import configure_engine, init_db, run_sqlite_migrations
from app.services.chunked_upload_service import ChunkedUploadService
from app.utils.logger import get_logger, setup_logging

setup_logging()
log = get_logger(__name__)

BASE_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    data_dir = Path("data")
    data_dir.mkdir(parents=True, exist_ok=True)
    upload_dir = Path(settings.UPLOAD_DIR)
    upload_dir.mkdir(parents=True, exist_ok=True)
    Path(settings.CHUNK_UPLOAD_STAGING_DIR).mkdir(parents=True, exist_ok=True)
    try:
        n = ChunkedUploadService(settings).expire_stale_sessions()
        if n:
            log.info("Removed %s stale chunk-upload sessions", n)
    except Exception:
        log.debug("chunk upload cleanup skipped", exc_info=True)

    configure_engine(settings.DATABASE_URL)
    init_db()
    run_sqlite_migrations()
    log.info("Database initialized at %s", settings.DATABASE_URL)

    yield

    log.info("Shutdown complete")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.APP_NAME,
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
    )

    # --- CORS ---
    origins = settings.cors_origin_list
    allow_all = origins == ["*"]
    origin_regex = settings.CORS_ORIGIN_REGEX.strip() or None
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins if not allow_all else ["*"],
        allow_origin_regex=origin_regex,
        allow_credentials=not allow_all,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # --- API routes (Open WebUI–compatible /api/* first) ---
    # Real chat list/detail (must register before compat stubs are removed from compat router).
    app.include_router(openwebui_chats_router)
    app.include_router(openwebui_knowledge_router)
    app.include_router(openwebui_tasks_router)
    app.include_router(openwebui_compat_router)
    app.include_router(openwebui_router)
    app.include_router(api_v1_router, prefix=settings.API_V1_PREFIX)
    app.include_router(websocket_router)

    # --- Health ---
    @app.get("/health")
    async def health():
        return {"status": "ok"}

    static_dir = BASE_DIR / "static"
    if not static_dir.is_dir():

        @app.get("/")
        async def root():
            return {"message": "API running", "docs": "/docs", "health": "/health"}

    # --- Static (Open WebUI build: copy into app/static/) — register last ---
    if static_dir.is_dir():
        app.mount(
            "/",
            StaticFiles(directory=str(static_dir), html=True),
            name="static",
        )
        log.info("Serving static files from %s", static_dir)
    else:
        log.info("No app/static directory — JSON API only (see /docs)")

    return app


app = create_app()
