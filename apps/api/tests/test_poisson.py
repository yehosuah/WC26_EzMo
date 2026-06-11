import pytest

from app.predictions.poisson import PoissonScoreModel


def test_poisson_wdl_probabilities_sum_to_one() -> None:
    model = PoissonScoreModel(max_goals=10)

    probabilities = model.probabilities_from_lambdas(1.35, 1.1)

    assert probabilities.p_home + probabilities.p_draw + probabilities.p_away == pytest.approx(1.0)
    assert probabilities.p_home >= 0
    assert probabilities.p_draw >= 0
    assert probabilities.p_away >= 0


def test_poisson_equal_lambdas_are_symmetric_without_home_advantage() -> None:
    model = PoissonScoreModel(max_goals=10)

    probabilities = model.probabilities_from_lambdas(1.2, 1.2)

    assert probabilities.p_home == pytest.approx(probabilities.p_away)


def test_poisson_higher_home_lambda_increases_home_win_probability() -> None:
    model = PoissonScoreModel(max_goals=10)

    even = model.probabilities_from_lambdas(1.2, 1.2)
    home_favored = model.probabilities_from_lambdas(1.8, 0.9)

    assert home_favored.p_home > even.p_home
