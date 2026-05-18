# FastAPI backend skeleton

Structured API service with optional static hosting for an Open WebUI (or other) SPA build.

## Layout

- `app/main.py` — FastAPI app, CORS, lifespan (DB + dirs), route registration, static mount.
- `app/config.py` — `pydantic-settings` (`DASHSCOPE_*`, `QWEN_*`, rate limits, retries, `DATABASE_URL`, …).
- `app/api/openwebui_routes.py` — **`GET /api/models`**, **`POST /api/chat/completions`**, **`POST /api/v1/chat/completions`**, **`POST /api/chat`**, **`POST /api/uploads`** (parsing pdf/docx/xlsx/pptx).
- `app/api/v1/` — extra REST: `models_route.py`, `uploads.py` (same parser), `threads.py`, `assistants.py` (no duplicate chat router).
- `app/services/chat_service.py` — Open WebUI payload normalization, file context injection, Qwen proxy, **message history** keyed by `chat_id`.
- `app/api/websocket.py` — native WebSocket at `/ws`: send `{"action":"chat","body":{...}}` (same JSON as REST); receive `chunk` / `complete` events. **Not** Socket.IO (`/ws/socket.io`).
- `app/database/` — SQLAlchemy models + `get_db`.
- `app/services/dashscope_service.py` — **Alibaba DashScope** (HTTP compatible-mode + optional `dashscope_native`), retries, RPM/TPM limiter, tools / sampling params.
- `app/services/dashscope_messages.py`, `token_utils.py`, `qwen_service.py` — message mapping, tiktoken estimate, facade.
- `app/utils/rate_limit.py` — sliding-window limiter (per worker).
- `app/services/` — file/RAG/code stubs.
- `app/static/` — Placeholder SPA; overwrite with your built frontend.

**Note:** `models_route.py` avoids naming conflict with SQLAlchemy `models` package.

## Local run

```bash
cd fastapi-backend
python -m venv .venv
.venv\Scripts\activate   # Windows
pip install -r requirements.txt
copy .env.example .env   # edit values
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

- API docs: http://127.0.0.1:8000/docs  
- Health: http://127.0.0.1:8000/health  

If `API_BEARER_TOKEN` is set, send `Authorization: Bearer <token>` on API calls.

### Single OpenAI-compatible vendor (e.g. 国药云)

Use **`LLM_PROVIDER=openai_compatible`**, leave **`DASHSCOPE_API_KEY` empty**, set **`QWEN_BASE_URL`**, **`QWEN_API_KEY`**, **`QWEN_MODEL`**. Optional **`LLM_LOCK_MODEL=true`** forces upstream calls to always use `QWEN_MODEL` (ignores the model id sent by the UI). See `.env.example`. Local secrets live in **`.env`** (gitignored).

## Docker

```bash
docker compose up --build
```

## Open WebUI alignment

This skeleton uses **custom** paths under `/api/v1` (`/threads`, `/uploads`, …). The stock Open WebUI client expects **`/api/v1/chats`**, **`/api/v1/files`**, **`/api/config`**, Socket.IO, etc. Either extend this project to match those routes or keep this as a standalone API and point a customized frontend at it.
