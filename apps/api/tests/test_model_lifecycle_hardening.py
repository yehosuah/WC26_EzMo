from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.features.training_dataset import (
    TRAINING_FEATURE_NAMES,
    TRAINING_FEATURE_VERSION,
    build_training_feature_rows,
)
from app.ingestion.seed_demo import seed_demo_data
from app.models import Match, MatchPrediction, ModelAlert, ModelArtifact, ModelMetric, PredictionRun
from app.predictions.service import run_prediction_snapshots
from app.predictions.run_snapshots import run_historical_backtest_snapshots
from app.training.contracts import (
    CLASS_ORDER,
    TRAINING_DATASET_CONTRACT_VERSION,
    training_feature_schema,
    validate_training_rows,
)
from app.training.artifacts import PACKAGE_VERSION, register_artifact, write_json_artifact
from app.training.promote_candidate import promote_candidate_model, rollback_model_artifact
from app.training.train_candidate import train_candidate_model


def test_training_dataset_contract_validates_schema_missingness_and_leakage(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)

    rows = build_training_feature_rows(
        db_session,
        as_of=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    report = validate_training_rows(rows)
    schema = training_feature_schema()

    assert CLASS_ORDER == ("H", "D", "A")
    assert schema.contract_version == TRAINING_DATASET_CONTRACT_VERSION
    assert schema.feature_names == tuple(rows[0].features.keys())
    assert report.row_count == len(rows)
    assert report.valid is True
    assert report.target_counts == {"H": 1, "D": 1, "A": 1}
    assert report.missing_value_policy == "numeric_missing_values_are_preserved_as_null_with_flags"
    assert report.leakage_rule == "feature inputs must have as_of_date strictly before prediction_time_utc"
    assert "source_coverage" in report.required_source_flags
    assert all(row.prediction_time_utc <= row.kickoff_at for row in rows)

    leaky = rows[0].__class__(
        **{
            **rows[0].__dict__,
            "prediction_time_utc": rows[0].kickoff_at.replace(year=2027),
        }
    )
    leaky_report = validate_training_rows([leaky])
    assert leaky_report.valid is False
    assert any("leakage" in issue for issue in leaky_report.issues)


def test_train_promote_live_prediction_and_backtest_snapshot_isolation(
    client: TestClient,
    db_session: Session,
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("WC26_MODEL_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    seed_demo_data(db_session)

    train_result = train_candidate_model(
        db_session,
        as_of=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
        min_train_samples=1,
        min_eval_samples=1,
        limit=3,
    )
    assert train_result.status == "completed"
    assert train_result.model_key == "blender_v2"
    assert train_result.lightgbm_model_version
    assert train_result.calibration_artifact_version
    assert train_result.artifact_count == 5
    artifact_keys = {
        artifact.model_key
        for artifact in db_session.scalars(
            select(ModelArtifact).where(ModelArtifact.model_version == train_result.candidate_version)
        ).all()
    }
    assert "poisson_dixon_coles" in artifact_keys
    walk_forward_metrics = db_session.scalars(
        select(ModelMetric).where(
            ModelMetric.model_key == "blender_v2",
            ModelMetric.model_version == train_result.candidate_version,
        )
    ).all()
    assert walk_forward_metrics
    assert {
        metric.dimensions_json.get("source") for metric in walk_forward_metrics
    } == {"walk_forward_candidate_evaluation"}
    assert all(metric.sample_count < train_result.sample_count for metric in walk_forward_metrics)

    promotion = promote_candidate_model(db_session, candidate_version=train_result.candidate_version)
    assert promotion.status == "completed"
    assert promotion.candidate_version == train_result.candidate_version

    live_run = run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    assert live_run.run_kind == "live"
    assert live_run.model_version == train_result.candidate_version
    assert live_run.metadata_json["artifact"]["status"] == "loaded"
    assert live_run.metadata_json["artifact"]["model_key"] == "blender_v2"
    assert live_run.metadata_json["artifact"]["model_version"] == train_result.candidate_version
    assert live_run.metadata_json["calibration"]["artifact_status"] == "loaded"

    backtest_run = run_historical_backtest_snapshots(
        db_session,
        as_of_dates=[datetime(2026, 6, 5, 12, tzinfo=timezone.utc)],
    )[0]
    assert backtest_run.run_kind == "backtest"

    live_prediction = db_session.scalars(
        select(MatchPrediction)
        .where(MatchPrediction.prediction_run_id == live_run.id)
        .order_by(MatchPrediction.predicted_at.desc())
    ).first()
    assert live_prediction is not None
    assert live_prediction.model_version == train_result.candidate_version

    response = client.get(f"/api/matches/{live_prediction.match_id}/prediction")
    assert response.status_code == 200
    payload = response.json()
    assert payload["prediction_run_id"] == live_run.id
    assert payload["scorelines"]["model_key"] == "poisson_dixon_coles_only"
    assert payload["scorelines"]["top_scorelines"]
    assert payload["scorelines"]["score_matrix"]

    all_runs = db_session.scalars(select(PredictionRun)).all()
    assert {run.run_kind for run in all_runs} == {"live", "backtest"}


def test_incompatible_promoted_artifact_falls_back_and_persists_model_alert(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    db_session.add(
        ModelArtifact(
            id="artifact_bad_class_order",
            model_key="blender_v2",
            model_version="bad_class_order",
            artifact_type="model",
            path="/tmp/missing-artifact.json",
            created_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
            status="promoted",
            checksum="sha256:bad",
            feature_version="training_dataset_v0",
            package_version="wc26-api-test",
            class_order_json=["A", "D", "H"],
            required_columns_json=["elo_rating_diff"],
            metadata_json={"promotion_status": "promoted"},
        )
    )
    db_session.commit()

    run = run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )

    assert run.model_version == "wdl_snapshot_v0"
    assert run.metadata_json["artifact"]["fallback_reason"] == "incompatible_class_order"
    alert = db_session.scalars(
        select(ModelAlert).where(ModelAlert.alert_type == "artifact_compatibility")
    ).first()
    assert alert is not None
    assert alert.severity == "critical"
    assert alert.details_json["fallback_model"] == "fixed_elo_poisson"


def test_invalid_active_artifact_uses_previous_promoted_before_fixed_fallback(
    db_session: Session,
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("WC26_MODEL_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    seed_demo_data(db_session)
    first = train_candidate_model(
        db_session,
        as_of=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
        min_train_samples=1,
        min_eval_samples=1,
        limit=3,
    )
    second = train_candidate_model(
        db_session,
        as_of=datetime(2026, 6, 10, 13, tzinfo=timezone.utc),
        min_train_samples=1,
        min_eval_samples=1,
        limit=3,
    )
    promote_candidate_model(db_session, candidate_version=first.candidate_version)
    promote_candidate_model(db_session, candidate_version=second.candidate_version)
    active = db_session.scalars(
        select(ModelArtifact).where(
            ModelArtifact.model_key == "blender_v2",
            ModelArtifact.status == "promoted",
        )
    ).one()
    active.package_version = "wc26-api-old"
    db_session.commit()

    run = run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 14, tzinfo=timezone.utc),
    )

    assert run.model_version == first.candidate_version
    assert run.metadata_json["artifact"]["status"] == "loaded_previous"
    assert run.metadata_json["artifact"]["fallback_reason"] == "incompatible_package_version"
    loaded_artifact = db_session.scalars(
        select(ModelArtifact).where(
            ModelArtifact.model_key == "blender_v2",
            ModelArtifact.status == "superseded",
            ModelArtifact.model_version == first.candidate_version,
        )
    ).one()
    assert loaded_artifact is not None


def test_stale_promoted_artifact_falls_back_to_fixed_model_and_alerts(
    db_session: Session,
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("WC26_MODEL_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    seed_demo_data(db_session)
    artifact_payload = {
        "artifact_type": "blender_v2_model",
        "package_version": PACKAGE_VERSION,
        "feature_version": TRAINING_FEATURE_VERSION,
        "class_order": list(CLASS_ORDER),
        "required_columns": list(TRAINING_FEATURE_NAMES),
        "lightgbm_weight": 0.5,
        "feature_blender_weight": 0.5,
        "feature_blender": {},
        "lightgbm": {},
    }
    path, checksum = write_json_artifact(
        model_key="blender_v2",
        model_version="stale_candidate",
        artifact_type="blender_v2_model",
        payload=artifact_payload,
    )
    artifact = register_artifact(
        db_session,
        model_key="blender_v2",
        model_version="stale_candidate",
        artifact_type="blender_v2_model",
        path=path,
        checksum=checksum,
        status="promoted",
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    artifact.promoted_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    db_session.commit()

    run = run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )

    assert run.model_version == "wdl_snapshot_v0"
    assert run.metadata_json["artifact"]["fallback_reason"] == "stale_artifact"
    alert = db_session.scalars(
        select(ModelAlert).where(ModelAlert.alert_type == "artifact_compatibility")
    ).first()
    assert alert is not None
    assert alert.details_json["reason"] == "stale_artifact"


def test_model_artifact_admin_feature_importance_and_rollback_api(
    client: TestClient,
    db_session: Session,
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("WC26_MODEL_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    seed_demo_data(db_session)
    first = train_candidate_model(
        db_session,
        as_of=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
        min_train_samples=1,
        min_eval_samples=1,
        limit=3,
    )
    second = train_candidate_model(
        db_session,
        as_of=datetime(2026, 6, 10, 13, tzinfo=timezone.utc),
        min_train_samples=1,
        min_eval_samples=1,
        limit=3,
    )
    promote_candidate_model(db_session, candidate_version=first.candidate_version)
    promote_candidate_model(db_session, candidate_version=second.candidate_version)

    artifact_response = client.get("/api/model/artifacts")
    assert artifact_response.status_code == 200
    artifact_payload = artifact_response.json()
    assert {row["model_key"] for row in artifact_payload["artifacts"]} >= {
        "blender_v2",
        "lightgbm_multiclass",
        "feature_blender_v1",
        "temperature_calibration",
    }

    feature_response = client.get("/api/model/feature-importance")
    assert feature_response.status_code == 200
    feature_payload = feature_response.json()
    first_row = feature_payload["features"][0]
    assert {
        "artifact_version",
        "model_key",
        "feature_version",
        "source",
        "importance_type",
        "rank",
        "raw_value",
        "normalized_importance",
    } <= set(first_row)
    assert any(row["source"] == "lightgbm_gain" for row in feature_payload["features"])

    rollback = rollback_model_artifact(db_session, model_key="blender_v2")
    assert rollback.status == "completed"
    active = db_session.scalars(
        select(ModelArtifact).where(
            ModelArtifact.model_key == "blender_v2",
            ModelArtifact.status == "promoted",
        )
    ).one()
    assert active.model_version == first.candidate_version
