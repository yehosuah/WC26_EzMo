from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.models import (
    CalibrationRun,
    LineupFeatureSnapshot,
    Match,
    MatchPrediction,
    ModelArtifact,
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


def test_model_promotion_gates_block_when_lift_and_audit_requirements_fail(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    _add_metric_triplet(
        db_session,
        model_key="active_model",
        model_version="advanced_v2",
        log_loss=0.62,
        brier_score=0.28,
        ranked_probability_score=0.22,
    )
    _add_metric_triplet(
        db_session,
        model_key="elo_only",
        model_version="elo_baseline_v1",
        log_loss=0.55,
        brier_score=0.25,
        ranked_probability_score=0.20,
    )
    db_session.add(
        CalibrationRun(
            id="promotion-gates-newer-calibration",
            calibration_version="cal_20260610_130000",
            started_at=datetime(2026, 6, 10, 13, tzinfo=timezone.utc),
            completed_at=datetime(2026, 6, 10, 13, 5, tzinfo=timezone.utc),
            status="completed",
            window_size=500,
            min_samples=100,
            sample_count=500,
            warning=None,
            parameters_json={"biases": [0.02, -0.01, -0.01]},
        )
    )
    db_session.commit()

    response = client.get("/api/model/promotion-gates")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "blocked"
    assert payload["summary"]["required_log_loss_lift_pct"] == 1.5
    assert payload["summary"]["best_model_key"] == "elo_only"
    gates = {gate["code"]: gate for gate in payload["gates"]}
    assert gates["baseline_log_loss_lift"]["status"] == "blocked"
    assert gates["calibration_current"]["status"] == "blocked"
    assert gates["segment_regression_guard"]["status"] == "blocked"
    assert gates["audit_pack_required"]["status"] == "blocked"
    assert gates["publication_memo_required"]["status"] == "blocked"
    assert gates["source_lineage_required"]["status"] == "blocked"
    assert gates["model_thesis_required"]["status"] == "blocked"
    assert gates["risk_register_required"]["status"] == "blocked"
    assert gates["catalyst_calendar_required"]["status"] == "blocked"
    assert "1.5%" in gates["baseline_log_loss_lift"]["message"]
    assert "prediction_audit_pack" in gates["audit_pack_required"]["message"]
    assert "missing" in gates["publication_memo_required"]["message"].lower()


def test_model_promotion_gates_block_catastrophic_lightgbm_outlier(
    client: TestClient,
    db_session: Session,
) -> None:
    _add_metric_triplet(
        db_session,
        model_key="active_model",
        model_version="advanced_v2",
        log_loss=0.50,
        brier_score=0.21,
        ranked_probability_score=0.18,
    )
    _add_metric_triplet(
        db_session,
        model_key="elo_only",
        model_version="elo_baseline_v1",
        log_loss=0.55,
        brier_score=0.24,
        ranked_probability_score=0.20,
    )
    _add_metric_triplet(
        db_session,
        model_key="lightgbm_multiclass",
        model_version="lightgbm_bad_v1",
        log_loss=2.3204,
        brier_score=0.70,
        ranked_probability_score=0.55,
    )
    db_session.commit()

    response = client.get("/api/model/promotion-gates")

    assert response.status_code == 200
    payload = response.json()
    gates = {gate["code"]: gate for gate in payload["gates"]}
    assert gates["catastrophic_model_metrics"]["status"] == "blocked"
    assert gates["catastrophic_model_metrics"]["metric_name"] == "log_loss"
    assert gates["catastrophic_model_metrics"]["metric_value"] == 2.3204
    assert "lightgbm_multiclass" in gates["catastrophic_model_metrics"]["message"]


def test_model_promotion_gates_pass_publication_evidence_when_metadata_is_present(
    client: TestClient,
    db_session: Session,
) -> None:
    generated_at = datetime.now(timezone.utc).isoformat()
    seed_demo_data(db_session)
    _seed_required_source_success(db_session)
    db_session.add(
        CalibrationRun(
            id="promotion-gates-current-calibration",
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
    db_session.commit()
    run = run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    run.metadata_json = {
        **run.metadata_json,
        "publication_memo": {
            "memo_id": "memo_stage5_test",
            "generated_at": generated_at,
            "recommendation": "publish",
            "decision_hinge": "Calibration and source lineage are current for the test slate.",
            "source_scope": {
                "providers_used": ["fixture_sync", "result_sync", "lineup_sync"],
                "provider_freshness": "all required demo providers synced",
                "official_vs_derived_fields": {
                    "fixtures": "provider_fact",
                    "probabilities": "model_output",
                    "lineups": "derived_calculation",
                },
                "missing_feeds": [],
            },
            "model_scope": {
                "model_version": run.model_version,
                "feature_version": run.feature_version,
                "calibration_version": run.calibration_version,
                "baseline_comparison": "active_model beats Elo-only by more than 1.5%",
                "segment_risks": [],
            },
            "material_outputs": {
                "prediction_count": 3,
                "confidence_tiers": {"low": 3, "medium": 0, "high": 0},
                "lineup_status": "expected",
            },
            "open_items": [],
        },
        "audit_pack": {
            "audit_pack_id": "audit_stage5_test",
            "generated_at": generated_at,
            "readiness_label": "ready_to_publish",
            "calculation_integrity": {
                "feature_build_success": True,
                "duplicate_current_rows": 0,
                "stale_calibration": False,
                "catastrophic_values": 0,
            },
            "source_integrity": {
                "raw_payload_exists": True,
                "normalized_rows_tie_out": True,
                "provider_conflicts_visible": True,
            },
            "decision_readiness": {
                "model_beats_baseline": True,
                "caveats_acceptable": True,
                "confidence_calibrated": True,
            },
            "issues": [],
        },
        "risk_register": {
            "generated_at": generated_at,
            "items": [
                {
                    "risk_id": "risk_draw_calibration_watch",
                    "risk_type": "model",
                    "severity": "medium",
                    "intended_edge": "Lineup-aware ensemble improves resolution over Elo.",
                    "unwanted_risk": "Draw calibration can degrade on balanced fixtures.",
                    "retained_uncertainty": "Small sample until tournament matchdays complete.",
                    "binding_constraint": "Limited official lineup evidence before release.",
                    "downside_case": "Balanced matches remain too home/away tilted.",
                    "mitigation": "Show caveat and block if classwise calibration breaches threshold.",
                    "monitoring_trigger": "draw_ece > 0.08",
                    "owner": "model-ops",
                    "status": "open",
                    "decision_impact": "Allow publication with visible calibration monitoring.",
                }
            ]
        },
        "tournament_catalysts": {
            "generated_at": generated_at,
            "items": [
                {
                    "catalyst_id": "cat_lineup_release",
                    "catalyst_type": "official_lineup_release",
                    "window_start": "2026-06-19T17:00:00+00:00",
                    "window_end": "2026-06-19T18:00:00+00:00",
                    "source": "provider lineup window",
                    "confidence": "medium",
                    "linked_model_key": "blender_v2",
                    "owner": "matchday-ops",
                    "prep_action": "Refresh prediction after official lineup release.",
                    "decision_implication": "Upgrade or downgrade lineup readiness.",
                    "impact_score": 0.9,
                    "status": "planned",
                }
            ]
        },
    }
    _add_metric_triplet(
        db_session,
        model_key="active_model",
        model_version="advanced_v2",
        log_loss=0.50,
        brier_score=0.21,
        ranked_probability_score=0.18,
        dimensions={"confederation": "test"},
    )
    _add_metric_triplet(
        db_session,
        model_key="elo_only",
        model_version="elo_baseline_v1",
        log_loss=0.55,
        brier_score=0.24,
        ranked_probability_score=0.20,
    )
    _seed_scored_segment_predictions(db_session, count=24)
    db_session.add(
        ModelArtifact(
            id="artifact_blender_v2_test_promoted",
            model_key="blender_v2",
            model_version="advanced_v2",
            artifact_type="blender_v2_model",
            path="/tmp/blender-v2-test.json",
            created_at=PREDICTED_AT,
            status="promoted",
            checksum="sha256:test",
            feature_version=run.feature_version,
            package_version="wc26-api-0.1.0",
            class_order_json=["H", "D", "A"],
            required_columns_json=["elo_diff"],
            promoted_at=PREDICTED_AT,
            metadata_json={
                "source_lineage": {
                    "generated_at": generated_at,
                    "training_data_snapshot": "demo_training_window",
                    "evaluation_data_snapshot": "demo_eval_window",
                    "providers": [
                        {
                            "source_key": "fixture_sync",
                            "source_type": "fixtures",
                            "evidence_label": "provider_fact",
                        }
                    ],
                },
                "thesis_tracker": {
                    "generated_at": generated_at,
                    "components": [
                        _thesis_component("elo_baseline"),
                        _thesis_component("scoreline_model"),
                        _thesis_component("lineup_features"),
                        _thesis_component("ensemble"),
                    ]
                },
            },
        )
    )
    db_session.commit()

    response = client.get("/api/model/promotion-gates")

    assert response.status_code == 200
    payload = response.json()
    gates = {gate["code"]: gate for gate in payload["gates"]}
    assert gates["baseline_log_loss_lift"]["status"] == "passed"
    assert gates["calibration_current"]["status"] == "passed"
    assert gates["segment_regression_guard"]["status"] == "passed"
    assert gates["audit_pack_required"]["status"] == "passed"
    assert gates["publication_memo_required"]["status"] == "passed"
    assert gates["source_lineage_required"]["status"] == "passed"
    assert gates["model_thesis_required"]["status"] == "passed"
    assert gates["risk_register_required"]["status"] == "passed"
    assert gates["catalyst_calendar_required"]["status"] == "passed"


def test_model_promotion_gates_consume_generated_publication_evidence(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    _seed_required_source_success(db_session)
    db_session.add(
        CalibrationRun(
            id="promotion-gates-generated-calibration",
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
    db_session.commit()
    run = run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    _add_metric_triplet(
        db_session,
        model_key="active_model",
        model_version="advanced_v2",
        log_loss=0.50,
        brier_score=0.21,
        ranked_probability_score=0.18,
        dimensions={"confederation": "test"},
    )
    _add_metric_triplet(
        db_session,
        model_key="elo_only",
        model_version="elo_baseline_v1",
        log_loss=0.55,
        brier_score=0.24,
        ranked_probability_score=0.20,
    )
    _seed_scored_segment_predictions(db_session, count=24)
    db_session.add(
        ModelArtifact(
            id="artifact_generated_evidence_blender",
            model_key="blender_v2",
            model_version=run.model_version,
            artifact_type="blender_v2_model",
            path="/tmp/blender-v2-generated-evidence.json",
            created_at=PREDICTED_AT,
            status="promoted",
            checksum="sha256:generated-evidence",
            feature_version=run.feature_version,
            package_version="wc26-api-0.1.0",
            class_order_json=["H", "D", "A"],
            required_columns_json=["elo_diff"],
            promoted_at=PREDICTED_AT,
            metadata_json={},
        )
    )
    db_session.commit()

    generation_response = client.post(
        "/api/publication-evidence/generate",
        json={"run_id": run.id},
    )
    response = client.get("/api/model/promotion-gates")

    assert generation_response.status_code == 200
    assert response.status_code == 200
    payload = response.json()
    gates = {gate["code"]: gate for gate in payload["gates"]}
    assert gates["audit_pack_required"]["status"] == "passed"
    assert gates["publication_memo_required"]["status"] == "passed"
    assert gates["source_lineage_required"]["status"] == "passed"
    assert gates["model_thesis_required"]["status"] == "passed"
    assert gates["risk_register_required"]["status"] == "passed"
    assert gates["catalyst_calendar_required"]["status"] == "passed"


def test_model_promotion_gates_pass_segment_guard_from_scored_prediction_segments(
    client: TestClient,
    db_session: Session,
) -> None:
    _seed_scored_segment_predictions(db_session, count=24)

    response = client.get("/api/model/promotion-gates")

    assert response.status_code == 200
    payload = response.json()
    gates = {gate["code"]: gate for gate in payload["gates"]}
    segment_gate = gates["segment_regression_guard"]
    assert segment_gate["status"] == "passed"
    assert segment_gate["metric_name"] == "segment_min_log_loss_lift_pct"
    assert segment_gate["metric_value"] > 0
    assert "scored PRD major-segment buckets" in segment_gate["message"]


def test_model_promotion_gates_warn_segment_guard_for_non_material_prd_segment_softness(
    client: TestClient,
    db_session: Session,
) -> None:
    _seed_scored_segment_predictions(db_session, count=24)
    _soften_neutral_segment_predictions(db_session, target_probability=0.358)

    response = client.get("/api/model/promotion-gates")

    assert response.status_code == 200
    payload = response.json()
    gates = {gate["code"]: gate for gate in payload["gates"]}
    segment_gate = gates["segment_regression_guard"]
    assert segment_gate["status"] == "warning"
    assert segment_gate["metric_name"] == "segment_min_log_loss_lift_pct"
    assert -1.0 < segment_gate["metric_value"] < 0.0
    assert segment_gate["threshold"] == -1.0
    assert "within the PRD tolerance" in segment_gate["message"]
    assert "venue_type:neutral" in segment_gate["message"]
    assert "confidence:" not in segment_gate["message"]
    assert "top_probability:" not in segment_gate["message"]
    assert "publish with caveats" in segment_gate["decision_impact"]


def test_model_promotion_gates_block_segment_guard_for_material_prd_segment_regression(
    client: TestClient,
    db_session: Session,
) -> None:
    _seed_scored_segment_predictions(db_session, count=24)
    _soften_neutral_segment_predictions(db_session, target_probability=0.33)

    response = client.get("/api/model/promotion-gates")

    assert response.status_code == 200
    payload = response.json()
    gates = {gate["code"]: gate for gate in payload["gates"]}
    segment_gate = gates["segment_regression_guard"]
    assert segment_gate["status"] == "blocked"
    assert segment_gate["metric_name"] == "segment_min_log_loss_lift_pct"
    assert segment_gate["metric_value"] < -1.0
    assert segment_gate["threshold"] == -1.0
    assert "material segment regressions beyond the PRD tolerance" in segment_gate["message"]
    assert "venue_type:neutral" in segment_gate["message"]
    assert "switch affected publications to Elo-backed caveated output" in segment_gate[
        "decision_impact"
    ]


def test_model_promotion_gates_block_segment_guard_when_scored_sample_is_underpowered(
    client: TestClient,
    db_session: Session,
) -> None:
    _seed_scored_segment_predictions(db_session, count=9)

    response = client.get("/api/model/promotion-gates")

    assert response.status_code == 200
    payload = response.json()
    gates = {gate["code"]: gate for gate in payload["gates"]}
    segment_gate = gates["segment_regression_guard"]
    assert segment_gate["status"] == "blocked"
    assert segment_gate["metric_name"] == "scored_segment_predictions"
    assert segment_gate["metric_value"] == 9
    assert "Need at least 20" in segment_gate["message"]


def _add_metric_triplet(
    db_session: Session,
    *,
    model_key: str,
    model_version: str,
    log_loss: float,
    brier_score: float,
    ranked_probability_score: float,
    dimensions: Optional[dict[str, Any]] = None,
) -> None:
    computed_at = datetime(2026, 6, 15, 12, tzinfo=timezone.utc)
    for metric_name, value in {
        "log_loss": log_loss,
        "brier_score": brier_score,
        "ranked_probability_score": ranked_probability_score,
    }.items():
        db_session.add(
            ModelMetric(
                id=f"promotion_gate_{model_key}_{model_version}_{metric_name}",
                model_key=model_key,
                model_version=model_version,
                calibration_version=model_version,
                metric_name=metric_name,
                metric_value=value,
                sample_count=100,
                window_start=datetime(2026, 6, 1, tzinfo=timezone.utc),
                window_end=computed_at,
                computed_at=computed_at,
                dimensions_json=dimensions or {"source": "test"},
            )
        )


def _thesis_component(component_key: str) -> dict[str, object]:
    return {
        "component_key": component_key,
        "thesis_statement": f"{component_key} adds explicit, testable edge.",
        "pillars": ["team_strength", "lineup", "calibration"],
        "confirming_evidence": ["walk-forward log loss improves"],
        "disconfirming_evidence": ["segment regression or baseline underperformance"],
        "kill_criteria": ["log_loss_regression_pct > 1.5"],
        "action_triggers": ["retrain", "recalibrate", "block_publication"],
        "next_proof_point": "next completed matchday evaluation window",
        "owner": "model-ops",
        "status": "active",
    }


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
                id=f"promotion-gates-{source_key}",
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
    db_session.commit()


def _seed_scored_segment_predictions(db_session: Session, *, count: int) -> PredictionRun:
    seed_demo_data(db_session)
    template = db_session.scalars(select(Match).order_by(Match.kickoff_at.asc())).first()
    assert template is not None
    run = PredictionRun(
        id=f"segment_run_{count}",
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
        top_probability = {"low": 0.42, "medium": 0.55, "high": 0.72}[confidence]
        active = _probabilities_for_target(target, top_probability)
        elo = _probabilities_for_target(target, 0.36)
        kickoff_at = datetime(2026, 6, 1, 18, tzinfo=timezone.utc) + timedelta(days=index)
        match = Match(
            id=f"segment_match_{count}_{index}",
            source="segment_gate_test",
            source_match_id=f"segment-gate-test-{count}-{index}",
            competition_id=template.competition_id,
            season_id=template.season_id,
            home_team_id=template.home_team_id,
            away_team_id=template.away_team_id,
            kickoff_at=kickoff_at,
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
            id=f"segment_prediction_{count}_{index}",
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
                id=f"segment_prediction_{count}_{index}_elo",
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
                id=f"segment_lineup_{count}_{index}",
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
        .where(Match.venue_type == "neutral")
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
