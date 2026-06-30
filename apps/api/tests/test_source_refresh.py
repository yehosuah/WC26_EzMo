import json
import os
import time

import pytest

from app.ingestion import source_refresh


class JsonResponse:
    def __init__(self, payload: dict[str, object]) -> None:
        self.payload = payload

    def __enter__(self) -> "JsonResponse":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def read(self) -> bytes:
        return json.dumps(self.payload).encode("utf-8")


def test_fetch_json_retries_with_backoff_before_success() -> None:
    attempts = []
    sleeps: list[float] = []

    def opener(request, timeout: int):
        attempts.append((request.full_url, timeout))
        if len(attempts) < 3:
            raise TimeoutError("temporary ESPN outage")
        return JsonResponse({"ok": True})

    payload = source_refresh.fetch_json(
        "https://example.test/scoreboard",
        attempts=3,
        base_delay_seconds=0.25,
        opener=opener,
        sleep=sleeps.append,
    )

    assert payload == {"ok": True}
    assert attempts == [
        ("https://example.test/scoreboard", 30),
        ("https://example.test/scoreboard", 30),
        ("https://example.test/scoreboard", 30),
    ]
    assert sleeps == [0.25, 0.5]


def test_fetch_json_raises_last_error_after_retry_budget() -> None:
    attempts = 0
    sleeps: list[float] = []

    def opener(request, timeout: int):
        nonlocal attempts
        attempts += 1
        raise TimeoutError(f"temporary ESPN outage {attempts}")

    with pytest.raises(TimeoutError, match="outage 2"):
        source_refresh.fetch_json(
            "https://example.test/scoreboard",
            attempts=2,
            base_delay_seconds=0.1,
            opener=opener,
            sleep=sleeps.append,
        )

    assert attempts == 2
    assert sleeps == [0.1]


def test_merge_espn_worldcup_results_updates_completed_scores(tmp_path, monkeypatch) -> None:
    raw_path = tmp_path / "worldcup_2026.json"
    raw_path.write_text(
        json.dumps(
            {
                "name": "World Cup 2026",
                "matches": [
                    {
                        "date": "2026-06-11",
                        "team1": "Mexico",
                        "team2": "South Africa",
                    },
                    {
                        "date": "2026-06-11",
                        "team1": "South Korea",
                        "team2": "Czech Republic",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        source_refresh,
        "fetch_espn_worldcup_results",
        lambda: [
            {
                "home_team": "Mexico",
                "away_team": "South Africa",
                "home_score": 2,
                "away_score": 0,
            },
            {
                "home_team": "South Korea",
                "away_team": "Czechia",
                "home_score": 2,
                "away_score": 1,
            },
        ],
    )

    updates = source_refresh.merge_espn_worldcup_results(raw_path)

    document = json.loads(raw_path.read_text(encoding="utf-8"))
    assert updates == 2
    assert document["matches"][0]["score"] == [2, 0]
    assert document["matches"][0]["score_source"] == "espn_scoreboard"
    assert document["matches"][1]["score"] == [2, 1]


def test_merge_espn_worldcup_results_reverses_scores_when_raw_order_differs(
    tmp_path,
    monkeypatch,
) -> None:
    raw_path = tmp_path / "worldcup_2026.json"
    raw_path.write_text(
        json.dumps(
            {
                "name": "World Cup 2026",
                "matches": [
                    {
                        "date": "2026-06-11",
                        "team1": "South Africa",
                        "team2": "Mexico",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        source_refresh,
        "fetch_espn_worldcup_results",
        lambda: [
            {
                "home_team": "Mexico",
                "away_team": "South Africa",
                "home_score": 2,
                "away_score": 0,
            },
        ],
    )

    updates = source_refresh.merge_espn_worldcup_results(raw_path)

    document = json.loads(raw_path.read_text(encoding="utf-8"))
    assert updates == 1
    assert document["matches"][0]["score"] == [0, 2]


def test_source_refresh_lock_recovers_empty_stale_lock_dir(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("WC26_STAGE7_RAW_ROOT", str(tmp_path))
    lock_dir = tmp_path / ".refresh.lock"
    lock_dir.mkdir()
    stale_timestamp = time.time() - 3_600
    os.utime(lock_dir, (stale_timestamp, stale_timestamp))

    with source_refresh.source_refresh_lock(
        timeout_seconds=0.01,
        stale_after_seconds=60,
    ):
        assert lock_dir.exists()

    assert not lock_dir.exists()


def test_source_refresh_lock_times_out_when_existing_lock_is_fresh(
    tmp_path,
    monkeypatch,
) -> None:
    monkeypatch.setenv("WC26_STAGE7_RAW_ROOT", str(tmp_path))
    (tmp_path / ".refresh.lock").mkdir()

    with pytest.raises(TimeoutError):
        with source_refresh.source_refresh_lock(
            timeout_seconds=0.01,
            stale_after_seconds=60,
        ):
            raise AssertionError("fresh lock should not be acquired")
