"""API route for Prometheus-compatible telemetry and operational metrics."""

import hmac
from typing import Annotated, Dict

from fastapi import APIRouter, Header, HTTPException, Request, Response, status
from sqlmodel import Session, col, func, select

from core.database import engine
from core.settings import settings as default_settings
from core.telemetry import format_prometheus_metrics
from models.cache import TokenUsageRecord
from models.jobs import BackgroundJobRecord

router = APIRouter(tags=["telemetry"])


def _authorize_metrics(request: Request, authorization: str | None) -> None:
    app_settings = getattr(request.app.state, "settings", None) or default_settings
    expected = app_settings.metrics_auth_token.get_secret_value().strip()
    if expected:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing metrics bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        provided = authorization.removeprefix("Bearer ").strip()
        if not hmac.compare_digest(provided, expected):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid metrics bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return

    if app_settings.environment == "production":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Metrics endpoint requires METRICS_AUTH_TOKEN in production",
        )


@router.get("/metrics")
def get_metrics(
    request: Request,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> Response:
    """Return Prometheus-formatted operational telemetry and background queue metrics."""
    _authorize_metrics(request, authorization)
    extra_metrics: Dict[str, object] = {
        "typeandlearn_app_info{version=\"1.0.0\"}": 1,
    }

    try:
        with Session(engine) as session:
            # 1. Database connection probe
            extra_metrics["typeandlearn_database_connected"] = 1

            # 2. Queue job counts by status
            job_counts = session.exec(
                select(BackgroundJobRecord.status, func.count(col(BackgroundJobRecord.id)))
                .group_by(BackgroundJobRecord.status)
            ).all()

            for status_name, count in job_counts:
                extra_metrics[f'typeandlearn_background_jobs{{status="{status_name}"}}'] = count

            # 3. Aggregate token usage
            total_tokens = session.exec(select(func.sum(col(TokenUsageRecord.total_tokens)))).one() or 0
            extra_metrics["typeandlearn_tokens_consumed_total"] = total_tokens
    except Exception:
        extra_metrics["typeandlearn_database_connected"] = 0

    content = format_prometheus_metrics(extra_metrics)
    return Response(
        content=content,
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )
