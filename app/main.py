from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from sqlalchemy import Engine

from app.database import Base, engine
from app.error_handlers import register_error_handlers
from app.routers import books, borrowers, health
from app.schemas.problem import VALIDATION_PROBLEM_RESPONSE
from app.telemetry import configure_otel


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Create all database tables on startup."""
    Base.metadata.create_all(bind=app.state.engine)
    yield


def create_app(configure_telemetry: bool = True, db_engine: Engine | None = None) -> FastAPI:
    if configure_telemetry:
        configure_otel()

    app = FastAPI(
        title="Library Management System",
        description="A RESTful API for managing a library's books and borrowers.",
        version="0.1.0",  # pragma: no mutate, also FastAPI's default; pinned by test_openapi
        lifespan=lifespan,
        responses={422: VALIDATION_PROBLEM_RESPONSE},
    )
    app.state.engine = db_engine or engine

    app.include_router(books.router)
    app.include_router(borrowers.router)
    app.include_router(health.router)
    register_error_handlers(app)

    FastAPIInstrumentor.instrument_app(app)

    return app
