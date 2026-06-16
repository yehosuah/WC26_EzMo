from __future__ import annotations

from datetime import datetime, timezone
from math import ceil
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import false, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Competition, Match, MatchFeatureSnapshot, Player, PlayerMatchStat, PlayerValue, Team, TeamMembership
from app.schemas import (
    DataQualityWarning,
    PairChemistryView,
    PlayerDetailResponse,
    PlayerListResponse,
    PlayerMembershipView,
    PlayerRecentStatView,
    PlayerRow,
    TeamChemistryResponse,
    TeamRef,
    TeamSquadResponse,
)

router = APIRouter(tags=["players"])


@router.get("/players", response_model=PlayerListResponse)
def list_players(
    db: Session = Depends(get_db),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    team: Optional[str] = None,
    q: Optional[str] = None,
    competition: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
) -> PlayerListResponse:
    statement = select(Player)
    if q:
        statement = statement.where(Player.canonical_name.ilike(f"%{q}%"))
    team_ids: set[str] = set()
    scoped_to_matches = bool(competition or date_from or date_to)
    if scoped_to_matches:
        team_ids.update(matching_match_team_ids(db, competition, date_from, date_to))
    if team:
        explicit_team_ids = set(matching_team_ids(db, team))
        team_ids = team_ids.intersection(explicit_team_ids) if team_ids else explicit_team_ids
    if team_ids:
        statement = statement.join(TeamMembership, TeamMembership.player_id == Player.id).where(
            TeamMembership.team_id.in_(sorted(team_ids))
        ).distinct()
    elif scoped_to_matches or team:
        statement = statement.where(false())

    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    players = db.scalars(
        statement.order_by(Player.canonical_name.asc(), Player.id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return PlayerListResponse(
        page=page,
        page_size=page_size,
        total=total,
        total_pages=max(1, ceil(total / page_size)),
        items=[player_row(db, player) for player in players],
    )


@router.get("/players/{player_id}", response_model=PlayerDetailResponse)
def get_player(player_id: str, db: Session = Depends(get_db)) -> PlayerDetailResponse:
    player = db.get(Player, player_id)
    if player is None:
        raise HTTPException(status_code=404, detail="Player not found")
    row = player_row(db, player)
    memberships = db.scalars(
        select(TeamMembership)
        .where(TeamMembership.player_id == player.id)
        .order_by(TeamMembership.as_of_date.desc(), TeamMembership.id.asc())
    ).all()
    stats = recent_stats(db, player.id, limit=8)
    warnings: list[DataQualityWarning] = []
    if row.market_value_missing:
        warnings.append(
            DataQualityWarning(
                severity="warning",
                code="missing_player_value",
                message="No market value snapshot is available for this player.",
                player_id=player.id,
            )
        )
    if not stats:
        warnings.append(
            DataQualityWarning(
                severity="warning",
                code="missing_recent_minutes",
                message="No recent minutes are available for this player.",
                player_id=player.id,
            )
        )
    return PlayerDetailResponse(
        player=row,
        latest_market_value=row.latest_market_value,
        memberships=[membership_view(db, membership) for membership in memberships],
        recent_stats=[stat_view(stat) for stat in stats],
        warnings=warnings,
    )


@router.get("/teams/{team_id}/squad", response_model=TeamSquadResponse)
def get_team_squad(team_id: str, db: Session = Depends(get_db)) -> TeamSquadResponse:
    team = db.get(Team, team_id)
    if team is None:
        raise HTTPException(status_code=404, detail="Team not found")
    memberships = db.scalars(
        select(TeamMembership)
        .where(
            TeamMembership.team_id == team.id,
            TeamMembership.squad_status == "active",
            or_(TeamMembership.valid_to.is_(None), TeamMembership.valid_to > datetime.now(timezone.utc)),
        )
        .order_by(TeamMembership.shirt_number.asc(), TeamMembership.player_id.asc())
    ).all()
    players = [db.get(Player, membership.player_id) for membership in memberships]
    rows = [player_row(db, player) for player in players if player is not None]
    warnings: list[DataQualityWarning] = []
    if len(rows) < 11:
        warnings.append(
            DataQualityWarning(
                severity="warning",
                code="incomplete_squad_mapping",
                message="Team squad has fewer than 11 active mapped players.",
                team_id=team.id,
            )
        )
    return TeamSquadResponse(team=team_ref(team), players=rows, warnings=warnings)


@router.get("/teams/{team_id}/chemistry", response_model=TeamChemistryResponse)
def get_team_chemistry(team_id: str, db: Session = Depends(get_db)) -> TeamChemistryResponse:
    team = db.get(Team, team_id)
    if team is None:
        raise HTTPException(status_code=404, detail="Team not found")
    snapshot = latest_team_feature_snapshot(db, team_id=team.id)
    if snapshot is None:
        return TeamChemistryResponse(
            team=team_ref(team),
            feature_version="unavailable",
            prediction_time_utc=datetime.now(timezone.utc),
            summary={
                "lineup_chemistry": 0.0,
                "defensive_chemistry": 0.0,
                "midfield_chemistry": 0.0,
                "attacking_chemistry": 0.0,
                "left_side_chemistry": 0.0,
                "right_side_chemistry": 0.0,
                "central_spine_continuity": 0.0,
                "formation_stability": 0.0,
                "certainty": 0.0,
            },
            pair_links=[],
            warnings=[
                DataQualityWarning(
                    severity="info",
                    code="team_chemistry_missing",
                    message="No Stage 5 chemistry snapshot is stored for this team yet.",
                    team_id=team.id,
                )
            ],
        )
    match = db.get(Match, snapshot.match_id)
    side = "home" if match is not None and match.home_team_id == team.id else "away"
    chemistry = snapshot.features_jsonb.get("chemistry", {})
    team_payload = chemistry.get(side, {}) if isinstance(chemistry, dict) else {}
    return TeamChemistryResponse(
        team=team_ref(team),
        feature_version=snapshot.chemistry_feature_version,
        prediction_time_utc=snapshot.prediction_time_utc,
        summary={
            key: float(value)
            for key, value in team_payload.items()
            if key
            in {
                "lineup_chemistry",
                "defensive_chemistry",
                "midfield_chemistry",
                "attacking_chemistry",
                "left_side_chemistry",
                "right_side_chemistry",
                "central_spine_continuity",
                "formation_stability",
                "certainty",
            }
        },
        pair_links=[
            pair_link_view(pair) for pair in team_payload.get("pair_links", [])  # type: ignore[union-attr]
        ],
        warnings=[
            warning_view(warning) for warning in team_payload.get("warnings", [])  # type: ignore[union-attr]
        ],
    )


def matching_team_ids(db: Session, team: str) -> list[str]:
    teams = db.scalars(
        select(Team).where(
            or_(Team.id == team, Team.slug == team, Team.canonical_name.ilike(f"%{team}%"))
        )
    ).all()
    return [row.id for row in teams]


def matching_match_team_ids(
    db: Session,
    competition: str | None,
    date_from: datetime | None,
    date_to: datetime | None,
) -> list[str]:
    statement = select(Match.home_team_id, Match.away_team_id).join(
        Competition, Match.competition_id == Competition.id
    )
    if competition:
        statement = statement.where(
            or_(
                Competition.id == competition,
                Competition.slug == competition,
                Competition.name.ilike(f"%{competition}%"),
            )
        )
    if date_from:
        statement = statement.where(Match.kickoff_at >= date_from)
    if date_to:
        statement = statement.where(Match.kickoff_at <= date_to)
    team_ids: set[str] = set()
    for home_team_id, away_team_id in db.execute(statement):
        team_ids.add(home_team_id)
        team_ids.add(away_team_id)
    return sorted(team_ids)


def latest_team_feature_snapshot(db: Session, *, team_id: str) -> MatchFeatureSnapshot | None:
    return db.scalars(
        select(MatchFeatureSnapshot)
        .join(Match, MatchFeatureSnapshot.match_id == Match.id)
        .where(or_(Match.home_team_id == team_id, Match.away_team_id == team_id))
        .order_by(MatchFeatureSnapshot.prediction_time_utc.desc(), MatchFeatureSnapshot.id.desc())
    ).first()


def warning_view(payload: dict[str, object]) -> DataQualityWarning:
    return DataQualityWarning(
        severity=str(payload.get("severity") or "warning"),
        code=str(payload["code"]),
        message=str(payload["message"]),
        team_id=payload.get("team_id") and str(payload["team_id"]),
        player_id=payload.get("player_id") and str(payload["player_id"]),
    )


def pair_link_view(payload: dict[str, object]) -> PairChemistryView:
    return PairChemistryView(
        player_ids=[str(player_id) for player_id in payload.get("player_ids", [])],  # type: ignore[arg-type]
        edge=[str(position) for position in payload.get("edge", [])],  # type: ignore[arg-type]
        score=float(payload.get("score") or 0.0),
        certainty=float(payload.get("certainty") or 0.0),
        minutes_together=int(payload.get("minutes_together") or 0),
        co_starts=int(payload.get("co_starts") or 0),
        shared_matches=int(payload.get("shared_matches") or 0),
        side=str(payload.get("side") or "central"),
    )


def player_row(db: Session, player: Player) -> PlayerRow:
    membership = current_membership(db, player.id)
    value = latest_value(db, player.id)
    stats = recent_stats(db, player.id, limit=5)
    current_team = db.get(Team, membership.team_id) if membership is not None else None
    return PlayerRow(
        player_id=player.id,
        name=player.canonical_name,
        primary_position=player.primary_position,
        position_group=player.position_group,
        country_code=player.country_code,
        current_team=team_ref(current_team) if current_team is not None else None,
        latest_market_value=value.market_value if value is not None else None,
        market_value_currency=value.currency if value is not None else None,
        market_value_as_of=value.as_of_date if value is not None else None,
        market_value_missing=value is None,
        recent_minutes=sum(stat.minutes for stat in stats),
        recent_starts=sum(1 for stat in stats if stat.is_starter),
    )


def current_membership(db: Session, player_id: str) -> TeamMembership | None:
    now = datetime.now(timezone.utc)
    return db.scalars(
        select(TeamMembership)
        .where(
            TeamMembership.player_id == player_id,
            TeamMembership.squad_status == "active",
            or_(TeamMembership.valid_to.is_(None), TeamMembership.valid_to > now),
        )
        .order_by(TeamMembership.as_of_date.desc(), TeamMembership.id.asc())
    ).first()


def latest_value(db: Session, player_id: str) -> PlayerValue | None:
    return db.scalars(
        select(PlayerValue)
        .where(PlayerValue.player_id == player_id)
        .order_by(PlayerValue.as_of_date.desc(), PlayerValue.id.desc())
    ).first()


def recent_stats(db: Session, player_id: str, *, limit: int) -> list[PlayerMatchStat]:
    return db.scalars(
        select(PlayerMatchStat)
        .where(PlayerMatchStat.player_id == player_id)
        .order_by(PlayerMatchStat.as_of_date.desc(), PlayerMatchStat.id.desc())
        .limit(limit)
    ).all()


def membership_view(db: Session, membership: TeamMembership) -> PlayerMembershipView:
    team = db.get(Team, membership.team_id)
    if team is None:
        raise HTTPException(status_code=500, detail="Membership references missing team")
    return PlayerMembershipView(
        team=team_ref(team),
        valid_from=membership.valid_from,
        valid_to=membership.valid_to,
        as_of_date=membership.as_of_date,
        squad_status=membership.squad_status,
        shirt_number=membership.shirt_number,
    )


def stat_view(stat: PlayerMatchStat) -> PlayerRecentStatView:
    return PlayerRecentStatView(
        match_id=stat.match_id,
        team_id=stat.team_id,
        as_of_date=stat.as_of_date,
        position=stat.position,
        position_group=stat.position_group,
        is_starter=stat.is_starter,
        minutes=stat.minutes,
    )


def team_ref(team: Team) -> TeamRef:
    return TeamRef(id=team.id, slug=team.slug, name=team.canonical_name)
