from __future__ import annotations

from dataclasses import dataclass, field

from app.predictions.probabilities import WdlProbabilities, normalize_probability_triplet


@dataclass
class EloModel:
    default_rating: float = 1500.0
    home_advantage: float = 65.0
    scale: float = 400.0
    k_factor: float = 24.0
    ratings: dict[str, float] = field(default_factory=dict)

    def rating_for(self, team_id: str) -> float:
        return self.ratings.get(team_id, self.default_rating)

    def effective_home_advantage(self, *, is_neutral_site: bool) -> float:
        return 0.0 if is_neutral_site else self.home_advantage

    def predict(
        self,
        *,
        home_team_id: str,
        away_team_id: str,
        is_neutral_site: bool,
    ) -> WdlProbabilities:
        elo_diff = self.adjusted_elo_diff(
            home_team_id=home_team_id,
            away_team_id=away_team_id,
            is_neutral_site=is_neutral_site,
        )
        expected_home = 1.0 / (1.0 + 10.0 ** (-elo_diff / self.scale))
        draw_probability = max(0.18, 0.29 - min(abs(elo_diff), 300.0) / 300.0 * 0.08)
        decisive_probability = 1.0 - draw_probability
        return normalize_probability_triplet(
            decisive_probability * expected_home,
            draw_probability,
            decisive_probability * (1.0 - expected_home),
        )

    def adjusted_elo_diff(
        self,
        *,
        home_team_id: str,
        away_team_id: str,
        is_neutral_site: bool,
    ) -> float:
        return (
            self.rating_for(home_team_id)
            - self.rating_for(away_team_id)
            + self.effective_home_advantage(is_neutral_site=is_neutral_site)
        )

    def update_from_result(
        self,
        *,
        home_team_id: str,
        away_team_id: str,
        target_wdl: str,
        is_neutral_site: bool,
    ) -> None:
        probabilities = self.predict(
            home_team_id=home_team_id,
            away_team_id=away_team_id,
            is_neutral_site=is_neutral_site,
        )
        expected_home_points = probabilities.p_home + 0.5 * probabilities.p_draw
        actual_home_points = {"H": 1.0, "D": 0.5, "A": 0.0}[target_wdl]
        delta = self.k_factor * (actual_home_points - expected_home_points)
        self.ratings[home_team_id] = self.rating_for(home_team_id) + delta
        self.ratings[away_team_id] = self.rating_for(away_team_id) - delta
