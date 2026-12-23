"""FastAPI application assembly and router registration."""

import logging
from contextlib import asynccontextmanager
from typing import Any, Dict, Optional

from fastapi import FastAPI, Response, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlmodel import Session

from api.routes.analytics import router as analytics_router
from api.routes.auth import router as auth_router
from api.routes.llm_logs import router as llm_logs_router
from api.routes.metrics import router as metrics_router
from api.routes.texts import router as texts_router
from api.routes.user import router as user_router
from api.routes.vocabulary import router as vocabulary_router
from core.database import engine, init_db
from core.logging import setup_logging
from core.settings import settings as default_settings
from core.middleware import CorrelationIdMiddleware


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan event handler to bootstrap the database and resume processing."""
    # Ensure database tables exist
    init_db()

    # Informative log for offline/online state
    from app_state import llm_service
    if not llm_service.is_configured:
        logging.getLogger(__name__).info(
            "INFO: Running in offline mode: LLM service is not configured "
            "(missing OPENROUTER_API_KEY/GROQ_API_KEY/DEEPSEEK_API_KEY). "
            "Core library and typing practice functions are active."
        )

    import asyncio
    import threading
    from app_state import job_repository, text_service
    from worker import Worker

    worker = Worker(job_repository, text_service)
    thread = None
    if app.state.settings.embedded_worker_enabled:
        thread = threading.Thread(target=worker.run, daemon=True, name="typeandlearn-queue")
        thread.start()
    try:
        yield
    finally:
        worker.request_shutdown()
        if thread is not None:
            # Drain the active job while its heartbeat remains live.
            await asyncio.to_thread(thread.join)


def create_app(custom_settings: Optional[Any] = None) -> FastAPI:
    """Instantiate and configure the FastAPI application."""
    setup_logging()
    app_settings = custom_settings if custom_settings is not None else default_settings
    if hasattr(app_settings, "validate_deployment_security"):
        app_settings.validate_deployment_security()

    application = FastAPI(title="TypeAndLearn API", lifespan=lifespan)
    application.state.settings = app_settings
    if getattr(app_settings, "cors_origins", None):
        application.add_middleware(
            CORSMiddleware,
            allow_origins=app_settings.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "X-Request-ID", "X-Correlation-ID"],
        )
    application.add_middleware(CorrelationIdMiddleware)

    @application.get("/healthz", tags=["health"])
    def healthz() -> Dict[str, str]:
        """Liveness probe indicating the HTTP process is running."""
        return {"status": "ok"}

    @application.get("/readyz", tags=["health"])
    def readyz(response: Response) -> Dict[str, Any]:
        """Readiness probe checking database connectivity and provider configuration."""
        from app_state import llm_service

        try:
            with Session(engine) as session:
                session.execute(text("SELECT 1"))
        except Exception as err:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
            return {
                "status": "degraded",
                "database": f"unhealthy: {err}",
                "llm_configured": llm_service.is_configured,
            }

        return {
            "status": "ok",
            "database": "connected",
            "llm_configured": llm_service.is_configured,
        }

    application.include_router(texts_router)
    application.include_router(vocabulary_router)
    application.include_router(auth_router)
    application.include_router(analytics_router)
    application.include_router(user_router)
    application.include_router(metrics_router)
    application.include_router(llm_logs_router)
    return application


app = create_app()
