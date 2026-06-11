from __future__ import annotations

from dataclasses import dataclass, field
from math import exp, factorial, sqrt
from typing import Iterable

from app.models import Match
from app.predictions.probabilities import WdlProbabilities, normalize_probability_triplet


@dataclass
class TeamGoalStats:
    goals_for: float = 0.0
    goals_against: float = 0.0
    matches: int = 0


@dataclass
class PoissonScoreModel:
    max_goals: int = 10
    default_goal_rate: float = 1.25
    prior_matches: float = 4.0
    home_goal_multiplier: float = 1.08
    team_stats: dict[str, TeamGoalStats] = field(default_factory=dict)
    global_goal_rate: float = 1.25

    def fit(self, matches: Iterable[Match]) -> None:
        total_goals = 0
        total_team_matches = 0
        stats: dict[str, TeamGoalStats] = {}

        for match in matches:
            if match.home_score_ft is None or match.away_score_ft is None:
                continue
            home_stats = stats.setdefault(match.home_team_id, TeamGoalStats())
            away_stats = stats.setdefault(match.away_team_id, TeamGoalStats())
            home_stats.goals_for += match.home_score_ft
            home_stats.goals_against += match.away_score_ft
            home_stats.matches += 1
            away_stats.goals_for += match.away_score_ft
            away_stats.goals_against += match.home_score_ft
            away_stats.matches += 1
            total_goals += match.home_score_ft + match.away_score_ft
            total_team_matches += 2

        self.team_stats = stats
        self.global_goal_rate = (
            total_goals / total_team_matches if total_team_matches else self.default_goal_rate
        )

    def predict(
        self,
        *,
        home_team_id: str,
        away_team_id: str,
        is_neutral_site: bool,
    ) -> tuple[WdlProbabilities, dict[str, float]]:
        lambda_home = self.lambda_for(
            attacking_team_id=home_team_id,
            defending_team_id=away_team_id,
        )
        lambda_away = self.lambda_for(
            attacking_team_id=away_team_id,
            defending_team_id=home_team_id,
        )
        if not is_neutral_site:
            lambda_home *= self.home_goal_multiplier
            lambda_away /= sqrt(self.home_goal_multiplier)

        lambda_home = self.clamp_lambda(lambda_home)
        lambda_away = self.clamp_lambda(lambda_away)
        return self.probabilities_from_lambdas(lambda_home, lambda_away), {
            "lambda_home": lambda_home,
            "lambda_away": lambda_away,
            "global_goal_rate": self.global_goal_rate,
        }

    def lambda_for(self, *, attacking_team_id: str, defending_team_id: str) -> float:
        attack = self.attack_rate(attacking_team_id)
        defense = self.defense_allowed_rate(defending_team_id)
        if self.global_goal_rate <= 0:
            return self.default_goal_rate
        return attack * defense / self.global_goal_rate

    def attack_rate(self, team_id: str) -> float:
        stats = self.team_stats.get(team_id, TeamGoalStats())
        return (
            stats.goals_for + self.prior_matches * self.global_goal_rate
        ) / (stats.matches + self.prior_matches)

    def defense_allowed_rate(self, team_id: str) -> float:
        stats = self.team_stats.get(team_id, TeamGoalStats())
        return (
            stats.goals_against + self.prior_matches * self.global_goal_rate
        ) / (stats.matches + self.prior_matches)

    def probabilities_from_lambdas(self, lambda_home: float, lambda_away: float) -> WdlProbabilities:
        lambda_home = self.clamp_lambda(lambda_home)
        lambda_away = self.clamp_lambda(lambda_away)
        home_pmf = self.poisson_pmf(lambda_home)
        away_pmf = self.poisson_pmf(lambda_away)
        p_home = 0.0
        p_draw = 0.0
        p_away = 0.0

        for home_goals, home_probability in enumerate(home_pmf):
            for away_goals, away_probability in enumerate(away_pmf):
                score_probability = home_probability * away_probability
                if home_goals > away_goals:
                    p_home += score_probability
                elif home_goals == away_goals:
                    p_draw += score_probability
                else:
                    p_away += score_probability

        return normalize_probability_triplet(p_home, p_draw, p_away)

    def poisson_pmf(self, goal_rate: float) -> list[float]:
        return [
            exp(-goal_rate) * goal_rate**goals / factorial(goals)
            for goals in range(self.max_goals + 1)
        ]

    @staticmethod
    def clamp_lambda(value: float) -> float:
        return min(6.0, max(0.05, value))
