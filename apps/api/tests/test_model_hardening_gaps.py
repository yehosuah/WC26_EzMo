from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.features.training_dataset import TRAINING_FEATURE_NAMES, TRAINING_FEATURE_VERSION, TrainingFeatureRow
from app.ingestion.seed_demo import seed_demo_data
from app.models import CalibrationRun, Match, MatchFeatureSnapshot, MatchPrediction, ModelAlert, ModelArtifact, ModelMetric, SourceSyncRun
from app.predictions.poisson import PoissonScoreModel
from app.predictions.service import run_prediction_snapshots
from app.training.contracts import CLASS_ORDER, REQUIRED_SOURCE_FLAGS
from app.training.evaluate_candidate import evaluate_candidate_model
from app.training.promote_candidate import promote_candidate_model
from app.training.train_candidate import (
    MAX_PUBLISHED_MODEL_PROBABILITY,
    SimpleMulticlassPayload,
    build_lightgbm_payload,
    predict_lightgbm_payload,
    select_blender_v2_lightgbm_weight,
    train_candidate_model,
)


def test_dixon_coles_fit_learns_low_score_rho_and_uses_time_decay() -> None:
    as_of = datetime(2026, 6, 1, tzinfo=timezone.utc)
    matches = [
        _match("old_high_home", "alpha", "beta", as_of - timedelta(days=420), 4, 3),
        _match("old_high_away", "beta", "alpha", as_of - timedelta(days=390), 3, 4),
        _match("recent_nil_nil", "alpha", "beta", as_of - timedelta(days=7), 0, 0),
        _match("recent_one_one", "beta", "alpha", as_of - timedelta(days=3), 1, 1),
    ]
    model = PoissonScoreModel(max_goals=5, time_decay_half_life_days=30)

    model.fit(matches, as_of=as_of)
    probabilities, metadata = model.predict(
        home_team_id="alpha",
        away_team_id="beta",
        is_neutral_site=True,
    )

    independent_00 = model.poisson_pmf(metadata["lambda_home"])[0] * model.poisson_pmf(
        metadata["lambda_away"]
    )[0]
    assert probabilities.p_home + probabilities.p_draw + probabilities.p_away == pytest.approx(1.0)
    assert abs(metadata["rho"]) > 1e-6
    assert metadata["score_matrix"][0][0] != pytest.approx(independent_00)
    assert metadata["time_decay_half_life_days"] == 30


def test_lightgbm_payload_trains_real_booster_when_dependency_is_available() -> None:
    import lightgbm  # noqa: F401
    rows = [
        _training_row(index, target="H", elo_diff=2.0 + index * 0.01)
        for index in range(12)
    ] + [
        _training_row(100 + index, target="D", elo_diff=0.05 * ((index % 3) - 1))
        for index in range(12)
    ] + [
        _training_row(200 + index, target="A", elo_diff=-2.0 - index * 0.01)
        for index in range(12)
    ]

    payload = build_lightgbm_payload(rows)
    serialized = payload.to_json()
    home_favored = dict(rows[0].features)
    away_favored = dict(rows[-1].features)

    assert serialized["backend"] == "lightgbm_classifier"
    assert serialized["model_format"] == "lightgbm_booster_string"
    assert isinstance(serialized["booster_model_string"], str)
    assert "Tree=" in serialized["booster_model_string"]
    assert serialized["feature_names"] == list(TRAINING_FEATURE_NAMES)
    assert predict_lightgbm_payload(serialized, home_favored).p_home > predict_lightgbm_payload(
        serialized, away_favored
    ).p_home


def test_lightgbm_prediction_is_softened_before_publication() -> None:
    payload = {
        "class_priors": {"H": 0.999999, "D": 0.0000005, "A": 0.0000005},
        "global_means": {feature_name: 0.0 for feature_name in TRAINING_FEATURE_NAMES},
        "class_centroids": {
            "H": {feature_name: 0.0 for feature_name in TRAINING_FEATURE_NAMES},
            "D": {feature_name: 100.0 for feature_name in TRAINING_FEATURE_NAMES},
            "A": {feature_name: -100.0 for feature_name in TRAINING_FEATURE_NAMES},
        },
    }

    probabilities = predict_lightgbm_payload(
        payload,
        {feature_name: 0.0 for feature_name in TRAINING_FEATURE_NAMES},
    )

    assert max(probabilities.as_tuple()) <= MAX_PUBLISHED_MODEL_PROBABILITY
    assert probabilities.p_home + probabilities.p_draw + probabilities.p_away == pytest.approx(1.0)


def test_blender_v2_weight_is_selected_by_validation_grid() -> None:
    rows = [
        _training_row(index, target="H", elo_diff=2.0)
        for index in range(10)
    ] + [
        _training_row(100 + index, target="A", elo_diff=-2.0)
        for index in range(10)
    ]
    feature_blender_predictions = {
        row.match_id: (
            # Intentionally bad feature-blender proxy: it favors the wrong side.
            (0.05, 0.05, 0.90) if row.target_wdl == "H" else (0.90, 0.05, 0.05)
        )
        for row in rows
    }

    base_features = {feature_name: 0.0 for feature_name in TRAINING_FEATURE_NAMES}
    good_lightgbm_payload = SimpleMulticlassPayload(
        class_priors={"H": 0.5, "D": 0.000001, "A": 0.5},
        global_means=base_features,
        class_centroids={
            "H": {**base_features, "elo_rating_diff": 2.0},
            "D": base_features,
            "A": {**base_features, "elo_rating_diff": -2.0},
        },
        feature_importances={"elo_rating_diff": 1.0},
        backend="unit_test_centroids",
    )
    bad_lightgbm_payload = SimpleMulticlassPayload(
        class_priors={"H": 0.5, "D": 0.000001, "A": 0.5},
        global_means=base_features,
        class_centroids={
            "H": {**base_features, "elo_rating_diff": -2.0},
            "D": base_features,
            "A": {**base_features, "elo_rating_diff": 2.0},
        },
        feature_importances={"elo_rating_diff": 1.0},
        backend="unit_test_centroids",
    )

    good_lightgbm_weight = select_blender_v2_lightgbm_weight(
        rows,
        good_lightgbm_payload,
        feature_blender_predictions_by_match_id=feature_blender_predictions,
    )
    bad_lightgbm_weight = select_blender_v2_lightgbm_weight(
        rows,
        bad_lightgbm_payload,
        feature_blender_predictions_by_match_id={
            row.match_id: (
                (0.90, 0.05, 0.05) if row.target_wdl == "H" else (0.05, 0.05, 0.90)
            )
            for row in rows
        },
    )

    assert good_lightgbm_weight >= 0.8
    assert bad_lightgbm_weight <= 0.2


def test_blender_v2_weight_quarantines_catastrophic_lightgbm_against_conservative_baseline() -> None:
    rows = [
        _training_row(index, target="H", elo_diff=0.0)
        for index in range(24)
    ]
    feature_blender_predictions = {
        row.match_id: (0.05, 0.05, 0.90)
        for row in rows
    }
    base_features = {feature_name: 0.0 for feature_name in TRAINING_FEATURE_NAMES}
    catastrophic_lightgbm_payload = SimpleMulticlassPayload(
        class_priors={"H": 0.10, "D": 0.10, "A": 0.80},
        global_means=base_features,
        class_centroids={
            "H": base_features,
            "D": base_features,
            "A": base_features,
        },
        feature_importances={"elo_rating_diff": 1.0},
        backend="unit_test_constant_catastrophic",
    )

    weight = select_blender_v2_lightgbm_weight(
        rows,
        catastrophic_lightgbm_payload,
        feature_blender_predictions_by_match_id=feature_blender_predictions,
    )

    assert weight == 0.0


def test_candidate_training_records_lightgbm_quarantine_metadata(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    as_of = datetime(2026, 6, 15, 12, tzinfo=timezone.utc)
    rows = [
        _valid_training_row(index, target="H", elo_diff=0.0)
        for index in range(24)
    ]
    base_features = {feature_name: 0.0 for feature_name in TRAINING_FEATURE_NAMES}
    catastrophic_lightgbm_payload = SimpleMulticlassPayload(
        class_priors={"H": 0.10, "D": 0.10, "A": 0.80},
        global_means=base_features,
        class_centroids={
            "H": base_features,
            "D": base_features,
            "A": base_features,
        },
        feature_importances={"elo_rating_diff": 1.0},
        backend="unit_test_constant_catastrophic",
    )
    db_session.add(
        CalibrationRun(
            id="lightgbm_quarantine_calibration",
            calibration_version="lightgbm_quarantine_calibration",
            started_at=as_of,
            completed_at=as_of,
            status="completed",
            window_size=24,
            min_samples=1,
            sample_count=24,
            warning=None,
            parameters_json={
                "final_model": {},
                "promoted_feature_groups": [],
                "candidate_metrics": {},
                "validation_lifts": {},
            },
        )
    )
    db_session.commit()
    captured_payloads: dict[str, dict[str, object]] = {}

    def fake_write_json_artifact(
        *,
        model_key: str,
        model_version: str,
        artifact_type: str,
        payload: dict[str, object],
    ) -> tuple[Path, str]:
        del model_key, model_version
        captured_payloads[artifact_type] = dict(payload)
        return Path(f"/tmp/{artifact_type}.json"), f"sha256:{artifact_type}"

    monkeypatch.setattr(
        "app.training.train_candidate.build_training_feature_rows",
        lambda *args, **kwargs: rows,
    )
    monkeypatch.setattr(
        "app.training.train_candidate.evaluate_and_promote_feature_blender",
        lambda *args, **kwargs: SimpleNamespace(
            calibration_run_id="lightgbm_quarantine_calibration",
            warning=None,
        ),
    )
    monkeypatch.setattr(
        "app.training.train_candidate.build_lightgbm_payload",
        lambda *args, **kwargs: catastrophic_lightgbm_payload,
    )
    monkeypatch.setattr(
        "app.training.train_candidate.feature_blender_predictions_by_match_id",
        lambda *args, **kwargs: {
            row.match_id: (0.05, 0.05, 0.90)
            for row in rows
        },
    )
    monkeypatch.setattr(
        "app.training.train_candidate.write_json_artifact",
        fake_write_json_artifact,
    )
    monkeypatch.setattr(
        "app.training.train_candidate._persist_training_metrics",
        lambda *args, **kwargs: None,
    )

    result = train_candidate_model(
        db_session,
        as_of=as_of,
        min_train_samples=2,
        min_eval_samples=2,
        fold_size=4,
    )

    artifact = db_session.scalars(
        select(ModelArtifact).where(
            ModelArtifact.model_key == "blender_v2",
            ModelArtifact.model_version == result.candidate_version,
        )
    ).one()
    quarantine = artifact.metadata_json.get("lightgbm_quarantine")
    assert captured_payloads["blender_v2_model"]["lightgbm_weight"] == 0.0
    assert isinstance(quarantine, dict)
    assert quarantine["reason"] == "lightgbm_log_loss_catastrophic"
    assert captured_payloads["blender_v2_model"]["lightgbm_quarantine"] == quarantine


def test_candidate_evaluation_and_promotion_block_worse_than_promoted_baseline(
    db_session: Session,
) -> None:
    window_start = datetime(2026, 5, 1, tzinfo=timezone.utc)
    window_end = datetime(2026, 5, 31, tzinfo=timezone.utc)
    db_session.add(
        ModelArtifact(
            id="artifact_baseline_promoted",
            model_key="blender_v2",
            model_version="baseline_v1",
            artifact_type="blender_v2_model",
            path="/tmp/baseline.json",
            created_at=window_start,
            status="promoted",
            metadata_json={},
        )
    )
    db_session.add(
        ModelArtifact(
            id="artifact_candidate_bad",
            model_key="blender_v2",
            model_version="candidate_bad",
            artifact_type="blender_v2_model",
            path="/tmp/candidate.json",
            created_at=window_end,
            status="candidate",
            metadata_json={},
        )
    )
    _add_metric_rows(db_session, model_version="baseline_v1", log_loss=0.80, brier=0.42, rps=0.36)
    _add_metric_rows(db_session, model_version="candidate_bad", log_loss=0.92, brier=0.50, rps=0.44)
    db_session.commit()

    evaluation = evaluate_candidate_model(db_session, candidate_version="candidate_bad")
    promotion = promote_candidate_model(db_session, candidate_version="candidate_bad")

    assert evaluation.status == "failed_gates"
    assert evaluation.warning is not None
    assert "log_loss" in evaluation.warning
    assert promotion.status == "blocked_promotion_gates"
    assert promotion.warning is not None
    assert "baseline_improvement" in promotion.warning
    candidate = db_session.get(ModelArtifact, "artifact_candidate_bad")
    assert candidate is not None
    assert candidate.status == "candidate"


def test_candidate_promotion_blocks_catastrophic_lightgbm_child_metric(
    db_session: Session,
) -> None:
    window_start = datetime.now(timezone.utc) - timedelta(days=14)
    window_end = datetime.now(timezone.utc) - timedelta(days=1)
    db_session.add(
        ModelArtifact(
            id="artifact_baseline_promoted_for_lightgbm_quarantine",
            model_key="blender_v2",
            model_version="baseline_before_lightgbm_quarantine",
            artifact_type="blender_v2_model",
            path="/tmp/baseline.json",
            created_at=window_start,
            status="promoted",
            metadata_json={},
        )
    )
    db_session.add(
        ModelArtifact(
            id="artifact_candidate_lightgbm_quarantine",
            model_key="blender_v2",
            model_version="candidate_lightgbm_quarantine",
            artifact_type="blender_v2_model",
            path="/tmp/candidate.json",
            created_at=window_end,
            status="candidate",
            metadata_json={},
        )
    )
    _add_metric_rows(
        db_session,
        model_version="baseline_before_lightgbm_quarantine",
        log_loss=0.80,
        brier=0.42,
        rps=0.36,
        window_start=window_start,
        window_end=window_end,
    )
    _add_metric_rows(
        db_session,
        model_version="candidate_lightgbm_quarantine",
        log_loss=0.60,
        brier=0.32,
        rps=0.26,
        window_start=window_start,
        window_end=window_end,
    )
    _add_metric_rows(
        db_session,
        model_key="lightgbm_multiclass",
        model_version="candidate_lightgbm_quarantine",
        log_loss=2.3204,
        brier=0.70,
        rps=0.55,
        window_start=window_start,
        window_end=window_end,
    )
    db_session.commit()

    evaluation = evaluate_candidate_model(
        db_session,
        candidate_version="candidate_lightgbm_quarantine",
    )
    promotion = promote_candidate_model(
        db_session,
        candidate_version="candidate_lightgbm_quarantine",
    )

    assert evaluation.status == "failed_gates"
    assert evaluation.warning is not None
    assert "lightgbm_quarantine" in evaluation.warning
    assert promotion.status == "blocked_promotion_gates"
    assert promotion.warning is not None
    assert "lightgbm_quarantine" in promotion.warning


def test_candidate_promotion_requires_material_improvement_and_enough_samples(
    db_session: Session,
) -> None:
    window_start = datetime(2026, 5, 1, tzinfo=timezone.utc)
    window_end = datetime(2026, 5, 31, tzinfo=timezone.utc)
    db_session.add(
        ModelArtifact(
            id="artifact_baseline_promoted_material",
            model_key="blender_v2",
            model_version="baseline_material",
            artifact_type="blender_v2_model",
            path="/tmp/baseline.json",
            created_at=window_start,
            status="promoted",
            metadata_json={},
        )
    )
    db_session.add(
        ModelArtifact(
            id="artifact_candidate_tiny_gain",
            model_key="blender_v2",
            model_version="candidate_tiny_gain",
            artifact_type="blender_v2_model",
            path="/tmp/candidate.json",
            created_at=window_end,
            status="candidate",
            metadata_json={},
        )
    )
    _add_metric_rows(
        db_session,
        model_version="baseline_material",
        log_loss=0.800,
        brier=0.420,
        rps=0.360,
        sample_count=250,
    )
    _add_metric_rows(
        db_session,
        model_version="candidate_tiny_gain",
        log_loss=0.799,
        brier=0.419,
        rps=0.359,
        sample_count=12,
    )
    db_session.commit()

    evaluation = evaluate_candidate_model(db_session, candidate_version="candidate_tiny_gain")
    promotion = promote_candidate_model(db_session, candidate_version="candidate_tiny_gain")

    assert evaluation.status == "failed_gates"
    assert evaluation.gate_results is not None
    assert evaluation.gate_results["checks"]["sample_count"]["passed"] is False
    assert evaluation.gate_results["checks"]["log_loss"]["passed"] is False
    assert "minimum_sample_count" in str(evaluation.warning)
    assert "material_improvement" in str(evaluation.warning)
    assert promotion.status == "blocked_promotion_gates"


def test_tournament_simulation_runs_monte_carlo_and_returns_advancement_distributions(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )

    response = client.get("/api/tournaments/comp_demo_wc26/simulation?simulations=250&seed=7")

    assert response.status_code == 200
    payload = response.json()
    assert payload["simulations"] == 250
    assert payload["team_paths"]
    first_path = payload["team_paths"][0]
    assert "finish_rank_distribution" in first_path
    assert "stage_advancement" in first_path
    assert sum(first_path["finish_rank_distribution"].values()) == pytest.approx(1.0)
    assert any(
        0.0 < row["advance_group"] < 1.0
        for row in payload["team_paths"]
    )


def test_monitoring_reports_feature_prediction_calibration_drift_and_freshness_sla(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    predictions = db_session.scalars(
        select(MatchPrediction).order_by(MatchPrediction.id.asc())
    ).all()
    assert len(predictions) >= 3
    for index, prediction in enumerate(predictions):
        prediction.predicted_at = datetime(2026, 5, 1 + index * 15, 12, tzinfo=timezone.utc)
        if index == 0:
            prediction.p_home, prediction.p_draw, prediction.p_away = 0.20, 0.30, 0.50
            feature_value = -3.0
        else:
            prediction.p_home, prediction.p_draw, prediction.p_away = 0.86, 0.10, 0.04
            feature_value = 3.0
        snapshot = prediction.match_feature_snapshot
        assert snapshot is not None
        snapshot.prediction_time_utc = prediction.predicted_at
        snapshot.style_matchup_diff = feature_value
        _set_snapshot_feature(snapshot, "style_matchup_diff", feature_value)
    _add_metric_rows(
        db_session,
        model_version="baseline_window",
        log_loss=0.70,
        brier=0.35,
        rps=0.30,
        window_start=datetime(2026, 4, 1, tzinfo=timezone.utc),
        window_end=datetime(2026, 4, 30, tzinfo=timezone.utc),
    )
    _add_metric_rows(
        db_session,
        model_version="latest_window",
        log_loss=0.90,
        brier=0.55,
        rps=0.44,
        window_start=datetime(2026, 5, 1, tzinfo=timezone.utc),
        window_end=datetime(2026, 5, 31, tzinfo=timezone.utc),
    )
    db_session.add(
        SourceSyncRun(
            id="sync_fixture_old_success",
            source_key="fixture_sync",
            source_type="fixtures",
            status="success",
            started_at=datetime(2000, 1, 1, tzinfo=timezone.utc),
            completed_at=datetime(2000, 1, 1, 1, tzinfo=timezone.utc),
            records_seen=6,
            records_created=6,
            records_updated=0,
            metadata_json={},
        )
    )
    db_session.commit()

    drift_response = client.get("/api/model/drift")
    health_response = client.get("/api/data-health")

    assert drift_response.status_code == 200
    drift_payload = drift_response.json()
    metric_names = {row["metric_name"] for row in drift_payload["metrics"]}
    warning_codes = {row["code"] for row in drift_payload["warnings"]}
    assert "prediction_psi:p_home" in metric_names
    assert "feature_psi:style_matchup_diff" in metric_names
    assert "calibration_window_drift" in warning_codes
    assert "prediction_distribution_drift" in warning_codes
    assert "feature_distribution_drift" in warning_codes

    assert health_response.status_code == 200
    health_payload = health_response.json()
    fixture_status = next(row for row in health_payload["source_statuses"] if row["source_key"] == "fixture_sync")
    assert fixture_status["status"] == "stale"
    assert any(check["code"] == "freshness_sla_breached" for check in health_payload["checks"])

    from app.jobs.monitoring import run_model_monitoring_checks

    monitor = run_model_monitoring_checks(db_session)
    assert monitor.status == "completed"
    assert monitor.drift_alerts >= 3
    persisted_alerts = db_session.scalars(
        select(ModelAlert).where(ModelAlert.alert_type == "model_drift")
    ).all()
    alert_codes = {alert.details_json["code"] for alert in persisted_alerts}
    assert {
        "calibration_window_drift",
        "prediction_distribution_drift",
        "feature_distribution_drift",
    } <= alert_codes


def _match(
    match_id: str,
    home_team_id: str,
    away_team_id: str,
    kickoff_at: datetime,
    home_score: int,
    away_score: int,
) -> Match:
    return Match(
        id=match_id,
        source="test",
        source_match_id=match_id,
        competition_id="competition",
        season_id="season",
        home_team_id=home_team_id,
        away_team_id=away_team_id,
        kickoff_at=kickoff_at,
        status="final",
        home_score_ft=home_score,
        away_score_ft=away_score,
        target_wdl="H" if home_score > away_score else "D" if home_score == away_score else "A",
    )


def _training_row(index: int, *, target: str, elo_diff: float) -> TrainingFeatureRow:
    features = {feature_name: 0.0 for feature_name in TRAINING_FEATURE_NAMES}
    features["elo_rating_diff"] = elo_diff
    features["team_rating_prior_diff"] = elo_diff
    features["home_rating_value"] = 1500.0 + elo_diff * 100
    features["away_rating_value"] = 1500.0 - elo_diff * 100
    return TrainingFeatureRow(
        match_id=f"training_{index}",
        kickoff_at=datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=index),
        prediction_time_utc=datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=index),
        target_wdl=target,
        feature_version=TRAINING_FEATURE_VERSION,
        features=features,
        sources={},
    )


def _valid_training_row(index: int, *, target: str, elo_diff: float) -> TrainingFeatureRow:
    row = _training_row(index, target=target, elo_diff=elo_diff)
    return TrainingFeatureRow(
        match_id=row.match_id,
        kickoff_at=row.kickoff_at,
        prediction_time_utc=row.prediction_time_utc,
        target_wdl=row.target_wdl,
        feature_version=row.feature_version,
        features=row.features,
        sources={source_key: "test" for source_key in REQUIRED_SOURCE_FLAGS},
    )


def _add_metric_rows(
    db_session: Session,
    *,
    model_key: str = "blender_v2",
    model_version: str,
    log_loss: float,
    brier: float,
    rps: float,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
    sample_count: int = 100,
) -> None:
    window_start = window_start or datetime(2026, 5, 1, tzinfo=timezone.utc)
    window_end = window_end or datetime(2026, 5, 31, tzinfo=timezone.utc)
    for metric_name, value in {
        "log_loss": log_loss,
        "brier_score": brier,
        "ranked_probability_score": rps,
    }.items():
        db_session.add(
            ModelMetric(
                id=f"metric_{model_key}_{model_version}_{metric_name}_{window_start.date()}",
                model_key=model_key,
                model_version=model_version,
                calibration_version=model_version,
                metric_name=metric_name,
                metric_value=value,
                sample_count=sample_count,
                window_start=window_start,
                window_end=window_end,
                computed_at=window_end,
                dimensions_json={"source": "test"},
            )
        )


def _set_snapshot_feature(snapshot: MatchFeatureSnapshot, feature_name: str, value: float) -> None:
    payload = dict(snapshot.features_jsonb)
    matchups = dict(payload.get("matchups") or {})
    features = dict(matchups.get("features") or {})
    features[feature_name] = value
    matchups["features"] = features
    payload["matchups"] = matchups
    snapshot.features_jsonb = payload
