from __future__ import annotations

from datetime import datetime, timezone

import pytest

from wc26.features.player_value import (
    PlayerValueRecord,
    latest_player_values,
    player_quality_score,
)

PREDICTION_TIME = datetime(2026, 6, 10, 12, tzinfo=timezone.utc)


def test_latest_player_values_exclude_future_values() -> None:
    values = [
        PlayerValueRecord(
            player_id="p1",
            team_id="team",
            as_of_date=datetime(2026, 5, 1, tzinfo=timezone.utc),
            market_value=10_000_001.0,
            currency="EUR",
            source="test",
        ),
        PlayerValueRecord(
            player_id="p1",
            team_id="team",
            as_of_date=datetime(2026, 6, 11, tzinfo=timezone.utc),
            market_value=999_000_000.0,
            currency="EUR",
            source="test",
        ),
    ]

    latest = latest_player_values(
        values,
        team_id="team",
        player_ids=["p1"],
        prediction_time_utc=PREDICTION_TIME,
    )

    assert latest["p1"].market_value == pytest.approx(10_000_001.0)


def test_missing_player_values_produce_explicit_missing_snapshot() -> None:
    latest = latest_player_values(
        [],
        team_id="team",
        player_ids=["p1"],
        prediction_time_utc=PREDICTION_TIME,
    )

    assert latest["p1"].market_value is None
    assert latest["p1"].market_value_missing is True


def test_player_quality_score_is_finite_and_uses_available_value() -> None:
    with_value = player_quality_score(
        market_value=10_000_000.0,
        minutes_share=0.75,
        recent_form=0.2,
        position_adjusted_output=0.4,
    )
    missing_value = player_quality_score(
        market_value=None,
        minutes_share=0.75,
        recent_form=0.2,
        position_adjusted_output=0.4,
    )

    assert with_value > missing_value
    assert missing_value > 0.0
