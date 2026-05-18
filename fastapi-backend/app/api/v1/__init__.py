from fastapi import APIRouter

from app.api.v1 import assistants, code_api, file_pipeline, models_route, threads, uploads

api_v1_router = APIRouter()
api_v1_router.include_router(models_route.router, prefix="/models", tags=["models"])
# Chat is served at /api/chat/completions and /api/v1/chat/completions via openwebui_routes
api_v1_router.include_router(uploads.router, prefix="/uploads", tags=["uploads"])
api_v1_router.include_router(file_pipeline.router)
api_v1_router.include_router(code_api.router)
api_v1_router.include_router(threads.router, prefix="/threads", tags=["threads"])
api_v1_router.include_router(assistants.router, prefix="/assistants", tags=["assistants"])
