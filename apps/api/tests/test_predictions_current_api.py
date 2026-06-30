from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.ingestion.sync import run_source_sync
from app.models import (
    CalibrationRun,
    LineupFeatureSnapshot,
    Match,
    MatchPrediction,
    ModelMetric,
    PredictionComponent,
    PredictionRun,
    SourceSyncRun,
)
from app.predictions.service import run_prediction_snapshots
from wc26.evaluation.metrics import (
    ProbabilityTriplet,
    log_loss,
    multiclass_brier_score,
    ranked_probability_score,
)


PREDICTED_AT = datetime(2026, 6, 10, 12, tzinfo=timezone.utc)


def test_current_predictions_endpoint_returns_deduped_readiness_labeled_state(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)

    prediction = db_session.scalars(
        select(MatchPrediction)
        .where(MatchPrediction.status == "current")
        .order_by(MatchPrediction.match_id.asc(), MatchPrediction.id.asc())
    ).first()
    assert prediction is not None
    db_session.add(_duplicate_current_prediction(prediction))
    db_session.add(
        CalibrationRun(
            id="current-endpoint-newer-calibration",
            calibration_version="cal_20260610_130000",
            started_at=PREDICTED_AT + timedelta(hours=1),
            completed_at=PREDICTED_AT + timedelta(hours=1, minutes=5),
            status="completed",
            window_size=500,
            min_samples=100,
            sample_count=500,
            warning=None,
            parameters_json={"biases": [0.01, -0.01, 0.0]},
        )
    )
    db_session.add(
        SourceSyncRun(
            id="current-endpoint-lineup-sync-failed",
            source_key="lineup_sync",
            source_type="lineups",
            status="failed",
            started_at=PREDICTED_AT + timedelta(minutes=30),
            completed_at=PREDICTED_AT + timedelta(minutes=31),
            records_seen=0,
            records_created=0,
            records_updated=0,
            error_message="demo lineup adapter is not an official availability feed",
            metadata_json={},
        )
    )
    db_session.commit()

    response = client.get("/api/predictions/current")

    assert response.status_code == 200
    payload = response.json()
    assert payload["summary"]["returned_predictions"] == 3
    assert payload["summary"]["duplicate_current_prediction_count"] == 1
    assert (
        payload["summary"]["publication_scope_mode"]
        == "default_scope_until_publication_scope_exists"
    )
    keys = [
        (row["match_id"], row["prediction_type"], row["publication_scope"])
        for row in payload["items"]
    ]
    assert len(keys) == len(set(keys))
    duplicated_match_row = next(
        row for row in payload["items"] if row["match_id"] == prediction.match_id
    )
    assert duplicated_match_row["prediction_id"] == f"{prediction.id}-duplicate-current"
    assert duplicated_match_row["publication_readiness"] == "blocked"
    warning_codes = {warning["code"] for warning in duplicated_match_row["warnings"]}
    assert "duplicate_current_predictions" in warning_codes
    assert "calibration_mismatch" in warning_codes
    assert "source_health_problem" in warning_codes
    assert any("official" in item.lower() for item in duplicated_match_row["why_uncertain"])


def test_current_predictions_block_when_availability_feed_is_missing(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)

    response = client.get("/api/predictions/current")

    assert response.status_code == 200
    payload = response.json()
    assert payload["items"]
    first_row = payload["items"][0]
    warnings = {warning["code"]: warning for warning in first_row["warnings"]}
    assert first_row["publication_readiness"] == "blocked"
    assert warnings["official_availability_feed_missing"]["severity"] == "critical"
    assert "player_availability_snapshots" in warnings["official_availability_feed_missing"]["message"]
    assert any("availability" in item.lower() for item in first_row["why_uncertain"])
    assert any("availability provider" in item.lower() for item in first_row["what_would_change_this"])


def test_current_predictions_do_not_block_on_optional_source_caveats(
    client: TestClient,
    db_session: Session,
    monkeypatch,
) -> None:
    seed_demo_data(db_session)
    for source_key in [
        "fixture_sync",
        "result_sync",
        "lineup_sync",
        "player_value_sync",
        "elo_sync",
    ]:
        run_source_sync(db_session, source_key)
    run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    monkeypatch.delenv("FOOTBALL_DATA_API_TOKEN", raising=False)
    monkeypatch.delenv("WC26_ENABLE_FRAGILE_SOURCES", raising=False)
    run_source_sync(db_session, "football_data_org")
    run_source_sync(db_session, "soccerdata_fbref")

    response = client.get("/api/predictions/current")

    assert response.status_code == 200
    payload = response.json()
    assert payload["items"]
    first_row = payload["items"][0]
    warning_codes = {warning["code"] for warning in first_row["warnings"]}
    assert "source_health_problem" not in warning_codes


def test_current_predictions_block_when_segment_regression_guard_blocks(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    _seed_scored_segment_predictions(db_session, count=24)
    _soften_neutral_segment_predictions(db_session, target_probability=0.33)

    response = client.get("/api/predictions/current")

    assert response.status_code == 200
    payload = response.json()
    assert payload["items"]
    first_row = payload["items"][0]
    warnings = {warning["code"]: warning for warning in first_row["warnings"]}
    assert first_row["publication_readiness"] == "blocked"
    assert warnings["segment_regression_guard"]["severity"] == "critical"
    assert "venue_type:neutral" in warnings["segment_regression_guard"]["message"]
    assert first_row["publication_model"]["status"] == "baseline_publication_fallback"
    assert "segment_regression_guard" in first_row["publication_model"]["reason_codes"]
    assert any("segment" in item.lower() for item in first_row["why_uncertain"])
    assert any("elo-backed" in item.lower() for item in first_row["what_would_change_this"])


def test_current_and_match_prediction_publish_best_validated_fallback_when_active_model_loses_to_baseline(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    prediction = db_session.scalars(
        select(MatchPrediction)
        .where(MatchPrediction.status == "current")
        .order_by(MatchPrediction.match_id.asc(), MatchPrediction.id.asc())
    ).first()
    assert prediction is not None
    prediction.model_version = "advanced_v2"
    prediction.p_home = 0.70
    prediction.p_draw = 0.20
    prediction.p_away = 0.10
    prediction.predicted_class = "H"
    prediction.confidence = "high"
    poisson_component = next(
        component
        for component in prediction.components
        if component.component_name == "poisson_score_model"
    )
    poisson_component.p_home = 0.20
    poisson_component.p_draw = 0.25
    poisson_component.p_away = 0.55
    expected_probabilities = {
        "p_home": poisson_component.p_home,
        "p_draw": poisson_component.p_draw,
        "p_away": poisson_component.p_away,
    }
    _add_metric(
        db_session,
        model_key="active_model",
        model_version="advanced_v2",
        metric_name="log_loss",
        metric_value=0.62,
    )
    _add_metric(
        db_session,
        model_key="elo_only",
        model_version="elo_baseline_v1",
        metric_name="log_loss",
        metric_value=0.55,
    )
    _add_metric(
        db_session,
        model_key="poisson_only",
        model_version="poisson_baseline_v1",
        metric_name="log_loss",
        metric_value=0.50,
    )
    db_session.commit()

    current_response = client.get("/api/predictions/current")
    match_response = client.get(f"/api/matches/{prediction.match_id}/prediction")

    assert current_response.status_code == 200
    assert match_response.status_code == 200
    current_row = next(
        row
        for row in current_response.json()["items"]
        if row["match_id"] == prediction.match_id
    )
    for payload in (current_row, match_response.json()):
        warnings = {warning["code"]: warning for warning in payload["warnings"]}
        publication_model = payload["publication_model"]
        assert payload["publication_readiness"] == "blocked"
        assert warnings["active_model_underperforms_baseline"]["severity"] == "critical"
        assert warnings["baseline_publication_fallback"]["severity"] == "warning"
        assert publication_model["status"] == "baseline_publication_fallback"
        assert publication_model["model_version"] == "poisson_only_baseline_fallback"
        assert publication_model["source_component"] == "poisson_score_model"
        assert "active_model_underperforms_baseline" in publication_model["reason_codes"]
        assert "baseline_publication_fallback" in publication_model["reason_codes"]
        assert publication_model["probabilities"] == expected_probabilities
        assert payload["model_version"] == "advanced_v2"
        published_probabilities = payload.get("probabilities") or {
            "p_home": payload["p_home"],
            "p_draw": payload["p_draw"],
            "p_away": payload["p_away"],
        }
        assert published_probabilities == expected_probabilities
        assert payload["predicted_class"] == "A"
        assert payload["confidence"] == "medium"


def test_current_predictions_ignore_newer_ineligible_calibration_rows(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    db_session.add(
        CalibrationRun(
            id="current-endpoint-eligible-calibration",
            calibration_version="cal_20260610_110000",
            started_at=PREDICTED_AT - timedelta(hours=1),
            completed_at=PREDICTED_AT - timedelta(minutes=55),
            status="completed",
            window_size=500,
            min_samples=100,
            sample_count=500,
            warning=None,
            parameters_json={"biases": [0.01, -0.01, 0.0]},
        )
    )
    db_session.commit()
    run = run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    assert run.calibration_version == "cal_20260610_110000"
    db_session.add(
        CalibrationRun(
            id="current-endpoint-newer-ineligible-calibration",
            calibration_version="cal_20260610_130000",
            started_at=PREDICTED_AT + timedelta(hours=1),
            completed_at=PREDICTED_AT + timedelta(hours=1, minutes=5),
            status="completed",
            window_size=500,
            min_samples=100,
            sample_count=500,
            warning=None,
            parameters_json={"selection_policy": "missing_applicable_parameters"},
        )
    )
    db_session.commit()

    response = client.get("/api/predictions/current")

    assert response.status_code == 200
    payload = response.json()
    assert payload["items"]
    warning_codes = {
        warning["code"]
        for row in payload["items"]
        for warning in row["warnings"]
    }
    assert "calibration_mismatch" not in warning_codes


def _add_metric(
    db_session: Session,
    *,
    model_key: str,
    model_version: str,
    metric_name: str,
    metric_value: float,
) -> None:
    db_session.add(
        ModelMetric(
            id=f"current_api_{model_key}_{metric_name}",
            model_key=model_key,
            model_version=model_version,
            calibration_version="cal_20260610_110000",
            metric_name=metric_name,
            metric_value=metric_value,
            sample_count=128,
            window_start=PREDICTED_AT - timedelta(days=30),
            window_end=PREDICTED_AT,
            computed_at=PREDICTED_AT + timedelta(minutes=10),
            dimensions_json={},
        )
    )


def _duplicate_current_prediction(prediction: MatchPrediction) -> MatchPrediction:
    return MatchPrediction(
        id=f"{prediction.id}-duplicate-current",
        match_id=prediction.match_id,
        prediction_run_id=prediction.prediction_run_id,
        model_version=prediction.model_version,
        feature_version=prediction.feature_version,
        calibration_version=prediction.calibration_version,
        predicted_at=prediction.predicted_at + timedelta(minutes=5),
        prediction_type=prediction.prediction_type,
        raw_p_home=prediction.raw_p_home,
        raw_p_draw=prediction.raw_p_draw,
        raw_p_away=prediction.raw_p_away,
        p_home=prediction.p_home,
        p_draw=prediction.p_draw,
        p_away=prediction.p_away,
        predicted_class=prediction.predicted_class,
        confidence=prediction.confidence,
        entropy=prediction.entropy,
        is_calibrated=prediction.is_calibrated,
        status="current",
    )


def _seed_scored_segment_predictions(db_session: Session, *, count: int) -> PredictionRun:
    template = db_session.scalars(select(Match).order_by(Match.kickoff_at.asc())).first()
    assert template is not None
    run = PredictionRun(
        id=f"current_segment_run_{count}",
        model_version="advanced_v2",
        feature_version="segment_fixture_v0",
        calibration_version="cal_20260610_110000",
        run_kind="segment_test",
        started_at=PREDICTED_AT - timedelta(hours=12),
        completed_at=PREDICTED_AT - timedelta(hours=11, minutes=55),
        status="completed",
        metadata_json={},
    )
    db_session.add(run)
    for index in range(count):
        target = ("H", "A", "D")[index % 3]
        confidence = ("low", "medium", "high")[index % 3]
        active = _probabilities_for_target(
            target,
            {"low": 0.42, "medium": 0.55, "high": 0.72}[confidence],
        )
        elo = _probabilities_for_target(target, 0.36)
        match = Match(
            id=f"current_segment_match_{count}_{index}",
            source="segment_gate_test",
            source_match_id=f"current-segment-gate-test-{count}-{index}",
            competition_id=template.competition_id,
            season_id=template.season_id,
            home_team_id=template.home_team_id,
            away_team_id=template.away_team_id,
            kickoff_at=datetime(2026, 6, 1, 18, tzinfo=timezone.utc) + timedelta(days=index),
            stage="Group Stage" if index % 2 == 0 else "Knockout Stage",
            round="Matchday 1" if index % 2 == 0 else "Round of 16",
            status="final",
            home_score_ft=1 if target == "H" else 0,
            away_score_ft=1 if target == "A" else 0,
            target_wdl=target,
            is_neutral_site=index % 2 == 1,
            venue_type="neutral" if index % 2 == 1 else "home_away",
            venue_name=None,
            venue_city=None,
            venue_country_code=None,
        )
        prediction = MatchPrediction(
            id=f"current_segment_prediction_{count}_{index}",
            match=match,
            prediction_run=run,
            model_version=run.model_version,
            feature_version=run.feature_version,
            calibration_version=run.calibration_version,
            predicted_at=PREDICTED_AT + timedelta(minutes=index),
            prediction_type="pre_match",
            raw_p_home=active.p_home,
            raw_p_draw=active.p_draw,
            raw_p_away=active.p_away,
            p_home=active.p_home,
            p_draw=active.p_draw,
            p_away=active.p_away,
            predicted_class=target,
            confidence=confidence,
            entropy=0.9,
            is_calibrated=True,
            status="scored",
            result_wdl=target,
            log_loss=log_loss(active, target),
            brier_score=multiclass_brier_score(active, target),
            ranked_probability_score=ranked_probability_score(active, target),
        )
        db_session.add(prediction)
        db_session.add(
            PredictionComponent(
                id=f"current_segment_prediction_{count}_{index}_elo",
                match_prediction=prediction,
                component_name="elo",
                p_home=elo.p_home,
                p_draw=elo.p_draw,
                p_away=elo.p_away,
                weight=1.0,
                impact_home=0.0,
                impact_draw=0.0,
                impact_away=0.0,
                summary="Elo baseline",
                details_json={},
            )
        )
        lineup_status = "official" if index % 2 == 0 else "expected"
        db_session.add(
            LineupFeatureSnapshot(
                id=f"current_segment_lineup_{count}_{index}",
                match_prediction=prediction,
                match=match,
                prediction_time_utc=prediction.predicted_at,
                home_status=lineup_status,
                away_status=lineup_status,
                home_formation=None,
                away_formation=None,
                expected_xi_value_home=0.0,
                expected_xi_value_away=0.0,
                xi_value_diff=0.0,
                attack_value_vs_defense_diff=0.0,
                midfield_value_diff=0.0,
                gk_value_diff=0.0,
                expected_missing_value_home=0.0,
                expected_missing_value_away=0.0,
                lineup_certainty_home=0.9,
                lineup_certainty_away=0.9,
                lineup_certainty_diff=0.0,
                features_json={},
                created_at=prediction.predicted_at,
            )
        )
    db_session.commit()
    return run


def _soften_neutral_segment_predictions(
    db_session: Session,
    *,
    target_probability: float,
) -> None:
    predictions = db_session.scalars(
        select(MatchPrediction)
        .join(Match, Match.id == MatchPrediction.match_id)
        .where(Match.source == "segment_gate_test", Match.venue_type == "neutral")
    ).all()
    assert predictions
    for prediction in predictions:
        assert prediction.result_wdl is not None
        probabilities = _probabilities_for_target(prediction.result_wdl, target_probability)
        prediction.raw_p_home = probabilities.p_home
        prediction.raw_p_draw = probabilities.p_draw
        prediction.raw_p_away = probabilities.p_away
        prediction.p_home = probabilities.p_home
        prediction.p_draw = probabilities.p_draw
        prediction.p_away = probabilities.p_away
        prediction.log_loss = log_loss(probabilities, prediction.result_wdl)
        prediction.brier_score = multiclass_brier_score(probabilities, prediction.result_wdl)
        prediction.ranked_probability_score = ranked_probability_score(
            probabilities,
            prediction.result_wdl,
        )
    db_session.commit()


def _probabilities_for_target(target: str, target_probability: float) -> ProbabilityTriplet:
    other_probability = round((1.0 - target_probability) / 2.0, 6)
    if target == "H":
        return ProbabilityTriplet(target_probability, other_probability, other_probability)
    if target == "A":
        return ProbabilityTriplet(other_probability, other_probability, target_probability)
    return ProbabilityTriplet(other_probability, target_probability, other_probability)
