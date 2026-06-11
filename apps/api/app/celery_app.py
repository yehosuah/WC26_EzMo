from __future__ import annotations

import os

from celery import Celery


def redis_url() -> str:
    return os.getenv("CELERY_BROKER_URL") or os.getenv("REDIS_URL") or "redis://localhost:6379/0"


broker_url = redis_url()
result_backend = os.getenv("CELERY_RESULT_BACKEND") or broker_url

celery_app = Celery(
    "wc26_api",
    broker=broker_url,
    backend=result_backend,
    include=["app.jobs.tasks"],
)

celery_app.conf.update(
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_time_limit=30 * 60,
    task_soft_time_limit=25 * 60,
    worker_prefetch_multiplier=1,
    beat_schedule={
        "sync-fixtures-every-6-hours": {
            "task": "wc26.sync_fixtures",
            "schedule": 6 * 60 * 60,
        },
        "sync-results-every-5-minutes": {
            "task": "wc26.sync_results",
            "schedule": 5 * 60,
        },
        "sync-lineups-every-10-minutes": {
            "task": "wc26.sync_lineups",
            "schedule": 10 * 60,
        },
        "sync-player-values-daily": {
            "task": "wc26.sync_player_values",
            "schedule": 24 * 60 * 60,
        },
        "sync-ratings-hourly": {
            "task": "wc26.sync_ratings",
            "schedule": 60 * 60,
        },
        "seed-worldcup-daily": {
            "task": "wc26.seed_worldcup",
            "schedule": 24 * 60 * 60,
        },
        "run-predictions-every-15-minutes": {
            "task": "wc26.run_predictions",
            "schedule": 15 * 60,
        },
        "score-predictions-every-10-minutes": {
            "task": "wc26.score_predictions",
            "schedule": 10 * 60,
        },
        "recalibrate-hourly": {
            "task": "wc26.recalibrate",
            "schedule": 60 * 60,
        },
    },
)

# Import task module so unit tests and worker startup see named tasks immediately.
from app.jobs import tasks as _tasks  # noqa: E402,F401
from app.jobs import history as _history  # noqa: E402,F401
