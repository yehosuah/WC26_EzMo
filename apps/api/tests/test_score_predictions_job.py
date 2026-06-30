from datetime import datetime, timezone
from math import log

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.jobs.score_predictions import score_completed_predictions
from app.models import (
    CalibrationRun,
    Match,
    MatchPrediction,
    ModelArtifact,
    ModelMetric,
    SourceSyncRun,
)
from app.predictions.service import run_prediction_snapshots


PREDICTED_AT = datetime(2026, 6, 10, 12, tzinfo=timezone.utc)


def test_score_completed_predictions_updates_only_result_and_metric_fields(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    prediction = db_session.scalars(
        select(MatchPrediction).order_by(MatchPrediction.predicted_at.asc(), MatchPrediction.id.asc())
    ).first()
    assert prediction is not None
    match = db_session.get(Match, prediction.match_id)
    assert match is not None
    match.status = "final"
    match.home_score_ft = 2
    match.away_score_ft = 0
    match.target_wdl = "H"
    db_session.commit()
    db_session.refresh(prediction)
    original_snapshot = (
        prediction.p_home,
        prediction.p_draw,
        prediction.p_away,
        prediction.predicted_at,
        prediction.prediction_run_id,
        prediction.model_version,
        prediction.feature_version,
        prediction.calibration_version,
    )

    summary = score_completed_predictions(
        db_session,
        computed_at=datetime(2026, 6, 23, 12, tzinfo=timezone.utc),
    )

    db_session.refresh(prediction)
    assert summary.scored_predictions == 1
    assert (
        prediction.p_home,
        prediction.p_draw,
        prediction.p_away,
        prediction.predicted_at,
        prediction.prediction_run_id,
        prediction.model_version,
        prediction.feature_version,
        prediction.calibration_version,
    ) == original_snapshot
    assert prediction.result_wdl == "H"
    assert prediction.status == "scored"
    assert prediction.log_loss == pytest.approx(-log(prediction.p_home))


def test_score_completed_predictions_persists_active_and_baseline_metrics(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    predictions = db_session.scalars(select(MatchPrediction)).all()
    for index, prediction in enumerate(predictions):
        match = db_session.get(Match, prediction.match_id)
        assert match is not None
        match.status = "final"
        match.home_score_ft = 1 if index != 1 else 0
        match.away_score_ft = 0 if index != 1 else 1
        match.target_wdl = "H" if index != 1 else "A"
    db_session.commit()

    summary = score_completed_predictions(
        db_session,
        computed_at=datetime(2026, 6, 23, 12, tzinfo=timezone.utc),
    )

    metrics = db_session.scalars(select(ModelMetric)).all()
    model_keys = {metric.model_key for metric in metrics}
    metric_names = {metric.metric_name for metric in metrics}

    assert summary.scored_predictions == len(predictions)
    assert model_keys == {"active_model", "elo_only", "poisson_only"}
    assert {"log_loss", "brier_score", "ranked_probability_score"}.issubset(metric_names)
    for metric in metrics:
        assert metric.sample_count == len(predictions)
        assert metric.metric_value >= 0


def test_score_completed_predictions_normalizes_mixed_prediction_window_times(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    predictions = db_session.scalars(
        select(MatchPrediction).order_by(MatchPrediction.predicted_at.asc(), MatchPrediction.id.asc())
    ).all()
    assert len(predictions) == 3
    predictions[0].predicted_at = datetime(2026, 6, 10, 12)
    predictions[1].predicted_at = datetime(2026, 6, 10, 13, tzinfo=timezone.utc)
    predictions[2].predicted_at = datetime(2026, 6, 10, 14, tzinfo=timezone.utc)
    for prediction in predictions:
        match = db_session.get(Match, prediction.match_id)
        assert match is not None
        match.status = "final"
        match.home_score_ft = 2
        match.away_score_ft = 0
        match.target_wdl = "H"
    db_session.commit()

    summary = score_completed_predictions(
        db_session,
        computed_at=datetime(2026, 6, 23, 12, tzinfo=timezone.utc),
    )

    active_log_loss = db_session.scalars(
        select(ModelMetric).where(
            ModelMetric.model_key == "active_model",
            ModelMetric.metric_name == "log_loss",
        )
    ).one()
    assert summary.metric_rows == 9
    assert _ensure_test_utc(active_log_loss.window_start) == datetime(
        2026,
        6,
        10,
        12,
        tzinfo=timezone.utc,
    )
    assert _ensure_test_utc(active_log_loss.window_end) == datetime(
        2026,
        6,
        10,
        14,
        tzinfo=timezone.utc,
    )


def test_live_prediction_job_auto_generates_publication_evidence(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    _seed_required_source_success(db_session)
    _add_publication_calibration(db_session)
    _add_promoted_artifact(db_session)
    db_session.commit()

    from app.jobs import score_predictions as score_predictions_job

    assert hasattr(score_predictions_job, "run_live_prediction_snapshots")

    run = score_predictions_job.run_live_prediction_snapshots(
        db_session,
        predicted_at=PREDICTED_AT,
    )

    assert {"publication_memo", "audit_pack", "risk_register", "tournament_catalysts"} <= set(
        run.metadata_json
    )
    assert run.metadata_json["publication_memo"]["memo_id"] == f"memo_{run.id}"
    assert run.metadata_json["audit_pack"]["audit_pack_id"] == f"audit_{run.id}"
    assert run.metadata_json["publication_memo"]["recommendation"] == "publish_with_caveats"
    assert run.metadata_json["audit_pack"]["readiness_label"] == "publish_with_caveats"
    assert not any(
        item["code"] == "publication_memo_missing"
        for item in run.metadata_json["publication_memo"]["open_items"]
    )
    assert not any(
        issue["code"] == "audit_pack_missing"
        for issue in run.metadata_json["audit_pack"]["issues"]
    )
    assert all(
        item.get("owner") and item.get("deadline") and item.get("readiness_impact")
        for item in run.metadata_json["publication_memo"]["open_items"]
    )
    assert all(
        issue.get("owner") and issue.get("due_date") and issue.get("decision_impact")
        for issue in run.metadata_json["audit_pack"]["issues"]
    )
    assert all(item["owner"] for item in run.metadata_json["risk_register"]["items"])
    assert all(item["owner"] for item in run.metadata_json["tournament_catalysts"]["items"])

    first_memo_id = run.metadata_json["publication_memo"]["memo_id"]
    first_audit_id = run.metadata_json["audit_pack"]["audit_pack_id"]
    artifact = db_session.scalar(select(ModelArtifact).where(ModelArtifact.status == "promoted"))
    assert artifact is not None
    assert {"source_lineage", "training_data", "thesis_tracker"} <= set(
        artifact.metadata_json
    )
    assert artifact.metadata_json["source_lineage"]["prediction_run_id"] == run.id

    second = score_predictions_job.ensure_publication_evidence_for_run(db_session, run=run)
    db_session.refresh(run)

    assert second is not None
    assert second.memo_id == first_memo_id
    assert second.audit_pack_id == first_audit_id
    assert second.updated_artifact_ids == [artifact.id]
    assert run.metadata_json["publication_memo"]["memo_id"] == first_memo_id
    assert run.metadata_json["audit_pack"]["audit_pack_id"] == first_audit_id


def _ensure_test_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _add_publication_calibration(db_session: Session) -> None:
    db_session.add(
        CalibrationRun(
            id="score-job-current-calibration",
            calibration_version="cal_20260610_110000",
            started_at=datetime(2026, 6, 10, 11, tzinfo=timezone.utc),
            completed_at=datetime(2026, 6, 10, 11, 5, tzinfo=timezone.utc),
            status="completed",
            window_size=500,
            min_samples=100,
            sample_count=500,
            warning=None,
            parameters_json={"biases": [0.0, 0.0, 0.0]},
        )
    )


def _seed_required_source_success(db_session: Session) -> None:
    completed_at = datetime.now(timezone.utc)
    for source_key, source_type in (
        ("fixture_sync", "fixtures"),
        ("result_sync", "results"),
        ("lineup_sync", "lineups"),
        ("player_value_sync", "player_values"),
        ("elo_sync", "ratings"),
    ):
        db_session.add(
            SourceSyncRun(
                id=f"score-job-{source_key}",
                source_key=source_key,
                source_type=source_type,
                status="success",
                started_at=completed_at,
                completed_at=completed_at,
                records_seen=12,
                records_created=0,
                records_updated=12,
                error_message=None,
                metadata_json={"basis": "test readiness source success"},
            )
        )


def _add_promoted_artifact(db_session: Session) -> None:
    db_session.add(
        ModelArtifact(
            id="artifact_score_job_publication_evidence",
            model_key="blender_v2",
            model_version="wdl_snapshot_v0",
            artifact_type="blender_v2_model",
            path="/tmp/score-job-blender-v2-publication-evidence.json",
            created_at=PREDICTED_AT,
            status="promoted",
            checksum="sha256:score-job-publication-evidence",
            feature_version="stage5_chemistry_matchup_v0",
            package_version="wc26-api-0.1.0",
            class_order_json=["H", "D", "A"],
            required_columns_json=["elo_diff"],
            promoted_at=PREDICTED_AT,
            metadata_json={},
        )
    )
