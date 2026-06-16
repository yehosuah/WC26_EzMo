from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.ids import stable_entity_id
from app.models import Match, StandingSnapshot

LIVE_STANDINGS_SOURCE = "wc26_live_results_rollforward"


@dataclass(frozen=True)
class TournamentStateSummary:
    competitions_processed: int
    completed_matches_used: int
    standings_snapshots_written: int


def refresh_live_tournament_state(
    db: Session,
    *,
    as_of: datetime | None = None,
) -> TournamentStateSummary:
    as_of = ensure_utc(as_of or datetime.now(timezone.utc))
    completed_matches = db.scalars(
        select(Match)
        .where(
            Match.status == "final",
            Match.target_wdl.in_(("H", "D", "A")),
            Match.home_score_ft.is_not(None),
            Match.away_score_ft.is_not(None),
            Match.kickoff_at < as_of,
        )
        .order_by(Match.competition_id.asc(), Match.kickoff_at.asc(), Match.id.asc())
    ).all()

    records: dict[tuple[str, str | None, str, str], dict[str, int]] = defaultdict(
        empty_standing_record
    )
    competitions: set[str] = set()
    snapshots_written = 0
    completed_group_matches = 0

    for match in completed_matches:
        if not is_group_match(match):
            continue
        competitions.add(match.competition_id)
        completed_group_matches += 1
        group_label = group_label_for(match)
        home_record = records[
            (match.competition_id, match.season_id, group_label, match.home_team_id)
        ]
        away_record = records[
            (match.competition_id, match.season_id, group_label, match.away_team_id)
        ]
        apply_result(
            home_record,
            goals_for=int(match.home_score_ft or 0),
            goals_against=int(match.away_score_ft or 0),
        )
        apply_result(
            away_record,
            goals_for=int(match.away_score_ft or 0),
            goals_against=int(match.home_score_ft or 0),
        )
        snapshot_as_of = standing_snapshot_time(match, as_of=as_of)
        snapshots_written += upsert_standing_snapshot(
            db,
            match=match,
            team_id=match.home_team_id,
            group_label=group_label,
            record=home_record,
            as_of_date=snapshot_as_of,
        )
        snapshots_written += upsert_standing_snapshot(
            db,
            match=match,
            team_id=match.away_team_id,
            group_label=group_label,
            record=away_record,
            as_of_date=snapshot_as_of,
        )

    db.commit()
    return TournamentStateSummary(
        competitions_processed=len(competitions),
        completed_matches_used=completed_group_matches,
        standings_snapshots_written=snapshots_written,
    )


def empty_standing_record() -> dict[str, int]:
    return {
        "played": 0,
        "won": 0,
        "drawn": 0,
        "lost": 0,
        "goals_for": 0,
        "goals_against": 0,
        "points": 0,
    }


def apply_result(
    record: dict[str, int],
    *,
    goals_for: int,
    goals_against: int,
) -> None:
    record["played"] += 1
    record["goals_for"] += goals_for
    record["goals_against"] += goals_against
    if goals_for > goals_against:
        record["won"] += 1
        record["points"] += 3
    elif goals_for == goals_against:
        record["drawn"] += 1
        record["points"] += 1
    else:
        record["lost"] += 1


def upsert_standing_snapshot(
    db: Session,
    *,
    match: Match,
    team_id: str,
    group_label: str,
    record: dict[str, int],
    as_of_date: datetime,
) -> int:
    snapshot_id = stable_entity_id(
        "standing",
        match.competition_id,
        match.season_id,
        group_label,
        team_id,
        match.id,
        LIVE_STANDINGS_SOURCE,
        readable=team_id,
    )
    snapshot = db.get(StandingSnapshot, snapshot_id)
    if snapshot is None:
        snapshot = StandingSnapshot(
            id=snapshot_id,
            competition_id=match.competition_id,
            team_id=team_id,
        )
        db.add(snapshot)
    snapshot.season_id = match.season_id
    snapshot.as_of_date = as_of_date
    snapshot.stage = match.stage
    snapshot.round = match.round
    snapshot.played = record["played"]
    snapshot.won = record["won"]
    snapshot.drawn = record["drawn"]
    snapshot.lost = record["lost"]
    snapshot.goals_for = record["goals_for"]
    snapshot.goals_against = record["goals_against"]
    snapshot.points = record["points"]
    snapshot.source = LIVE_STANDINGS_SOURCE
    snapshot.metadata_json = {
        "basis": "post_result_group_table",
        "match_id": match.id,
        "group_label": group_label,
        "score": {
            "home": match.home_score_ft,
            "away": match.away_score_ft,
            "target_wdl": match.target_wdl,
        },
        "leakage_guard": "standing captured after a completed result; predictions use snapshots before prediction_time_utc",
    }
    return 1


def standing_snapshot_time(match: Match, *, as_of: datetime) -> datetime:
    plausible_final_time = ensure_utc(match.kickoff_at) + timedelta(hours=3)
    upper_bound = as_of - timedelta(seconds=1)
    return min(plausible_final_time, upper_bound)


def is_group_match(match: Match) -> bool:
    label = " ".join(part for part in (match.stage, match.round) if part).lower()
    if any(marker in label for marker in ("round of", "quarter", "semi", "final")):
        return False
    return "group" in label or "matchday" in label


def group_label_for(match: Match) -> str:
    stage = str(match.stage or "").strip()
    return stage or "Group Stage"


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
