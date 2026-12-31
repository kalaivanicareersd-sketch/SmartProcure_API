import logging
from contextlib import asynccontextmanager

import psycopg
from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout

from app.core.config import get_settings
from app.core.database import DbConnection, create_pool
from app.core.security import get_current_user
from app.routers import account, assistant, auth, catalog, events, products

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = create_pool(get_settings())
    app.state.pool.open()
    try:
        yield
    finally:
        app.state.pool.close()


def create_app() -> FastAPI:
    app = FastAPI(title="SmartProcure API", version="1.0.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_settings().cors_origin_list,
        allow_methods=["GET", "POST", "PUT", "PATCH"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.exception_handler(PoolTimeout)
    @app.exception_handler(psycopg.OperationalError)
    def database_unavailable(_: Request, exc: Exception) -> JSONResponse:
        logger.error("Database unavailable: %s", exc)
        return JSONResponse({"detail": "The database is unavailable."}, status_code=503)

    @app.get("/health", tags=["health"])
    def health(conn: DbConnection):
        conn.execute("SELECT 1")
        return {"status": "ok"}

    api = APIRouter(prefix="/api/v1")
    api.include_router(auth.router)
    api.include_router(catalog.router, dependencies=[Depends(get_current_user)])
    api.include_router(products.router, dependencies=[Depends(get_current_user)])
    api.include_router(account.router)
    api.include_router(assistant.router, dependencies=[Depends(get_current_user)])
    api.include_router(events.router, dependencies=[Depends(get_current_user)])
    app.include_router(api)
    return app


app = create_app()
