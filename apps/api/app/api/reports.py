from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.model import metric_comparison, model_warnings, prediction_calls, scored_predictions
from app.db import get_db
from app.schemas import ReportKpi, ReportsResponse

router = APIRouter(tags=["reports"])


@router.get("/reports", response_model=ReportsResponse)
def get_reports(db: Session = Depends(get_db)) -> ReportsResponse:
    predictions = scored_predictions(db)
    comparison = metric_comparison(db)
    active = next((row for row in comparison if row.model_key == "active_model"), None)
    return ReportsResponse(
        generated_at=datetime.now(timezone.utc),
        headline="Stage 3 model quality report",
        kpis=[
            ReportKpi(
                label="Scored predictions",
                value=str(len(predictions)),
                status="watch" if len(predictions) < 20 else "ok",
            ),
            ReportKpi(
                label="Active log loss",
                value=_format_metric(active.metrics.get("log_loss") if active else None),
                status="ok" if active else "watch",
            ),
            ReportKpi(
                label="Active Brier score",
                value=_format_metric(active.metrics.get("brier_score") if active else None),
                status="ok" if active else "watch",
            ),
        ],
        model_comparison=comparison,
        best_calls=prediction_calls(db, best=True),
        worst_calls=prediction_calls(db, best=False),
        warnings=model_warnings(db),
    )


def _format_metric(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.3f}"
