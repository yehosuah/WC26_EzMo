import pytest

from app.predictions.elo import EloModel


def test_neutral_site_elo_does_not_apply_standard_home_advantage() -> None:
    model = EloModel(default_rating=1500.0, home_advantage=80.0)

    neutral = model.predict(
        home_team_id="home",
        away_team_id="away",
        is_neutral_site=True,
    )
    non_neutral = model.predict(
        home_team_id="home",
        away_team_id="away",
        is_neutral_site=False,
    )

    assert neutral.p_home == pytest.approx(neutral.p_away)
    assert neutral.p_draw > 0
    assert non_neutral.p_home > non_neutral.p_away
