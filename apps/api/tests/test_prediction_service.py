from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.features.training_dataset import TRAINING_FEATURE_VERSION
from app.ingestion.seed_demo import seed_demo_data
from app.models import (
    ExternalConsensusSnapshot,
    CalibrationRun,
    LineupFeatureSnapshot,
    Match,
    MatchFeatureSnapshot,
    MatchPrediction,
    PredictionComponent,
    PredictionRun,
    StandingSnapshot,
    Team,
)
from app.domain.ids import stable_entity_id
from app.predictions.probabilities import WdlProbabilities
from app.predictions.service import blend_probabilities_fixed, ensure_utc, run_prediction_snapshots


def assert_valid_probability_triplet(prediction: MatchPrediction) -> None:
    assert prediction.p_home >= 0
    assert prediction.p_draw >= 0
    assert prediction.p_away >= 0
    assert prediction.p_home + prediction.p_draw + prediction.p_away == pytest.approx(1.0)


def test_prediction_service_persists_runs_snapshots_and_components(db_session: Session) -> None:
    seed_demo_data(db_session)

    run = run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )

    scheduled_count = db_session.scalar(
        select(func.count()).select_from(Match).where(Match.status == "scheduled")
    )
    predictions = db_session.scalars(select(MatchPrediction)).all()
    components = db_session.scalars(select(PredictionComponent)).all()
    lineup_snapshots = db_session.scalars(select(LineupFeatureSnapshot)).all()
    match_feature_snapshots = db_session.scalars(select(MatchFeatureSnapshot)).all()

    assert run.status == "completed"
    assert run.model_version == "wdl_snapshot_v0"
    assert db_session.scalar(select(func.count()).select_from(PredictionRun)) == 1
    assert len(predictions) == scheduled_count
    assert len(components) == scheduled_count * 5
    assert len(lineup_snapshots) == scheduled_count
    assert len(match_feature_snapshots) == scheduled_count
    for prediction in predictions:
        assert prediction.prediction_run_id == run.id
        assert prediction.feature_version == "stage5_chemistry_matchup_v0"
        assert prediction.calibration_version == "uncalibrated_v0"
        assert prediction.is_calibrated is False
        assert prediction.status == "current"
        assert prediction.predicted_class in {"H", "D", "A"}
        assert prediction.confidence in {"low", "medium", "high"}
        assert_valid_probability_triplet(prediction)
        component_names = {component.component_name for component in prediction.components}
        assert component_names == {"elo", "poisson_score_model", "blend", "chemistry", "matchup"}
        chemistry_component = next(
            component for component in prediction.components if component.component_name == "chemistry"
        )
        matchup_component = next(
            component for component in prediction.components if component.component_name == "matchup"
        )
        assert chemistry_component.weight == 0.0
        assert matchup_component.weight == 0.0
        assert chemistry_component.details_json["included_in_blender"] is False
        assert matchup_component.details_json["included_in_blender"] is False
        assert chemistry_component.details_json["training_feature_group"] == "chemistry"
        assert matchup_component.details_json["training_feature_group"] == "matchup"
        assert chemistry_component.details_json["validated_lift"]["status"] in {
            "pending_walk_forward",
            "measured",
        }
        assert matchup_component.details_json["validated_lift"]["status"] in {
            "pending_walk_forward",
            "measured",
        }
        assert chemistry_component.details_json["feature_version"] == "chemistry_v0"
        assert matchup_component.details_json["feature_version"] == "matchup_v0"
        blend_component = next(
            component for component in prediction.components if component.component_name == "blend"
        )
        assert blend_component.details_json["draw_adjustment"]["margin"] == pytest.approx(0.18)
        assert blend_component.details_json["draw_adjustment"]["max_logit_lift"] == pytest.approx(
            0.38
        )
        assert {
            "p_home",
            "p_draw",
            "p_away",
        } <= set(blend_component.details_json["unadjusted_probabilities"])
        assert prediction.lineup_snapshot is not None
        assert prediction.match_feature_snapshot is not None
        assert prediction.match_feature_snapshot.match_id == prediction.match_id
        assert prediction.match_feature_snapshot.feature_version == "stage5_chemistry_matchup_v0"
        assert prediction.match_feature_snapshot.chemistry_feature_version == "chemistry_v0"
        assert prediction.match_feature_snapshot.matchup_feature_version == "matchup_v0"
        assert prediction.match_feature_snapshot.features_jsonb["chemistry"]["feature_version"] == "chemistry_v0"
        assert prediction.match_feature_snapshot.features_jsonb["matchups"]["feature_version"] == "matchup_v0"
        assert prediction.match_feature_snapshot.lineup_chemistry_diff == pytest.approx(
            prediction.match_feature_snapshot.features_jsonb["chemistry"]["features"][
                "lineup_chemistry_diff"
            ]
        )
        for component in prediction.components:
            assert {
                "probability_delta",
                "impact_reference",
            } <= set(component.details_json)
            probability_delta = component.details_json["probability_delta"]
            assert set(probability_delta) == {"p_home", "p_draw", "p_away"}
            assert component.impact_home == pytest.approx(probability_delta["p_home"])
            assert component.impact_draw == pytest.approx(probability_delta["p_draw"])
            assert component.impact_away == pytest.approx(probability_delta["p_away"])
        assert prediction.lineup_snapshot.match_id == prediction.match_id
        assert set(prediction.lineup_snapshot.features_json["features"]) >= {
            "expected_xi_value_home",
            "expected_xi_value_away",
            "xi_value_diff",
            "attack_value_vs_defense_diff",
            "midfield_value_diff",
            "gk_value_diff",
            "expected_missing_value_home",
            "expected_missing_value_away",
            "lineup_certainty_home",
            "lineup_certainty_away",
            "lineup_certainty_diff",
        }


def test_prediction_service_clears_session_state_between_snapshot_batches(
    db_session: Session,
    monkeypatch,
) -> None:
    seed_demo_data(db_session)
    flush_calls = 0
    expunge_calls = 0
    original_flush = db_session.flush
    original_expunge_all = db_session.expunge_all

    def counted_flush(*args, **kwargs):
        nonlocal flush_calls
        flush_calls += 1
        return original_flush(*args, **kwargs)

    def counted_expunge_all() -> None:
        nonlocal expunge_calls
        expunge_calls += 1
        original_expunge_all()

    monkeypatch.setattr(db_session, "flush", counted_flush)
    monkeypatch.setattr(db_session, "expunge_all", counted_expunge_all)

    run = run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
        flush_batch_size=1,
    )

    scheduled_count = db_session.scalar(
        select(func.count()).select_from(Match).where(Match.status == "scheduled")
    )
    assert run.status == "completed"
    assert flush_calls >= scheduled_count
    assert expunge_calls >= scheduled_count


def test_fixed_blend_lifts_draw_for_even_raw_matchup() -> None:
    probabilities = blend_probabilities_fixed(
        WdlProbabilities(p_home=0.364, p_draw=0.272, p_away=0.364),
        WdlProbabilities(p_home=0.364, p_draw=0.272, p_away=0.364),
    )

    assert probabilities.p_home == pytest.approx(0.323, abs=0.001)
    assert probabilities.p_draw == pytest.approx(0.353, abs=0.001)
    assert probabilities.p_away == pytest.approx(0.323, abs=0.001)
    assert probabilities.p_draw > probabilities.p_home
    assert probabilities.p_draw > probabilities.p_away


def test_prediction_service_creates_new_snapshot_without_mutating_locked_prediction(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)

    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    first_prediction = db_session.scalars(
        select(MatchPrediction).order_by(MatchPrediction.predicted_at.asc())
    ).first()
    assert first_prediction is not None
    first_prediction.status = "locked"
    first_values = (
        first_prediction.id,
        first_prediction.match_id,
        first_prediction.p_home,
        first_prediction.p_draw,
        first_prediction.p_away,
        first_prediction.predicted_at,
    )
    db_session.commit()

    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 11, 12, tzinfo=timezone.utc),
    )

    unchanged = db_session.get(MatchPrediction, first_values[0])
    assert unchanged is not None
    assert (
        unchanged.id,
        unchanged.match_id,
        unchanged.p_home,
        unchanged.p_draw,
        unchanged.p_away,
        ensure_utc(unchanged.predicted_at),
    ) == first_values
    assert unchanged.status == "locked"

    snapshots_for_match = db_session.scalars(
        select(MatchPrediction).where(MatchPrediction.match_id == first_values[1])
    ).all()
    assert len(snapshots_for_match) == 2


def test_prediction_service_adds_external_consensus_as_benchmark_only_component(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    match = db_session.scalars(
        select(Match)
        .where(Match.status == "scheduled")
        .order_by(Match.kickoff_at.asc(), Match.id.asc())
    ).first()
    assert match is not None
    db_session.add(
        ExternalConsensusSnapshot(
            id="consensus_pre_match",
            match_id=match.id,
            as_of_date=datetime(2026, 6, 9, 12, tzinfo=timezone.utc),
            source="consensus_test",
            p_home=0.5,
            p_draw=0.25,
            p_away=0.25,
            consensus_entropy=1.0397,
            metadata_json={"feed": "unit_test"},
        )
    )
    db_session.add(
        ExternalConsensusSnapshot(
            id="consensus_future_should_not_leak",
            match_id=match.id,
            as_of_date=datetime(2026, 6, 11, 12, tzinfo=timezone.utc),
            source="consensus_future",
            p_home=0.99,
            p_draw=0.005,
            p_away=0.005,
            consensus_entropy=0.0629,
            metadata_json={"feed": "future"},
        )
    )
    db_session.flush()

    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )

    prediction = db_session.scalars(
        select(MatchPrediction).where(MatchPrediction.match_id == match.id)
    ).one()
    components = {component.component_name: component for component in prediction.components}

    assert "external_consensus" in components
    consensus_component = components["external_consensus"]
    assert consensus_component.weight == 0.0
    assert consensus_component.p_home == 0.5
    assert consensus_component.p_draw == 0.25
    assert consensus_component.p_away == 0.25
    assert consensus_component.details_json["mode"] == "benchmark_only"
    assert consensus_component.details_json["source"] == "consensus_test"
    assert consensus_component.details_json["included_in_blender"] is False
    assert prediction.raw_p_home == consensus_component.details_json["pure_model_probabilities"]["p_home"]


def test_prediction_service_adjusts_group_match_probabilities_from_live_standings(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    predicted_at = datetime(2026, 6, 10, 12, tzinfo=timezone.utc)
    baseline_run = run_prediction_snapshots(db_session, predicted_at=predicted_at)
    match = db_session.scalars(
        select(Match)
        .where(Match.status == "scheduled")
        .order_by(Match.kickoff_at.asc(), Match.id.asc())
    ).first()
    assert match is not None
    baseline_prediction = db_session.scalars(
        select(MatchPrediction).where(
            MatchPrediction.match_id == match.id,
            MatchPrediction.prediction_run_id == baseline_run.id,
        )
    ).one()

    home = db_session.get(Team, match.home_team_id)
    away = db_session.get(Team, match.away_team_id)
    assert home is not None
    assert away is not None
    standings_as_of = datetime(2026, 6, 10, 12, 30, tzinfo=timezone.utc)
    db_session.add_all(
        [
            StandingSnapshot(
                id="standing_home_already_qualified",
                competition_id=match.competition_id,
                season_id=match.season_id,
                team_id=home.id,
                as_of_date=standings_as_of,
                stage=match.stage,
                round="Matchday 2",
                played=2,
                won=2,
                drawn=0,
                lost=0,
                goals_for=5,
                goals_against=1,
                points=6,
                source="wc26_live_results_rollforward",
                metadata_json={"basis": "test"},
            ),
            StandingSnapshot(
                id="standing_away_must_win",
                competition_id=match.competition_id,
                season_id=match.season_id,
                team_id=away.id,
                as_of_date=standings_as_of,
                stage=match.stage,
                round="Matchday 2",
                played=2,
                won=0,
                drawn=0,
                lost=2,
                goals_for=1,
                goals_against=5,
                points=0,
                source="wc26_live_results_rollforward",
                metadata_json={"basis": "test"},
            ),
        ]
    )
    db_session.commit()

    standings_run = run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 13, tzinfo=timezone.utc),
    )
    standings_prediction = db_session.scalars(
        select(MatchPrediction).where(
            MatchPrediction.match_id == match.id,
            MatchPrediction.prediction_run_id == standings_run.id,
        )
    ).one()
    components = {
        component.component_name: component
        for component in standings_prediction.components
    }

    assert standings_prediction.p_home < baseline_prediction.p_home - 0.005
    assert "tournament_context" in components
    assert components["tournament_context"].details_json["included_in_blender"] is True
    assert components["tournament_context"].details_json["features"]["home_rotation_risk"] == 0.75
    assert components["tournament_context"].details_json["features"]["away_must_win_pressure"] == 1.0


def test_prediction_service_applies_learned_feature_blender_artifact(db_session: Session) -> None:
    seed_demo_data(db_session)
    baseline_run = run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    blender_run_timestamp = datetime(2026, 6, 10, 13, tzinfo=timezone.utc)

    match = db_session.scalars(
        select(Match)
        .where(Match.status == "scheduled")
        .order_by(Match.kickoff_at.asc(), Match.id.asc())
    ).first()
    assert match is not None

    baseline_prediction = db_session.scalar(
        select(MatchPrediction).where(
            MatchPrediction.match_id == match.id,
            MatchPrediction.prediction_run_id == baseline_run.id,
        )
    )
    assert baseline_prediction is not None

    calibration_id = stable_entity_id(
        "calibration",
        "feature_blender_walk_forward_v0",
        "blend_eval_test",
        "1",
        "1",
        readable="blend_eval_test",
    )
    db_session.add(
        CalibrationRun(
            id=calibration_id,
            calibration_version="blend_eval_test",
            started_at=blender_run_timestamp,
            completed_at=blender_run_timestamp,
            status="completed",
            window_size=1,
            min_samples=1,
            sample_count=1,
            warning=None,
            parameters_json={
                "artifact_type": "feature_blender_evaluation",
                "final_model": {
                    "feature_names": [],
                    "means": {},
                    "scales": {},
                    "class_biases": [5.0, -5.0, -5.0],
                    "coefficients": {},
                },
                "promoted_feature_groups": ["rating"],
                "feature_version": TRAINING_FEATURE_VERSION,
            },
        )
    )
    db_session.commit()

    calibrated_run = run_prediction_snapshots(
        db_session,
        predicted_at=blender_run_timestamp,
    )

    calibrated_prediction = db_session.scalar(
        select(MatchPrediction).where(
            MatchPrediction.match_id == match.id,
            MatchPrediction.prediction_run_id == calibrated_run.id,
        )
    )
    assert calibrated_prediction is not None
    assert calibrated_prediction.calibration_version == "blend_eval_test"
    assert calibrated_prediction.is_calibrated is True
    assert calibrated_run.metadata_json["calibration"]["artifact_type"] == "feature_blender_evaluation"
    assert calibrated_prediction.p_home > calibrated_prediction.raw_p_home
    assert (
        calibrated_prediction.p_home
        > max(calibrated_prediction.p_draw, calibrated_prediction.p_away)
    )
    assert (
        calibrated_prediction.raw_p_home == baseline_prediction.raw_p_home
        and calibrated_prediction.raw_p_draw == baseline_prediction.raw_p_draw
        and calibrated_prediction.raw_p_away == baseline_prediction.raw_p_away
    )
