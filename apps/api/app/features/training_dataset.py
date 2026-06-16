from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from math import asin, cos, radians, sin, sqrt
from statistics import mean

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.features.chemistry_matchup import STAGE5_FEATURE_VERSION, build_stage5_match_features
from app.features.lineups import build_match_lineup_snapshot
from app.models import ExternalConsensusSnapshot, Match, StandingSnapshot, TeamMatchStat, TeamRating

TRAINING_FEATURE_VERSION = "training_dataset_v0"
RECENT_TEAM_STAT_WINDOW = 5
HOST_COUNTRY_CODES = {"CAN", "MEX", "USA"}
TRAINING_FEATURE_NAMES: tuple[str, ...] = (
    "home_rating_value",
    "away_rating_value",
    "elo_rating_diff",
    "team_rating_prior_diff",
    "home_rating_uncertainty",
    "away_rating_uncertainty",
    "team_rating_uncertainty_diff",
    "has_team_rating_prior",
    "home_team_rating_age_days",
    "away_team_rating_age_days",
    "team_rating_age_days_diff",
    "home_recent_match_count",
    "away_recent_match_count",
    "has_recent_team_stats_home",
    "has_recent_team_stats_away",
    "home_team_stats_freshness_days",
    "away_team_stats_freshness_days",
    "team_stats_freshness_days_diff",
    "team_match_stat_source_count",
    "home_recent_xg_for",
    "away_recent_xg_for",
    "recent_xg_diff",
    "home_recent_xg_against",
    "away_recent_xg_against",
    "recent_xg_against_diff",
    "home_recent_shots_for",
    "away_recent_shots_for",
    "recent_shots_for_diff",
    "home_recent_set_piece_xg",
    "away_recent_set_piece_xg",
    "recent_set_piece_xg_diff",
    "home_recent_pressing_proxy",
    "away_recent_pressing_proxy",
    "recent_pressing_proxy_diff",
    "xi_value_diff",
    "attack_value_vs_defense_diff",
    "midfield_value_diff",
    "gk_value_diff",
    "lineup_certainty_diff",
    "lineup_chemistry_diff",
    "central_spine_continuity_diff",
    "defensive_chemistry_diff",
    "midfield_chemistry_diff",
    "attacking_chemistry_diff",
    "formation_stability_diff",
    "zone_matchup_diff",
    "style_matchup_diff",
    "chemistry_matchup_diff",
    "set_piece_matchup",
    "transition_matchup",
    "home_rest_days",
    "away_rest_days",
    "rest_days_diff",
    "is_neutral_site",
    "venue_type_host_country_neutral",
    "home_venue_country_match",
    "away_venue_country_match",
    "home_standings_points_per_match",
    "away_standings_points_per_match",
    "standings_points_per_match_diff",
    "home_standings_goal_diff_per_match",
    "away_standings_goal_diff_per_match",
    "consensus_p_home",
    "consensus_p_draw",
    "consensus_p_away",
    "consensus_entropy",
    "has_external_consensus",
    "external_consensus_age_hours",
    "venue_altitude_m",
    "venue_timezone_offset_hours",
    "home_travel_distance_km",
    "away_travel_distance_km",
    "travel_distance_km_diff",
    "home_timezone_shift_hours",
    "away_timezone_shift_hours",
    "timezone_shift_hours_diff",
    "home_host_country",
    "away_host_country",
    "venue_is_host_country",
    "home_group_match_number",
    "away_group_match_number",
    "is_final_group_match",
    "home_must_win_pressure",
    "away_must_win_pressure",
    "must_win_pressure_diff",
    "home_rotation_risk",
    "away_rotation_risk",
    "rotation_risk_diff",
)

VENUE_CONTEXT_BY_CITY_COUNTRY: dict[tuple[str, str], dict[str, float | int]] = {
    ("Atlanta", "USA"): {"lat": 33.7554, "lon": -84.4008, "altitude_m": 320, "timezone_offset_hours": -4},
    ("Boston", "USA"): {"lat": 42.0909, "lon": -71.2643, "altitude_m": 88, "timezone_offset_hours": -4},
    ("Dallas", "USA"): {"lat": 32.7473, "lon": -97.0945, "altitude_m": 185, "timezone_offset_hours": -5},
    ("Guadalajara", "MEX"): {"lat": 20.7369, "lon": -103.4628, "altitude_m": 1566, "timezone_offset_hours": -6},
    ("Houston", "USA"): {"lat": 29.6847, "lon": -95.4107, "altitude_m": 13, "timezone_offset_hours": -5},
    ("Kansas City", "USA"): {"lat": 39.0490, "lon": -94.4839, "altitude_m": 265, "timezone_offset_hours": -5},
    ("Los Angeles", "USA"): {"lat": 33.9535, "lon": -118.3392, "altitude_m": 29, "timezone_offset_hours": -7},
    ("Mexico City", "MEX"): {"lat": 19.3029, "lon": -99.1505, "altitude_m": 2240, "timezone_offset_hours": -6},
    ("Miami", "USA"): {"lat": 25.9580, "lon": -80.2389, "altitude_m": 2, "timezone_offset_hours": -4},
    ("Monterrey", "MEX"): {"lat": 25.6680, "lon": -100.2440, "altitude_m": 540, "timezone_offset_hours": -6},
    ("New York/New Jersey", "USA"): {"lat": 40.8135, "lon": -74.0745, "altitude_m": 2, "timezone_offset_hours": -4},
    ("Philadelphia", "USA"): {"lat": 39.9008, "lon": -75.1675, "altitude_m": 3, "timezone_offset_hours": -4},
    ("San Francisco Bay Area", "USA"): {"lat": 37.4030, "lon": -121.9700, "altitude_m": 2, "timezone_offset_hours": -7},
    ("Seattle", "USA"): {"lat": 47.5952, "lon": -122.3316, "altitude_m": 5, "timezone_offset_hours": -7},
    ("Toronto", "CAN"): {"lat": 43.6332, "lon": -79.4186, "altitude_m": 76, "timezone_offset_hours": -4},
    ("Vancouver", "CAN"): {"lat": 49.2768, "lon": -123.1119, "altitude_m": 2, "timezone_offset_hours": -7},
}

COUNTRY_CONTEXT: dict[str, dict[str, float]] = {
    "ARG": {"lat": -34.6037, "lon": -58.3816, "timezone_offset_hours": -3},
    "AUS": {"lat": -33.8688, "lon": 151.2093, "timezone_offset_hours": 10},
    "BEL": {"lat": 50.8503, "lon": 4.3517, "timezone_offset_hours": 2},
    "BIH": {"lat": 43.8563, "lon": 18.4131, "timezone_offset_hours": 2},
    "BRA": {"lat": -15.7939, "lon": -47.8828, "timezone_offset_hours": -3},
    "CAN": {"lat": 45.4215, "lon": -75.6972, "timezone_offset_hours": -4},
    "CHI": {"lat": -33.4489, "lon": -70.6693, "timezone_offset_hours": -4},
    "COL": {"lat": 4.7110, "lon": -74.0721, "timezone_offset_hours": -5},
    "CRC": {"lat": 9.9281, "lon": -84.0907, "timezone_offset_hours": -6},
    "CRO": {"lat": 45.8150, "lon": 15.9819, "timezone_offset_hours": 2},
    "DEN": {"lat": 55.6761, "lon": 12.5683, "timezone_offset_hours": 2},
    "ECU": {"lat": -0.1807, "lon": -78.4678, "timezone_offset_hours": -5},
    "ENG": {"lat": 51.5072, "lon": -0.1276, "timezone_offset_hours": 1},
    "ESP": {"lat": 40.4168, "lon": -3.7038, "timezone_offset_hours": 2},
    "FRA": {"lat": 48.8566, "lon": 2.3522, "timezone_offset_hours": 2},
    "GER": {"lat": 52.5200, "lon": 13.4050, "timezone_offset_hours": 2},
    "GHA": {"lat": 5.6037, "lon": -0.1870, "timezone_offset_hours": 0},
    "IRN": {"lat": 35.6892, "lon": 51.3890, "timezone_offset_hours": 3.5},
    "ITA": {"lat": 41.9028, "lon": 12.4964, "timezone_offset_hours": 2},
    "JPN": {"lat": 35.6762, "lon": 139.6503, "timezone_offset_hours": 9},
    "KOR": {"lat": 37.5665, "lon": 126.9780, "timezone_offset_hours": 9},
    "MAR": {"lat": 33.9716, "lon": -6.8498, "timezone_offset_hours": 1},
    "MEX": {"lat": 19.4326, "lon": -99.1332, "timezone_offset_hours": -6},
    "NED": {"lat": 52.3676, "lon": 4.9041, "timezone_offset_hours": 2},
    "NZL": {"lat": -41.2865, "lon": 174.7762, "timezone_offset_hours": 12},
    "PAR": {"lat": -25.2637, "lon": -57.5759, "timezone_offset_hours": -4},
    "PER": {"lat": -12.0464, "lon": -77.0428, "timezone_offset_hours": -5},
    "POL": {"lat": 52.2297, "lon": 21.0122, "timezone_offset_hours": 2},
    "POR": {"lat": 38.7223, "lon": -9.1393, "timezone_offset_hours": 1},
    "QAT": {"lat": 25.2854, "lon": 51.5310, "timezone_offset_hours": 3},
    "SCO": {"lat": 55.9533, "lon": -3.1883, "timezone_offset_hours": 1},
    "SEN": {"lat": 14.7167, "lon": -17.4677, "timezone_offset_hours": 0},
    "SRB": {"lat": 44.7866, "lon": 20.4489, "timezone_offset_hours": 2},
    "SUI": {"lat": 46.2044, "lon": 6.1432, "timezone_offset_hours": 2},
    "TUN": {"lat": 36.8065, "lon": 10.1815, "timezone_offset_hours": 1},
    "URU": {"lat": -34.9011, "lon": -56.1645, "timezone_offset_hours": -3},
    "USA": {"lat": 38.9072, "lon": -77.0369, "timezone_offset_hours": -4},
}


@dataclass(frozen=True)
class TrainingFeatureRow:
    match_id: str
    kickoff_at: datetime
    prediction_time_utc: datetime
    target_wdl: str
    feature_version: str
    features: dict[str, float | int | bool | None]
    sources: dict[str, str]

    def to_record(self) -> dict[str, object]:
        return {
            "match_id": self.match_id,
            "kickoff_at": self.kickoff_at.isoformat(),
            "prediction_time_utc": self.prediction_time_utc.isoformat(),
            "target_wdl": self.target_wdl,
            "feature_version": self.feature_version,
            "features": self.features,
            "sources": self.sources,
        }


def build_training_feature_rows(
    db: Session,
    *,
    as_of: datetime,
    limit: int | None = None,
) -> list[TrainingFeatureRow]:
    as_of = ensure_utc(as_of)
    query = (
        select(Match)
        .where(
            Match.target_wdl.in_(("H", "D", "A")),
            Match.kickoff_at < as_of,
        )
        .order_by(Match.kickoff_at.desc(), Match.id.desc())
    )
    if limit is not None:
        query = query.limit(limit)
    matches = list(reversed(db.scalars(query).all()))
    return [
        _row_for_match(db, match, prediction_time=match.kickoff_at, target_wdl=match.target_wdl)
        for match in matches
        if match.target_wdl in {"H", "D", "A"}
    ]


def build_prediction_feature_row(
    db: Session,
    *,
    match: Match,
    prediction_time: datetime | None = None,
) -> TrainingFeatureRow:
    return _row_for_match(
        db,
        match,
        prediction_time=ensure_utc(prediction_time or match.kickoff_at),
        target_wdl=match.target_wdl,
    )


def _row_for_match(
    db: Session,
    match: Match,
    *,
    prediction_time: datetime | None = None,
    target_wdl: str | None = None,
) -> TrainingFeatureRow:
    prediction_time = ensure_utc(prediction_time or match.kickoff_at)
    home_rating = _latest_team_rating(db, match.home_team_id, prediction_time)
    away_rating = _latest_team_rating(db, match.away_team_id, prediction_time)
    home_stats = _recent_team_stats(db, match.home_team_id, prediction_time)
    away_stats = _recent_team_stats(db, match.away_team_id, prediction_time)
    home_standing = _latest_standing(
        db,
        match.home_team_id,
        match.competition_id,
        prediction_time,
    )
    away_standing = _latest_standing(
        db,
        match.away_team_id,
        match.competition_id,
        prediction_time,
    )
    home_rest = _rest_days(db, match.home_team_id, prediction_time)
    away_rest = _rest_days(db, match.away_team_id, prediction_time)
    home_stat_source = _stat_source(home_stats)
    away_stat_source = _stat_source(away_stats)
    home_xg_for = _average_optional([stat.xg for stat in home_stats])
    away_xg_for = _average_optional([stat.xg for stat in away_stats])
    home_xg_against = _recent_xg_against(db, home_stats, match.home_team_id)
    away_xg_against = _recent_xg_against(db, away_stats, match.away_team_id)
    home_shots_for = _average_optional([stat.shots for stat in home_stats])
    away_shots_for = _average_optional([stat.shots for stat in away_stats])
    home_set_piece_xg = _average_optional([stat.set_piece_xg for stat in home_stats])
    away_set_piece_xg = _average_optional([stat.set_piece_xg for stat in away_stats])
    home_pressing = _average_optional([stat.pressing_proxy for stat in home_stats])
    away_pressing = _average_optional([stat.pressing_proxy for stat in away_stats])
    venue_features = _venue_features(match)
    incentive_features = _incentive_features(
        match=match,
        home_standing=home_standing,
        away_standing=away_standing,
    )
    stage5_features, lineup_source, chemistry_matchup_source = _stage5_training_features(
        db,
        match=match,
        prediction_time=prediction_time,
    )
    consensus = _latest_external_consensus(db, match.id, prediction_time)
    home_rating_age = _age_days(home_rating.as_of_date, prediction_time) if home_rating else None
    away_rating_age = _age_days(away_rating.as_of_date, prediction_time) if away_rating else None
    home_stat_freshness = _latest_stat_age_days(home_stats, prediction_time)
    away_stat_freshness = _latest_stat_age_days(away_stats, prediction_time)
    team_match_stat_sources = {
        stat.source for stat in [*home_stats, *away_stats] if stat.source
    }
    consensus_age_hours = (
        _age_hours(consensus.as_of_date, prediction_time) if consensus is not None else None
    )

    features: dict[str, float | int | bool | None] = {
        "home_rating_value": home_rating.rating_value if home_rating is not None else None,
        "away_rating_value": away_rating.rating_value if away_rating is not None else None,
        "elo_rating_diff": _diff(
            home_rating.rating_value if home_rating is not None else None,
            away_rating.rating_value if away_rating is not None else None,
        ),
        "team_rating_prior_diff": _diff(
            home_rating.rating_value if home_rating is not None else None,
            away_rating.rating_value if away_rating is not None else None,
        ),
        "home_rating_uncertainty": home_rating.uncertainty if home_rating is not None else None,
        "away_rating_uncertainty": away_rating.uncertainty if away_rating is not None else None,
        "team_rating_uncertainty_diff": _diff(
            home_rating.uncertainty if home_rating is not None else None,
            away_rating.uncertainty if away_rating is not None else None,
        ),
        "has_team_rating_prior": home_rating is not None and away_rating is not None,
        "home_team_rating_age_days": home_rating_age,
        "away_team_rating_age_days": away_rating_age,
        "team_rating_age_days_diff": _diff(home_rating_age, away_rating_age),
        "home_recent_match_count": len(home_stats),
        "away_recent_match_count": len(away_stats),
        "has_recent_team_stats_home": bool(home_stats),
        "has_recent_team_stats_away": bool(away_stats),
        "home_team_stats_freshness_days": home_stat_freshness,
        "away_team_stats_freshness_days": away_stat_freshness,
        "team_stats_freshness_days_diff": _diff(home_stat_freshness, away_stat_freshness),
        "team_match_stat_source_count": len(team_match_stat_sources),
        "home_recent_xg_for": home_xg_for,
        "away_recent_xg_for": away_xg_for,
        "recent_xg_diff": _diff(home_xg_for, away_xg_for),
        "home_recent_xg_against": home_xg_against,
        "away_recent_xg_against": away_xg_against,
        "recent_xg_against_diff": _diff(home_xg_against, away_xg_against),
        "home_recent_shots_for": home_shots_for,
        "away_recent_shots_for": away_shots_for,
        "recent_shots_for_diff": _diff(home_shots_for, away_shots_for),
        "home_recent_set_piece_xg": home_set_piece_xg,
        "away_recent_set_piece_xg": away_set_piece_xg,
        "recent_set_piece_xg_diff": _diff(home_set_piece_xg, away_set_piece_xg),
        "home_recent_pressing_proxy": home_pressing,
        "away_recent_pressing_proxy": away_pressing,
        "recent_pressing_proxy_diff": _diff(home_pressing, away_pressing),
        "home_rest_days": home_rest,
        "away_rest_days": away_rest,
        "rest_days_diff": _diff(home_rest, away_rest),
        "is_neutral_site": match.is_neutral_site,
        "venue_type_host_country_neutral": match.venue_type == "host_country_neutral",
        "home_venue_country_match": (
            bool(
                match.venue_country_code
                and match.home_team.country_code == match.venue_country_code
            )
            if match.home_team is not None
            else False
        ),
        "away_venue_country_match": (
            bool(
                match.venue_country_code
                and match.away_team.country_code == match.venue_country_code
            )
            if match.away_team is not None
            else False
        ),
        "home_standings_points_per_match": _points_per_match(home_standing),
        "away_standings_points_per_match": _points_per_match(away_standing),
        "standings_points_per_match_diff": _diff(
            _points_per_match(home_standing),
            _points_per_match(away_standing),
        ),
        "home_standings_goal_diff_per_match": _goal_diff_per_match(home_standing),
        "away_standings_goal_diff_per_match": _goal_diff_per_match(away_standing),
        "consensus_p_home": consensus.p_home if consensus is not None else None,
        "consensus_p_draw": consensus.p_draw if consensus is not None else None,
        "consensus_p_away": consensus.p_away if consensus is not None else None,
        "consensus_entropy": consensus.consensus_entropy if consensus is not None else None,
        "has_external_consensus": consensus is not None,
        "external_consensus_age_hours": consensus_age_hours,
    }
    features.update(stage5_features)
    features.update(venue_features)
    features.update(incentive_features)
    ordered_features = {
        feature_name: features.get(feature_name)
        for feature_name in TRAINING_FEATURE_NAMES
    }
    return TrainingFeatureRow(
        match_id=match.id,
        kickoff_at=ensure_utc(match.kickoff_at),
        prediction_time_utc=prediction_time,
        target_wdl=_safe_target_wdl(target_wdl),
        feature_version=TRAINING_FEATURE_VERSION,
        features=ordered_features,
        sources={
            "team_ratings": _rating_source(home_rating, away_rating),
            "team_match_stats": (
                home_stat_source if home_stat_source == away_stat_source else "mixed"
            ),
            "standings": _standing_source(home_standing, away_standing),
            "lineup_features": lineup_source,
            "chemistry_matchup": chemistry_matchup_source,
            "external_consensus": "benchmark_only" if consensus is not None else "unavailable",
            "leakage_guard": "features use rows strictly before prediction_time_utc",
            "source_coverage": "public_free_source_coverage_v0",
        },
    )


def _stage5_training_features(
    db: Session,
    *,
    match: Match,
    prediction_time: datetime,
) -> tuple[dict[str, float | None], str, str]:
    feature_names = (
        "xi_value_diff",
        "attack_value_vs_defense_diff",
        "midfield_value_diff",
        "gk_value_diff",
        "lineup_certainty_diff",
        "lineup_chemistry_diff",
        "central_spine_continuity_diff",
        "defensive_chemistry_diff",
        "midfield_chemistry_diff",
        "attacking_chemistry_diff",
        "formation_stability_diff",
        "zone_matchup_diff",
        "style_matchup_diff",
        "chemistry_matchup_diff",
        "set_piece_matchup",
        "transition_matchup",
    )
    try:
        lineup_data = build_match_lineup_snapshot(
            db,
            match=match,
            match_prediction_id=f"training_features:{match.id}",
            prediction_time_utc=prediction_time,
        )
        stage5_data = build_stage5_match_features(
            db,
            match=match,
            lineup_data=lineup_data,
            prediction_time_utc=prediction_time,
        )
    except Exception:
        return ({feature_name: None for feature_name in feature_names}, "unavailable", "unavailable")

    values: dict[str, float | None] = {
        "xi_value_diff": lineup_data.features.get("xi_value_diff"),
        "attack_value_vs_defense_diff": lineup_data.features.get("attack_value_vs_defense_diff"),
        "midfield_value_diff": lineup_data.features.get("midfield_value_diff"),
        "gk_value_diff": lineup_data.features.get("gk_value_diff"),
        "lineup_certainty_diff": lineup_data.features.get("lineup_certainty_diff"),
    }
    values.update(
        {
            feature_name: stage5_data.features.get(feature_name)
            for feature_name in feature_names
            if feature_name not in values
        }
    )
    has_lineup = lineup_data.home.status != "unavailable" or lineup_data.away.status != "unavailable"
    return (
        {feature_name: values.get(feature_name) for feature_name in feature_names},
        "stage4_lineup_snapshot" if has_lineup else "unavailable",
        STAGE5_FEATURE_VERSION if has_lineup else "unavailable",
    )


def _safe_target_wdl(target_wdl: str | None) -> str:
    return target_wdl if target_wdl in {"H", "D", "A"} else "unavailable"


def _latest_team_rating(
    db: Session,
    team_id: str,
    prediction_time: datetime,
) -> TeamRating | None:
    return db.scalars(
        select(TeamRating)
        .where(
            TeamRating.team_id == team_id,
            TeamRating.as_of_date < prediction_time,
        )
        .order_by(TeamRating.as_of_date.desc(), TeamRating.id.desc())
    ).first()


def _recent_team_stats(
    db: Session,
    team_id: str,
    prediction_time: datetime,
) -> list[TeamMatchStat]:
    return db.scalars(
        select(TeamMatchStat)
        .where(
            TeamMatchStat.team_id == team_id,
            TeamMatchStat.as_of_date < prediction_time,
        )
        .order_by(TeamMatchStat.as_of_date.desc(), TeamMatchStat.id.desc())
        .limit(RECENT_TEAM_STAT_WINDOW)
    ).all()


def _latest_standing(
    db: Session,
    team_id: str,
    competition_id: str,
    prediction_time: datetime,
) -> StandingSnapshot | None:
    same_competition = db.scalars(
        select(StandingSnapshot)
        .where(
            StandingSnapshot.team_id == team_id,
            StandingSnapshot.competition_id == competition_id,
            StandingSnapshot.as_of_date < prediction_time,
        )
        .order_by(StandingSnapshot.as_of_date.desc(), StandingSnapshot.id.desc())
    ).first()
    if same_competition is not None:
        return same_competition
    return db.scalars(
        select(StandingSnapshot)
        .where(
            StandingSnapshot.team_id == team_id,
            StandingSnapshot.as_of_date < prediction_time,
        )
        .order_by(StandingSnapshot.as_of_date.desc(), StandingSnapshot.id.desc())
    ).first()


def _rest_days(db: Session, team_id: str, prediction_time: datetime) -> float | None:
    previous = db.scalars(
        select(Match)
        .where(
            or_(Match.home_team_id == team_id, Match.away_team_id == team_id),
            Match.kickoff_at < prediction_time,
        )
        .order_by(Match.kickoff_at.desc(), Match.id.desc())
    ).first()
    if previous is None:
        return None
    rest_seconds = (prediction_time - ensure_utc(previous.kickoff_at)).total_seconds()
    return round(rest_seconds / 86_400.0, 3)


def _recent_xg_against(
    db: Session,
    stats: list[TeamMatchStat],
    team_id: str,
) -> float | None:
    match_ids = [stat.match_id for stat in stats]
    if not match_ids:
        return None
    opponent_stats = db.scalars(
        select(TeamMatchStat).where(
            TeamMatchStat.match_id.in_(match_ids),
            TeamMatchStat.team_id != team_id,
        )
    ).all()
    return _average_optional([stat.xg for stat in opponent_stats])


def _average_optional(values: list[float | None]) -> float | None:
    materialized = [float(value) for value in values if value is not None]
    if not materialized:
        return None
    return round(mean(materialized), 6)


def _latest_stat_age_days(
    stats: list[TeamMatchStat],
    prediction_time: datetime,
) -> float | None:
    if not stats:
        return None
    latest = max(ensure_utc(stat.as_of_date) for stat in stats)
    return _age_days(latest, prediction_time)


def _age_days(value: datetime, prediction_time: datetime) -> float:
    return round(
        max(0.0, (ensure_utc(prediction_time) - ensure_utc(value)).total_seconds() / 86_400.0),
        6,
    )


def _age_hours(value: datetime, prediction_time: datetime) -> float:
    return round(
        max(0.0, (ensure_utc(prediction_time) - ensure_utc(value)).total_seconds() / 3_600.0),
        6,
    )


def _diff(left: float | None, right: float | None) -> float | None:
    if left is None or right is None:
        return None
    return round(float(left) - float(right), 6)


def _points_per_match(standing: StandingSnapshot | None) -> float | None:
    if standing is None or standing.played <= 0:
        return None
    return round(standing.points / standing.played, 6)


def _goal_diff_per_match(standing: StandingSnapshot | None) -> float | None:
    if standing is None or standing.played <= 0:
        return None
    return round((standing.goals_for - standing.goals_against) / standing.played, 6)


def _rating_source(home: TeamRating | None, away: TeamRating | None) -> str:
    sources = {rating.source for rating in (home, away) if rating is not None}
    if not sources:
        return "unavailable"
    return next(iter(sources)) if len(sources) == 1 else "mixed"


def _stat_source(stats: list[TeamMatchStat]) -> str:
    sources = {stat.source for stat in stats}
    if not sources:
        return "unavailable"
    return next(iter(sources)) if len(sources) == 1 else "mixed"


def _standing_source(
    home: StandingSnapshot | None,
    away: StandingSnapshot | None,
) -> str:
    sources = {standing.source for standing in (home, away) if standing is not None}
    if not sources:
        return "unavailable"
    return next(iter(sources)) if len(sources) == 1 else "mixed"


def _latest_external_consensus(
    db: Session,
    match_id: str,
    prediction_time: datetime,
) -> ExternalConsensusSnapshot | None:
    return db.scalars(
        select(ExternalConsensusSnapshot)
        .where(
            ExternalConsensusSnapshot.match_id == match_id,
            ExternalConsensusSnapshot.as_of_date <= prediction_time,
        )
        .order_by(
            ExternalConsensusSnapshot.as_of_date.desc(),
            ExternalConsensusSnapshot.id.desc(),
        )
    ).first()


def _venue_features(match: Match) -> dict[str, float | int | bool | None]:
    venue_context = _venue_context(match)
    home_country = match.home_team.country_code if match.home_team is not None else None
    away_country = match.away_team.country_code if match.away_team is not None else None
    venue_country = match.venue_country_code
    home_distance = _travel_distance_km(home_country, venue_context)
    away_distance = _travel_distance_km(away_country, venue_context)
    venue_tz = _context_float(venue_context, "timezone_offset_hours")
    home_tz = _team_timezone(home_country)
    away_tz = _team_timezone(away_country)
    return {
        "venue_altitude_m": _context_float(venue_context, "altitude_m"),
        "venue_timezone_offset_hours": venue_tz,
        "home_travel_distance_km": home_distance,
        "away_travel_distance_km": away_distance,
        "travel_distance_km_diff": _diff(home_distance, away_distance),
        "home_timezone_shift_hours": _abs_diff(home_tz, venue_tz),
        "away_timezone_shift_hours": _abs_diff(away_tz, venue_tz),
        "timezone_shift_hours_diff": _diff(
            _abs_diff(home_tz, venue_tz),
            _abs_diff(away_tz, venue_tz),
        ),
        "home_host_country": bool(home_country and home_country in HOST_COUNTRY_CODES),
        "away_host_country": bool(away_country and away_country in HOST_COUNTRY_CODES),
        "venue_is_host_country": bool(venue_country and venue_country in HOST_COUNTRY_CODES),
    }


def _incentive_features(
    *,
    match: Match,
    home_standing: StandingSnapshot | None,
    away_standing: StandingSnapshot | None,
) -> dict[str, float | int | bool | None]:
    home_pressure = _must_win_pressure(match, home_standing)
    away_pressure = _must_win_pressure(match, away_standing)
    home_rotation = _rotation_risk(match, home_standing)
    away_rotation = _rotation_risk(match, away_standing)
    return {
        "home_group_match_number": _group_match_number(match, home_standing),
        "away_group_match_number": _group_match_number(match, away_standing),
        "is_final_group_match": _is_final_group_match(match, home_standing, away_standing),
        "home_must_win_pressure": home_pressure,
        "away_must_win_pressure": away_pressure,
        "must_win_pressure_diff": _diff(home_pressure, away_pressure),
        "home_rotation_risk": home_rotation,
        "away_rotation_risk": away_rotation,
        "rotation_risk_diff": _diff(home_rotation, away_rotation),
    }


def _venue_context(match: Match) -> dict[str, float | int] | None:
    if match.venue_city is None or match.venue_country_code is None:
        return None
    return VENUE_CONTEXT_BY_CITY_COUNTRY.get((match.venue_city, match.venue_country_code))


def _context_float(context: dict[str, float | int] | None, key: str) -> float | None:
    if context is None or key not in context:
        return None
    return float(context[key])


def _team_timezone(country_code: str | None) -> float | None:
    if country_code is None:
        return None
    context = COUNTRY_CONTEXT.get(country_code)
    if context is None:
        return None
    return context["timezone_offset_hours"]


def _travel_distance_km(
    country_code: str | None,
    venue_context: dict[str, float | int] | None,
) -> float | None:
    if country_code is None or venue_context is None:
        return None
    country_context = COUNTRY_CONTEXT.get(country_code)
    if country_context is None:
        return None
    return round(
        _haversine_km(
            country_context["lat"],
            country_context["lon"],
            float(venue_context["lat"]),
            float(venue_context["lon"]),
        ),
        3,
    )


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    earth_radius_km = 6371.0088
    lat1_rad = radians(lat1)
    lat2_rad = radians(lat2)
    dlat = lat2_rad - lat1_rad
    dlon = radians(lon2 - lon1)
    value = sin(dlat / 2) ** 2 + cos(lat1_rad) * cos(lat2_rad) * sin(dlon / 2) ** 2
    return 2 * earth_radius_km * asin(sqrt(value))


def _abs_diff(left: float | None, right: float | None) -> float | None:
    if left is None or right is None:
        return None
    return round(abs(float(left) - float(right)), 6)


def _is_group_match(match: Match) -> bool:
    return "group" in str(match.stage or "").lower()


def _group_match_number(match: Match, standing: StandingSnapshot | None) -> int | None:
    if not _is_group_match(match) or standing is None:
        return None
    return standing.played + 1


def _is_final_group_match(
    match: Match,
    home_standing: StandingSnapshot | None,
    away_standing: StandingSnapshot | None,
) -> bool:
    if not _is_group_match(match):
        return False
    played = [standing.played for standing in (home_standing, away_standing) if standing is not None]
    return bool(played and max(played) >= 2)


def _must_win_pressure(match: Match, standing: StandingSnapshot | None) -> float | None:
    if not _is_group_match(match) or standing is None:
        return None
    if standing.played >= 2:
        return 1.0 if standing.points < 4 else 0.25
    if standing.played == 1:
        return 0.65 if standing.points == 0 else 0.35
    return 0.2


def _rotation_risk(match: Match, standing: StandingSnapshot | None) -> float | None:
    if not _is_group_match(match) or standing is None:
        return None
    if standing.played >= 2 and standing.points >= 6:
        return 0.75
    if standing.played >= 2 and standing.points >= 4 and standing.goals_for > standing.goals_against:
        return 0.45
    return 0.1


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
