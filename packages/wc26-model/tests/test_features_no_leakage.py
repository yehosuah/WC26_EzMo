from __future__ import annotations

from datetime import datetime, timezone

from wc26.features.lineup import HistoricalAppearance, PlayerProfile, PlayerValueRecord, build_player_candidates
from wc26.features.player_value import latest_player_values

PREDICTION_TIME = datetime(2026, 6, 10, 12, tzinfo=timezone.utc)


def test_stage7_feature_builders_use_only_rows_known_by_prediction_time() -> None:
    player = PlayerProfile(
        player_id="p1",
        team_id="team",
        player_name="Player One",
        primary_position="ST",
        position_group="ST",
    )
    value_rows = [
        PlayerValueRecord("p1", "team", datetime(2026, 6, 1, tzinfo=timezone.utc), 10.0, "EUR", "test"),
        PlayerValueRecord("p1", "team", datetime(2026, 6, 11, tzinfo=timezone.utc), 999.0, "EUR", "test"),
    ]
    appearance_rows = [
        HistoricalAppearance(
            match_id="future",
            team_id="team",
            player_id="p1",
            position_group="ST",
            is_starter=True,
            minutes=90,
            kickoff_at=datetime(2026, 6, 12, tzinfo=timezone.utc),
            as_of_date=datetime(2026, 6, 9, tzinfo=timezone.utc),
        )
    ]

    latest = latest_player_values(
        value_rows,
        team_id="team",
        player_ids=["p1"],
        prediction_time_utc=PREDICTION_TIME,
    )
    candidates = build_player_candidates(
        team_id="team",
        players=[player],
        appearances=appearance_rows,
        player_values=value_rows,
        prediction_time_utc=PREDICTION_TIME,
    )

    assert latest["p1"].market_value == 10.0
    assert candidates[0].minutes_last_5 == 0
    assert candidates[0].started_last_match == 0.0
