from pathlib import Path


def test_celery_app_uses_redis_broker_and_registers_core_tasks() -> None:
    from app.celery_app import celery_app

    assert celery_app.conf.broker_url.startswith("redis://")
    assert celery_app.conf.result_backend.startswith("redis://")
    assert {
        "wc26.seed_worldcup",
        "wc26.sync_source",
        "wc26.sync_fixtures",
        "wc26.sync_results",
        "wc26.sync_lineups",
        "wc26.sync_player_values",
        "wc26.sync_ratings",
        "wc26.run_predictions",
        "wc26.score_predictions",
        "wc26.recalibrate",
    } <= set(celery_app.tasks)
    assert {
        "sync-fixtures-every-6-hours",
        "sync-results-every-5-minutes",
        "sync-lineups-every-10-minutes",
        "seed-worldcup-daily",
        "run-predictions-every-15-minutes",
        "score-predictions-every-10-minutes",
        "recalibrate-hourly",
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
    assert "celery -A app.celery_app.celery_app worker" in compose
    assert "celery -A app.celery_app.celery_app beat" in compose


def test_api_dockerfile_seeds_worldcup_not_demo_data() -> None:
    dockerfile = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text(
        encoding="utf-8"
    )

    assert "COPY data/raw/stage7 ./data/raw/stage7" in dockerfile
    assert "python -m app.bootstrap" in dockerfile
    assert "python -m app.predictions.run_snapshots" not in dockerfile
    assert "python -m app.ingestion.seed_demo" not in dockerfile
