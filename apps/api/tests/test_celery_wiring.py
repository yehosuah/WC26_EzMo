from __future__ import annotations

from pathlib import Path


def test_celery_app_uses_redis_broker_and_registers_core_tasks() -> None:
    from app.celery_app import celery_app

    assert celery_app.conf.broker_url.startswith("redis://")
    assert celery_app.conf.result_backend.startswith("redis://")
    assert {
        "wc26.seed_worldcup",
        "wc26.refresh_worldcup_results",
        "wc26.refresh_all_sources",
        "wc26.sync_source",
        "wc26.sync_fixtures",
        "wc26.sync_results",
        "wc26.sync_lineups",
        "wc26.sync_player_values",
        "wc26.sync_ratings",
        "wc26.run_predictions",
        "wc26.score_predictions",
        "wc26.recalibrate",
        "wc26.evaluate_feature_blender",
        "wc26.refresh_public_sources",
        "wc26.refresh_optional_free_sources",
        "wc26.normalize_source_lake",
        "wc26.build_dynamic_ratings",
        "wc26.build_training_dataset",
        "wc26.train_candidate_model",
        "wc26.evaluate_candidate_model",
        "wc26.promote_model",
        "wc26.train_evaluate_promote_model",
        "wc26.run_model_monitoring_checks",
    } <= set(celery_app.tasks)
    assert {
        "sync-fixtures-every-6-hours",
        "refresh-worldcup-results-every-5-minutes",
        "refresh-all-sources-every-6-hours",
        "sync-lineups-every-10-minutes",
        "seed-worldcup-daily",
        "run-predictions-every-15-minutes",
        "score-predictions-every-10-minutes",
        "recalibrate-hourly",
        "refresh-public-sources-every-6-hours",
        "build-dynamic-ratings-hourly",
        "train-evaluate-promote-model-daily",
        "run-model-monitoring-checks-hourly",
    } <= set(celery_app.conf.beat_schedule)


def test_docker_compose_declares_redis_worker_and_beat_services() -> None:
    compose = (Path(__file__).resolve().parents[3] / "docker-compose.yml").read_text(
        encoding="utf-8"
    )

    assert "redis:" in compose
    assert "celery-worker:" in compose
    assert "celery-beat:" in compose
    assert "redis://redis:6379/0" in compose
    assert "WC26_WORLDCUP_RAW_PATH" in compose
    assert "WC26_STAGE7_RAW_ROOT" in compose
    assert "source: stage7_raw_data" in compose
    assert "target: /app/data/raw/stage7" in compose
    assert "source: source_cache_data" in compose
    assert "target: /app/data/raw/sources" in compose
    assert "source: model_artifacts" in compose
    assert "target: /app/model_artifacts" in compose
    assert "WC26_SOURCE_CACHE_ROOT: /app/data/raw/sources" in compose
    assert "WC26_MODEL_ARTIFACT_ROOT: /app/model_artifacts" in compose
    assert "WC26_BOOTSTRAP_ON_STARTUP: \"false\"" in compose
    assert "WC26_ENABLE_FRAGILE_SOURCES: \"false\"" in compose
    assert "FOOTBALL_DATA_API_TOKEN: ${FOOTBALL_DATA_API_TOKEN:-}" in compose
    assert "API_FOOTBALL_KEY: ${API_FOOTBALL_KEY:-}" in compose
    assert "KAGGLE_USERNAME: ${KAGGLE_USERNAME:-}" in compose
    assert "KAGGLE_KEY: ${KAGGLE_KEY:-}" in compose
    assert "nocopy: true" in compose
    assert "/app/apps/api/scripts/seed_stage7_raw.sh" in compose
    assert "celery -A app.celery_app.celery_app worker" in compose
    assert "celery -A app.celery_app.celery_app beat" in compose


def test_api_dockerfile_seeds_worldcup_not_demo_data() -> None:
    dockerfile = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text(
        encoding="utf-8"
    )

    assert "COPY data/raw/stage7 ./data/raw/stage7" in dockerfile
    assert "COPY data/raw/stage7 ./data_seed/raw/stage7" in dockerfile
    assert "seed_stage7_raw.sh" in dockerfile
    assert "WC26_BOOTSTRAP_ON_STARTUP" not in dockerfile
    assert "python -m app.bootstrap" not in dockerfile
    assert "uvicorn app.main:app" in dockerfile
    assert "python -m app.predictions.run_snapshots" not in dockerfile
    assert "python -m app.ingestion.seed_demo" not in dockerfile


def test_train_evaluate_promote_pipeline_orders_lifecycle_steps(monkeypatch) -> None:
    from app.jobs import tasks

    calls: list[object] = []

    class DummyTrainResult:
        status = "completed"
        candidate_version = "blender_v2_20260612_120000"
        calibration_run_id = "calibration_1"
        sample_count = 900
        warning = None
        model_key = "blender_v2"
        lightgbm_model_version = candidate_version
        calibration_artifact_version = candidate_version
        artifact_count = 5

    class DummyEvaluateResult:
        status = "completed"
        candidate_version = DummyTrainResult.candidate_version
        metric_count = 3
        warning = None
        gate_results = {"passed": True}

    class DummyPromoteResult:
        status = "completed"
        candidate_version = DummyTrainResult.candidate_version
        warning = None
        promoted_artifact_ids = ["artifact_1", "artifact_2"]

    class DummyPredictionRun:
        id = "run_after_promotion"
        model_version = DummyTrainResult.candidate_version
        feature_version = "stage5_chemistry_matchup_v0"
        calibration_version = DummyTrainResult.candidate_version
        metadata_json = {"matches_predicted": 104}
        completed_at = None

    class DummySession:
        def __enter__(self):
            calls.append("session")
            return self

        def __exit__(self, exc_type, exc, traceback):
            return None

    def fake_train(db: object, limit: int | None = None) -> DummyTrainResult:
        calls.append(("train", limit))
        return DummyTrainResult()

    def fake_evaluate(db: object, candidate_version: str | None = None) -> DummyEvaluateResult:
        calls.append(("evaluate", candidate_version))
        return DummyEvaluateResult()

    def fake_promote(db: object, candidate_version: str | None = None) -> DummyPromoteResult:
        calls.append(("promote", candidate_version))
        return DummyPromoteResult()

    def fake_tournament_state(db: object) -> object:
        calls.append("tournament_state")
        return object()

    def fake_predictions(db: object) -> DummyPredictionRun:
        calls.append("predictions")
        return DummyPredictionRun()

    monkeypatch.setattr(tasks, "SessionLocal", lambda: DummySession())
    monkeypatch.setattr(tasks, "train_candidate_model", fake_train)
    monkeypatch.setattr(tasks, "evaluate_candidate_model", fake_evaluate)
    monkeypatch.setattr(tasks, "promote_candidate_model", fake_promote)
    monkeypatch.setattr(tasks, "refresh_live_tournament_state", fake_tournament_state)
    monkeypatch.setattr(tasks, "run_prediction_snapshots", fake_predictions)

    result = tasks.train_evaluate_promote_model_task.run(limit=250)

    assert calls == [
        "session",
        "tournament_state",
        ("train", 250),
        ("evaluate", "blender_v2_20260612_120000"),
        ("promote", "blender_v2_20260612_120000"),
        "tournament_state",
        "predictions",
    ]
    assert result["status"] == "completed"
    assert result["candidate_version"] == "blender_v2_20260612_120000"
    assert result["promotion"]["status"] == "completed"
    assert result["prediction_run_id"] == "run_after_promotion"


def test_run_predictions_task_refreshes_standings_before_prediction(monkeypatch) -> None:
    from app.jobs import tasks

    calls: list[object] = []

    class DummyPredictionRun:
        id = "run_latest"
        model_version = "blender_v2_latest"
        feature_version = "stage5_chemistry_matchup_v0"
        calibration_version = "cal_latest"
        metadata_json = {"matches_predicted": 104}
        completed_at = None
        status = "completed"

    class DummyTournamentStateSummary:
        competitions_processed = 1
        completed_matches_used = 4
        standings_snapshots_written = 8

    class DummySession:
        def __enter__(self):
            calls.append("session")
            return self

        def __exit__(self, exc_type, exc, traceback):
            return None

    def fake_tournament_state(db: object) -> DummyTournamentStateSummary:
        calls.append("tournament_state")
        return DummyTournamentStateSummary()

    def fake_predictions(db: object) -> DummyPredictionRun:
        calls.append("predictions")
        return DummyPredictionRun()

    monkeypatch.setattr(tasks, "SessionLocal", lambda: DummySession())
    monkeypatch.setattr(tasks, "refresh_live_tournament_state", fake_tournament_state)
    monkeypatch.setattr(tasks, "run_prediction_snapshots", fake_predictions)

    result = tasks.run_predictions_task.run()

    assert calls == ["session", "tournament_state", "predictions"]
    assert result["matches_predicted"] == 104
    assert result["tournament_state"]["standings_snapshots_written"] == 8


def test_recalibrate_task_refreshes_standings_before_fit(monkeypatch) -> None:
    from app.jobs import tasks

    calls: list[object] = []

    class DummyRecalibrationResult:
        calibration_run_id = "calibration_latest"
        calibration_version = "cal_20260612_120000"
        sample_count = 18
        is_trained = True
        warning = None

    class DummyTournamentStateSummary:
        competitions_processed = 1
        completed_matches_used = 4
        standings_snapshots_written = 8

    class DummySession:
        def __enter__(self):
            calls.append("session")
            return self

        def __exit__(self, exc_type, exc, traceback):
            return None

    def fake_tournament_state(db: object) -> DummyTournamentStateSummary:
        calls.append("tournament_state")
        return DummyTournamentStateSummary()

    def fake_recalibrate(db: object) -> DummyRecalibrationResult:
        calls.append("recalibrate")
        return DummyRecalibrationResult()

    monkeypatch.setattr(tasks, "SessionLocal", lambda: DummySession())
    monkeypatch.setattr(tasks, "refresh_live_tournament_state", fake_tournament_state)
    monkeypatch.setattr(tasks, "fit_rolling_calibrator", fake_recalibrate)

    result = tasks.recalibrate_task.run()

    assert calls == ["session", "tournament_state", "recalibrate"]
    assert result["calibration_sample_count"] == 18
    assert result["tournament_state"]["standings_snapshots_written"] == 8


def test_refresh_worldcup_results_fetches_before_syncing(monkeypatch) -> None:
    from app.jobs import tasks

    calls: list[object] = []

    class DummyScoreSummary:
        scored_predictions = 2
        metric_rows = 1

    class DummyPredictionRun:
        id = "run_latest"
        metadata_json = {"matches_predicted": 104}

    class DummyRecalibrationResult:
        calibration_run_id = "calibration_latest"
        calibration_version = "cal_20260612_120000"
        sample_count = 18
        is_trained = True
        warning = None

    class DummyTournamentStateSummary:
        competitions_processed = 1
        completed_matches_used = 12
        standings_snapshots_written = 24

    def fake_refresh(source: str, *, force: bool) -> dict[str, int]:
        calls.append(("refresh", source, force))
        return {"worldcup": 5}

    def fake_sync(source_key: str) -> dict[str, object]:
        calls.append(("sync", source_key))
        return {"status": "success", "source_key": source_key}

    class DummySession:
        def __enter__(self):
            calls.append("session")
            return self

        def __exit__(self, exc_type, exc, traceback):
            return None

    monkeypatch.setattr(tasks, "refresh_stage7_sources", fake_refresh)
    monkeypatch.setattr(tasks, "_sync_source", fake_sync)
    monkeypatch.setattr(tasks, "SessionLocal", lambda: DummySession())

    def fake_score(db: object) -> DummyScoreSummary:
        calls.append("score")
        return DummyScoreSummary()

    def fake_tournament_state(db: object) -> DummyTournamentStateSummary:
        calls.append("tournament_state")
        return DummyTournamentStateSummary()

    def fake_recalibrate(db: object) -> DummyRecalibrationResult:
        calls.append("recalibrate")
        return DummyRecalibrationResult()

    def fake_predictions(db: object) -> DummyPredictionRun:
        calls.append("predictions")
        return DummyPredictionRun()

    monkeypatch.setattr(tasks, "score_completed_predictions", fake_score)
    monkeypatch.setattr(tasks, "refresh_live_tournament_state", fake_tournament_state, raising=False)
    monkeypatch.setattr(tasks, "fit_rolling_calibrator", fake_recalibrate)
    monkeypatch.setattr(tasks, "run_prediction_snapshots", fake_predictions)

    result = tasks.refresh_worldcup_results_task.run()

    assert calls == [
        ("refresh", "worldcup", True),
        ("sync", "result_sync"),
        "session",
        "tournament_state",
        "score",
        "recalibrate",
        "predictions",
    ]
    assert result["source_counts"] == {"worldcup": 5}
    assert result["result_sync"]["source_key"] == "result_sync"
    assert result["scored_predictions"] == 2
    assert result["standings_snapshots_written"] == 24
    assert result["calibration_version"] == "cal_20260612_120000"
    assert result["calibration_sample_count"] == 18
    assert result["matches_predicted"] == 104


def test_sync_results_task_fetches_latest_worldcup_scores_before_syncing(monkeypatch) -> None:
    from app.jobs import tasks

    calls: list[object] = []

    def fake_refresh(source: str, *, force: bool) -> dict[str, int]:
        calls.append(("refresh", source, force))
        return {"espn_worldcup_results": 12}

    def fake_sync(source_key: str) -> dict[str, object]:
        calls.append(("sync", source_key))
        return {
            "status": "success",
            "source_key": source_key,
            "records_updated": 12,
        }

    monkeypatch.setattr(tasks, "refresh_stage7_sources", fake_refresh)
    monkeypatch.setattr(tasks, "_sync_source", fake_sync)

    result = tasks.sync_results_task.run()

    assert calls == [
        ("refresh", "worldcup", True),
        ("sync", "result_sync"),
    ]
    assert result["status"] == "success"
    assert result["source_key"] == "result_sync"
    assert result["source_counts"] == {"espn_worldcup_results": 12}
