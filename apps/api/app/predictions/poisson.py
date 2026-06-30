from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from math import exp, factorial, isfinite, log, sqrt
from typing import Iterable

from app.models import Match
from app.predictions.draw_calibration import (
    DrawCalibrationDiagnostics,
    DrawCalibrationSample,
    build_draw_calibration_diagnostics,
    draw_log_loss,
)
from app.predictions.probabilities import WdlProbabilities, normalize_probability_triplet


@dataclass
class TeamGoalStats:
    goals_for: float = 0.0
    goals_against: float = 0.0
    matches: float = 0.0


@dataclass
class PoissonScoreModel:
    max_goals: int = 10
    default_goal_rate: float = 1.25
    prior_matches: float = 4.0
    home_goal_multiplier: float = 1.08
    time_decay_half_life_days: float | None = 365.0
    rho: float = 0.0
    min_rho: float = -0.30
    max_rho: float = 0.30
    team_stats: dict[str, TeamGoalStats] = field(default_factory=dict)
    global_goal_rate: float = 1.25
    draw_calibration: DrawCalibrationDiagnostics = field(
        default_factory=DrawCalibrationDiagnostics
    )

    def fit(self, matches: Iterable[Match], *, as_of: datetime | None = None) -> None:
        completed_matches = [
            match
            for match in matches
            if match.home_score_ft is not None and match.away_score_ft is not None
        ]
        if as_of is None and completed_matches:
            as_of = max(self.ensure_utc(match.kickoff_at) for match in completed_matches)
        as_of = self.ensure_utc(as_of or datetime.now(timezone.utc))
        total_goals = 0.0
        total_team_matches = 0.0
        stats: dict[str, TeamGoalStats] = {}

        for match in completed_matches:
            weight = self.match_weight(match, as_of=as_of)
            home_stats = stats.setdefault(match.home_team_id, TeamGoalStats())
            away_stats = stats.setdefault(match.away_team_id, TeamGoalStats())
            home_stats.goals_for += match.home_score_ft * weight
            home_stats.goals_against += match.away_score_ft * weight
            home_stats.matches += weight
            away_stats.goals_for += match.away_score_ft * weight
            away_stats.goals_against += match.home_score_ft * weight
            away_stats.matches += weight
            total_goals += (match.home_score_ft + match.away_score_ft) * weight
            total_team_matches += 2.0 * weight

        self.team_stats = stats
        self.global_goal_rate = (
            total_goals / total_team_matches if total_team_matches else self.default_goal_rate
        )
        self.rho = self.estimate_rho(completed_matches, as_of=as_of)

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
        matrix = self.score_matrix_from_lambdas(lambda_home, lambda_away)
        return self.probabilities_from_lambdas(lambda_home, lambda_away), {
            "lambda_home": lambda_home,
            "lambda_away": lambda_away,
            "global_goal_rate": self.global_goal_rate,
            "rho": self.rho,
            "time_decay_half_life_days": self.time_decay_half_life_days,
            "max_goals": self.max_goals,
            "draw_calibration": self.draw_calibration.as_dict(),
            "score_matrix": matrix,
            "top_scorelines": self.top_scorelines(matrix),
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

    def probabilities_from_lambdas(
        self,
        lambda_home: float,
        lambda_away: float,
        *,
        rho: float | None = None,
    ) -> WdlProbabilities:
        lambda_home = self.clamp_lambda(lambda_home)
        lambda_away = self.clamp_lambda(lambda_away)
        matrix = self.score_matrix_from_lambdas(lambda_home, lambda_away, rho=rho)
        p_home = 0.0
        p_draw = 0.0
        p_away = 0.0

        for home_goals, row in enumerate(matrix):
            for away_goals, score_probability in enumerate(row):
                if home_goals > away_goals:
                    p_home += score_probability
                elif home_goals == away_goals:
                    p_draw += score_probability
                else:
                    p_away += score_probability

        return normalize_probability_triplet(p_home, p_draw, p_away)

    def score_matrix_from_lambdas(
        self,
        lambda_home: float,
        lambda_away: float,
        *,
        rho: float | None = None,
    ) -> list[list[float]]:
        lambda_home = self.clamp_lambda(lambda_home)
        lambda_away = self.clamp_lambda(lambda_away)
        home_pmf = self.poisson_pmf(lambda_home)
        away_pmf = self.poisson_pmf(lambda_away)
        matrix = [
            [
                home_probability
                * away_probability
                * self.dixon_coles_adjustment(
                    home_goals,
                    away_goals,
                    lambda_home=lambda_home,
                    lambda_away=lambda_away,
                    rho=rho,
                )
                for away_goals, away_probability in enumerate(away_pmf)
            ]
            for home_goals, home_probability in enumerate(home_pmf)
        ]
        total = sum(sum(row) for row in matrix)
        if total <= 0:
            return [
                [home_probability * away_probability for away_probability in away_pmf]
                for home_probability in home_pmf
            ]
        return [[value / total for value in row] for row in matrix]

    def estimate_rho(self, matches: list[Match], *, as_of: datetime) -> float:
        if not matches:
            self.draw_calibration = build_draw_calibration_diagnostics(
                [],
                baseline_draw_log_loss=0.0,
                selected_rho=0.0,
            )
            return 0.0
        candidates = self.rho_candidates()
        scored: list[tuple[float, float, float, list[DrawCalibrationSample]]] = []
        for rho in candidates:
            likelihood = 0.0
            for match in matches:
                if match.home_score_ft is None or match.away_score_ft is None:
                    continue
                lambda_home, lambda_away = self.lambdas_for_match(match)
                adjustment = self.dixon_coles_adjustment(
                    match.home_score_ft,
                    match.away_score_ft,
                    lambda_home=lambda_home,
                    lambda_away=lambda_away,
                    rho=rho,
                )
                if adjustment <= 0:
                    likelihood = float("-inf")
                    break
                probability = (
                    self.poisson_probability(match.home_score_ft, lambda_home)
                    * self.poisson_probability(match.away_score_ft, lambda_away)
                    * adjustment
                )
                likelihood += self.match_weight(match, as_of=as_of) * log(max(1e-12, probability))
            samples = self.draw_calibration_samples_for_matches(
                matches,
                as_of=as_of,
                rho=rho,
            )
            scored.append((likelihood, rho, draw_log_loss(samples), samples))
        baseline = min(scored, key=lambda item: abs(item[1]))
        baseline_draw_loss = baseline[2]
        eligible = [
            item
            for item in scored
            if isfinite(item[0]) and item[2] <= baseline_draw_loss + 1e-12
        ]
        best = max(
            eligible or [baseline],
            key=lambda item: (item[0], -abs(item[1])),
        )
        best_likelihood, best_rho, _best_draw_loss, best_samples = best
        if not isfinite(best_likelihood):
            best_rho = 0.0
            best_samples = baseline[3]
        self.draw_calibration = build_draw_calibration_diagnostics(
            best_samples,
            baseline_draw_log_loss=baseline_draw_loss,
            selected_rho=best_rho,
        )
        return best_rho

    def rho_candidates(self) -> list[float]:
        min_rho = min(self.min_rho, self.max_rho)
        max_rho = max(self.min_rho, self.max_rho)
        count = int((max_rho - min_rho) / 0.01)
        candidates = {
            round(min_rho + index * 0.01, 2)
            for index in range(count + 1)
        }
        candidates.update({round(min_rho, 2), 0.0, round(max_rho, 2)})
        return sorted(
            rho for rho in candidates if min_rho <= rho <= max_rho
        )

    def draw_calibration_samples_for_matches(
        self,
        matches: list[Match],
        *,
        as_of: datetime,
        rho: float,
    ) -> list[DrawCalibrationSample]:
        samples: list[DrawCalibrationSample] = []
        for match in matches:
            if match.home_score_ft is None or match.away_score_ft is None:
                continue
            lambda_home, lambda_away = self.lambdas_for_match(match)
            samples.append(
                DrawCalibrationSample(
                    probabilities=self.probabilities_from_lambdas(
                        lambda_home,
                        lambda_away,
                        rho=rho,
                    ),
                    result_wdl=self.result_wdl(match),
                    weight=self.match_weight(match, as_of=as_of),
                )
            )
        return samples

    def lambdas_for_match(self, match: Match) -> tuple[float, float]:
        lambda_home = self.lambda_for(
            attacking_team_id=match.home_team_id,
            defending_team_id=match.away_team_id,
        )
        lambda_away = self.lambda_for(
            attacking_team_id=match.away_team_id,
            defending_team_id=match.home_team_id,
        )
        if not match.is_neutral_site:
            lambda_home *= self.home_goal_multiplier
            lambda_away /= sqrt(self.home_goal_multiplier)
        return self.clamp_lambda(lambda_home), self.clamp_lambda(lambda_away)

    @staticmethod
    def result_wdl(match: Match) -> str:
        if match.home_score_ft is None or match.away_score_ft is None:
            return "D"
        if match.home_score_ft > match.away_score_ft:
            return "H"
        if match.away_score_ft > match.home_score_ft:
            return "A"
        return "D"

    def dixon_coles_adjustment(
        self,
        home_goals: int,
        away_goals: int,
        *,
        lambda_home: float,
        lambda_away: float,
        rho: float | None = None,
    ) -> float:
        rho = self.rho if rho is None else rho
        if home_goals == 0 and away_goals == 0:
            return max(1e-6, 1.0 - lambda_home * lambda_away * rho)
        if home_goals == 0 and away_goals == 1:
            return max(1e-6, 1.0 + lambda_home * rho)
        if home_goals == 1 and away_goals == 0:
            return max(1e-6, 1.0 + lambda_away * rho)
        if home_goals == 1 and away_goals == 1:
            return max(1e-6, 1.0 - rho)
        return 1.0

    def top_scorelines(
        self,
        matrix: list[list[float]],
        *,
        limit: int = 5,
    ) -> list[dict[str, float | int | str]]:
        rows: list[dict[str, float | int | str]] = []
        for home_goals, row in enumerate(matrix):
            for away_goals, probability in enumerate(row):
                rows.append(
                    {
                        "home_goals": home_goals,
                        "away_goals": away_goals,
                        "scoreline": f"{home_goals}-{away_goals}",
                        "probability": probability,
                    }
                )
        rows.sort(key=lambda item: (-float(item["probability"]), str(item["scoreline"])))
        return rows[:limit]

    def poisson_pmf(self, goal_rate: float) -> list[float]:
        return [
            self.poisson_probability(goals, goal_rate)
            for goals in range(self.max_goals + 1)
        ]

    @staticmethod
    def poisson_probability(goals: int, goal_rate: float) -> float:
        return exp(-goal_rate) * goal_rate**goals / factorial(goals)

    def match_weight(self, match: Match, *, as_of: datetime) -> float:
        half_life = self.time_decay_half_life_days
        if half_life is None or half_life <= 0:
            return 1.0
        age_days = max(0.0, (self.ensure_utc(as_of) - self.ensure_utc(match.kickoff_at)).total_seconds() / 86400.0)
        return exp(-log(2.0) * age_days / half_life)

    @staticmethod
    def ensure_utc(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @staticmethod
    def clamp_lambda(value: float) -> float:
        return min(6.0, max(0.05, value))
