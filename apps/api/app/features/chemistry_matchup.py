from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.features.lineups import LineupStarter, MatchLineupSnapshotData, TeamLineup
from app.models import Lineup, Match, PlayerMatchStat
from wc26.features.chemistry import (
    CHEMISTRY_FEATURE_VERSION,
    FormationHistory,
    HistoricalAppearance,
    LineupPlayer,
    MatchChemistryResult,
    build_match_chemistry,
)
from wc26.features.matchup import (
    MATCHUP_FEATURE_VERSION,
    MatchupPlayer,
    MatchupResult,
    TeamMatchupProfile,
    build_matchup_features,
)

STAGE5_FEATURE_VERSION = "stage5_chemistry_matchup_v0"


@dataclass(frozen=True)
class Stage5MatchFeatureData:
    match_id: str
    prediction_time_utc: datetime
    feature_version: str
    chemistry: MatchChemistryResult
    matchups: MatchupResult
    features: dict[str, float]

    def to_feature_json(self) -> dict[str, object]:
        warnings = [
            asdict(warning)
            for warning in list(self.chemistry.warnings) + list(self.matchups.warnings)
        ]
        return {
            "match_id": self.match_id,
            "prediction_time_utc": ensure_utc(self.prediction_time_utc).isoformat(),
            "feature_version": self.feature_version,
            "chemistry": self.chemistry.to_feature_json(),
            "matchups": self.matchups.to_feature_json(),
            "features": self.features,
            "warnings": warnings,
        }


def build_stage5_match_features(
    db: Session,
    *,
    match: Match,
    lineup_data: MatchLineupSnapshotData,
    prediction_time_utc: datetime,
) -> Stage5MatchFeatureData:
    prediction_time_utc = ensure_utc(prediction_time_utc)
    appearances = _historical_appearances(
        db,
        team_ids=[match.home_team_id, match.away_team_id],
        prediction_time_utc=prediction_time_utc,
    )
    formations = _formation_history(
        db,
        team_ids=[match.home_team_id, match.away_team_id],
        prediction_time_utc=prediction_time_utc,
    )
    home_lineup_players = _chemistry_lineup_players(lineup_data.home)
    away_lineup_players = _chemistry_lineup_players(lineup_data.away)
    chemistry = build_match_chemistry(
        home_team_id=match.home_team_id,
        away_team_id=match.away_team_id,
        home_lineup=home_lineup_players,
        away_lineup=away_lineup_players,
        appearances=appearances,
        formation_history=formations,
        prediction_time_utc=prediction_time_utc,
    )
    matchups = build_matchup_features(
        _matchup_profile(lineup_data.home, chemistry.home.summary()),
        _matchup_profile(lineup_data.away, chemistry.away.summary()),
    )
    features = {**chemistry.features, **matchups.features}
    return Stage5MatchFeatureData(
        match_id=match.id,
        prediction_time_utc=prediction_time_utc,
        feature_version=STAGE5_FEATURE_VERSION,
        chemistry=chemistry,
        matchups=matchups,
        features={key: round(float(value), 6) for key, value in features.items()},
    )


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _historical_appearances(
    db: Session,
    *,
    team_ids: list[str],
    prediction_time_utc: datetime,
) -> list[HistoricalAppearance]:
    rows = db.execute(
        select(PlayerMatchStat, Match)
        .join(Match, PlayerMatchStat.match_id == Match.id)
        .where(
            PlayerMatchStat.team_id.in_(team_ids),
            PlayerMatchStat.as_of_date <= prediction_time_utc,
            Match.kickoff_at < prediction_time_utc,
        )
        .order_by(Match.kickoff_at.asc(), PlayerMatchStat.player_id.asc())
    ).all()
    return [
        HistoricalAppearance(
            match_id=stat.match_id,
            team_id=stat.team_id,
            player_id=stat.player_id,
            position_group=stat.position_group,
            is_starter=stat.is_starter,
            minutes=stat.minutes,
            kickoff_at=match.kickoff_at,
            as_of_date=stat.as_of_date,
            formation=None,
        )
        for stat, match in rows
    ]


def _formation_history(
    db: Session,
    *,
    team_ids: list[str],
    prediction_time_utc: datetime,
) -> list[FormationHistory]:
    rows = db.execute(
        select(Lineup, Match)
        .join(Match, Lineup.match_id == Match.id)
        .where(
            Lineup.team_id.in_(team_ids),
            Lineup.formation.is_not(None),
            Lineup.as_of_date.is_not(None),
            Lineup.as_of_date <= prediction_time_utc,
            Match.kickoff_at < prediction_time_utc,
        )
        .order_by(Match.kickoff_at.asc(), Lineup.id.asc())
    ).all()
    return [
        FormationHistory(
            team_id=lineup.team_id,
            match_id=lineup.match_id,
            formation=str(lineup.formation),
            kickoff_at=match.kickoff_at,
            as_of_date=lineup.as_of_date or match.kickoff_at,
        )
        for lineup, match in rows
        if lineup.formation is not None
    ]


def _chemistry_lineup_players(lineup: TeamLineup) -> list[LineupPlayer]:
    side_by_player = _inferred_sides(lineup.starters)
    return [
        LineupPlayer(
            player_id=starter.player_id,
            position_group=starter.position_group,
            assigned_position=starter.assigned_position,
            side=side_by_player.get(starter.player_id, "central"),
            market_value=starter.market_value or 0.0,
        )
        for starter in lineup.starters
    ]


def _matchup_profile(lineup: TeamLineup, chemistry: dict[str, float]) -> TeamMatchupProfile:
    side_by_player = _inferred_sides(lineup.starters)
    return TeamMatchupProfile(
        team_id=lineup.team_id,
        players=[
            MatchupPlayer(
                player_id=starter.player_id,
                position_group=starter.position_group,
                side=side_by_player.get(starter.player_id, "central"),
                market_value=starter.market_value or 0.0,
                aerial_score=_style_proxy(starter, {"CB", "ST", "GK"}),
                set_piece_score=_style_proxy(starter, {"CB", "ST", "AM"}),
                transition_score=_style_proxy(starter, {"FB", "Winger", "AM", "ST"}),
                pressing_score=_style_proxy(starter, {"DM", "CM", "FB", "Winger"}),
                shot_stopping_score=_style_proxy(starter, {"GK"}),
            )
            for starter in lineup.starters
        ],
        chemistry=chemistry,
    )


def _style_proxy(starter: LineupStarter, eligible_positions: set[str]) -> float:
    if starter.position_group not in eligible_positions or starter.market_value is None:
        return 0.0
    return round(min(1.0, starter.market_value / 50_000_000.0), 6)


def _inferred_sides(starters: list[LineupStarter]) -> dict[str, str]:
    sides: dict[str, str] = {}
    for group in {"FB", "CB", "Winger"}:
        players = [starter for starter in starters if starter.position_group == group]
        players.sort(key=lambda starter: (starter.assigned_position, starter.player_id))
        if len(players) == 1:
            sides[players[0].player_id] = "central" if group == "CB" else "left"
        elif len(players) == 2:
            sides[players[0].player_id] = "left"
            sides[players[1].player_id] = "right"
        elif len(players) >= 3:
            sides[players[0].player_id] = "left"
            for player in players[1:-1]:
                sides[player.player_id] = "central"
            sides[players[-1].player_id] = "right"
    return sides
