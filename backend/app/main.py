from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import admin, chat, chats, request_access
from app.config import get_settings


def create_app() -> FastAPI:
    """Build the API from the current settings.

    Two settings change what exists, not just what is allowed: the admin router is only
    mounted when ADMIN_API_TOKEN is set, and the interactive docs and OpenAPI schema are
    only served when ENABLE_API_DOCS is true. Both are off by default.
    """
    settings = get_settings()

    app = FastAPI(
        title="Civic Meetings Intelligence Platform",
        version="0.1.0",
        docs_url="/docs" if settings.enable_api_docs else None,
        redoc_url="/redoc" if settings.enable_api_docs else None,
        openapi_url="/openapi.json" if settings.enable_api_docs else None,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            settings.app_base_url,
            "http://localhost:3001",
            "http://127.0.0.1:3001",
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(chat.router, prefix="/api", tags=["chat"])
    app.include_router(chats.router, prefix="/api", tags=["chats"])
    app.include_router(request_access.router, prefix="/api", tags=["access"])
    if settings.admin_api_token:
        app.include_router(admin.router, prefix="/api", tags=["admin"])

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    return app


app = create_app()
