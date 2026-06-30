from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.availability import availability_readiness_for_match
from app.api.data_health import source_health_payload
from app.api.matches import (
    published_probability_metadata,
    prediction_publication_metadata,
    promotion_publication_caveats,
    publication_model_view,
    publication_model_warnings,
)
from app.api.model import calibration_mismatch, latest_prediction_run, metric_comparison
from app.db import get_db
from app.models import MatchPrediction
from app.schemas import (
    CurrentPredictionRow,
    CurrentPredictionSummary,
    CurrentPredictionsResponse,
    DataQualityWarning,
    MetricComparisonRow,
)

router = APIRouter(tags=["predictions"])

READINESS_ORDER = {
    "ready_to_publish": 0,
    "publish_with_caveats": 1,
    "screen_grade": 2,
    "blocked": 3,
}

DEFAULT_PUBLICATION_SCOPE = "default"
PUBLICATION_SCOPE_MODE = "default_scope_until_publication_scope_exists"


@router.get("/predictions/current", response_model=CurrentPredictionsResponse)
def get_current_predictions(db: Session = Depends(get_db)) -> CurrentPredictionsResponse:
    current_predictions = db.scalars(
        select(MatchPrediction)
        .where(
            MatchPrediction.status == "current",
            MatchPrediction.prediction_type != "historical_backtest",
        )
        .order_by(
            MatchPrediction.match_id.asc(),
            MatchPrediction.prediction_type.asc(),
            MatchPrediction.predicted_at.desc(),
            MatchPrediction.id.desc(),
        )
    ).all()
    selected: dict[tuple[str, str, str], MatchPrediction] = {}
    counts: dict[tuple[str, str, str], int] = {}
    for prediction in current_predictions:
        key = (prediction.match_id, prediction.prediction_type, DEFAULT_PUBLICATION_SCOPE)
        counts[key] = counts.get(key, 0) + 1
        selected.setdefault(key, prediction)

    global_readiness, global_warnings, global_why, global_what = global_publication_caveats(db)
    comparison = metric_comparison(db)
    items = [
        current_prediction_row(
            prediction,
            publication_scope=publication_scope,
            current_count=counts[key],
            global_readiness=global_readiness,
            global_warnings=global_warnings,
            global_why=global_why,
            global_what=global_what,
            availability_state=availability_readiness_for_match(
                db,
                match=prediction.match,
                reference_at=prediction.predicted_at,
            ),
            comparison=comparison,
        )
        for key, prediction in sorted(
            selected.items(),
            key=lambda item: (item[1].match.kickoff_at, item[1].match_id, item[1].prediction_type),
        )
        for publication_scope in [key[2]]
    ]
    duplicate_count = sum(max(0, count - 1) for count in counts.values())
    return CurrentPredictionsResponse(
        generated_at=datetime.now(timezone.utc),
        summary=CurrentPredictionSummary(
            returned_predictions=len(items),
            duplicate_current_prediction_count=duplicate_count,
            publication_scope_mode=PUBLICATION_SCOPE_MODE,
        ),
        items=items,
    )


def current_prediction_row(
    prediction: MatchPrediction,
    *,
    publication_scope: str,
    current_count: int,
    global_readiness: str,
    global_warnings: list[DataQualityWarning],
    global_why: list[str],
    global_what: list[str],
    availability_state: object | None,
    comparison: list[MetricComparisonRow],
) -> CurrentPredictionRow:
    readiness, warnings, why_uncertain, what_would_change_this = prediction_publication_metadata(
        prediction,
        availability_state=availability_state,
    )
    warnings = merge_warnings(warnings, global_warnings)
    why_uncertain = merge_text(why_uncertain, global_why)
    what_would_change_this = merge_text(what_would_change_this, global_what)
    readiness = worse_readiness(readiness, global_readiness)
    if current_count > 1:
        readiness = worse_readiness(readiness, "blocked")
        warnings = merge_warnings(
            warnings,
            [
                DataQualityWarning(
                    severity="critical",
                    code="duplicate_current_predictions",
                    message=(
                        f"{current_count} current snapshots exist for this match/type; "
                        "the endpoint returned only the newest row."
                    ),
                )
            ],
        )
        why_uncertain = merge_text(
            why_uncertain,
            ["Duplicate current snapshots break the PRD v2 single-current-state invariant."],
        )
        what_would_change_this = merge_text(
            what_would_change_this,
            ["Supersede duplicate current snapshots and enforce uniqueness by publication scope."],
        )

    publication_model = publication_model_view(
        prediction,
        publication_readiness=readiness,
        warnings=warnings,
        comparison=comparison,
    )
    warnings = merge_warnings(warnings, publication_model_warnings(publication_model))
    published_probabilities, published_class, published_confidence, _ = (
        published_probability_metadata(prediction, publication_model)
    )

    match = prediction.match
    return CurrentPredictionRow(
        prediction_id=prediction.id,
        match_id=prediction.match_id,
        prediction_type=prediction.prediction_type,
        publication_scope=publication_scope,
        duplicate_current_count=current_count,
        home_team=match.home_team.canonical_name,
        away_team=match.away_team.canonical_name,
        kickoff_at=match.kickoff_at,
        predicted_at=prediction.predicted_at,
        model_version=prediction.model_version,
        feature_version=prediction.feature_version,
        calibration_version=prediction.calibration_version,
        probabilities=published_probabilities,
        predicted_class=published_class,  # type: ignore[arg-type]
        confidence=published_confidence,  # type: ignore[arg-type]
        status=prediction.status,
        publication_model=publication_model,
        publication_readiness=readiness,  # type: ignore[arg-type]
        warnings=warnings,
        why_uncertain=why_uncertain,
        what_would_change_this=what_would_change_this,
    )


def global_publication_caveats(
    db: Session,
) -> tuple[str, list[DataQualityWarning], list[str], list[str]]:
    readiness = "ready_to_publish"
    warnings: list[DataQualityWarning] = []
    why_uncertain: list[str] = []
    what_would_change_this: list[str] = []

    mismatch = calibration_mismatch(latest_prediction_run(db), db)
    if mismatch.is_mismatch:
        readiness = worse_readiness(readiness, "blocked")
        warnings.append(
            DataQualityWarning(
                severity="critical",
                code="calibration_mismatch",
                message=mismatch.message,
            )
        )
        why_uncertain.append(
            "A newer trained calibration exists than the calibration used by the live prediction run."
        )
        what_would_change_this.append(
            "Apply the latest eligible calibration to publication and rerun current predictions."
        )

    source_health = source_health_payload(db)
    source_problem_count = source_health_problem_count(source_health)
    if source_problem_count > 0:
        readiness = worse_readiness(readiness, "blocked")
        warnings.append(
            DataQualityWarning(
                severity="critical",
                code="source_health_problem",
                message=(
                    f"{source_problem_count} source health row(s) are not healthy; "
                    "publication readiness is blocked."
                ),
            )
        )
        why_uncertain.append(
            "At least one source health check is warning, stale, or broken."
        )
        what_would_change_this.append(
            "Restore source sync health, confirm provider freshness, and rerun publication checks."
        )

    gate_readiness, gate_warnings, gate_why, gate_what = promotion_publication_caveats(db)
    readiness = worse_readiness(readiness, gate_readiness)
    warnings = merge_warnings(warnings, gate_warnings)
    why_uncertain = merge_text(why_uncertain, gate_why)
    what_would_change_this = merge_text(what_would_change_this, gate_what)

    return readiness, warnings, why_uncertain, what_would_change_this


def source_health_problem_count(source_health: dict[str, object]) -> int:
    summary = source_health.get("summary")
    if isinstance(summary, dict):
        count = summary.get("blocking_problem_count")
        if isinstance(count, int):
            return count
    sources = source_health.get("sources")
    if not isinstance(sources, list):
        return 0
    if any(
        isinstance(source, dict) and "readiness_blocking" in source
        for source in sources
    ):
        return sum(
            1
            for source in sources
            if isinstance(source, dict) and source.get("readiness_blocking") is True
        )
    return sum(
        1
        for source in sources
        if isinstance(source, dict) and source.get("status") != "healthy"
    )


def worse_readiness(current: str, candidate: str) -> str:
    return candidate if READINESS_ORDER[candidate] > READINESS_ORDER[current] else current


def merge_warnings(
    *warning_groups: Iterable[DataQualityWarning],
) -> list[DataQualityWarning]:
    merged: list[DataQualityWarning] = []
    keys: set[tuple[str, str | None, str | None]] = set()
    for warnings in warning_groups:
        for warning in warnings:
            key = (warning.code, warning.team_id, warning.player_id)
            if key in keys:
                continue
            merged.append(warning)
            keys.add(key)
    return merged


def merge_text(*groups: Iterable[str]) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for group in groups:
        for item in group:
            if item in seen:
                continue
            merged.append(item)
            seen.add(item)
    return merged
