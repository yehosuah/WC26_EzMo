from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.jobs.tournament_state import refresh_live_tournament_state
from app.models import Match, StandingSnapshot, Team


def test_refresh_live_tournament_state_writes_post_result_group_snapshots(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)

    summary = refresh_live_tournament_state(
        db_session,
        as_of=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )

    snapshots = db_session.scalars(
        select(StandingSnapshot).where(
            StandingSnapshot.source == "wc26_live_results_rollforward"
        )
    ).all()
    usa = db_session.scalars(select(Team).where(Team.canonical_name == "United States")).one()
    usa_snapshot = db_session.scalars(
        select(StandingSnapshot)
        .where(
            StandingSnapshot.team_id == usa.id,
            StandingSnapshot.source == "wc26_live_results_rollforward",
        )
        .order_by(StandingSnapshot.as_of_date.desc())
    ).first()

    assert summary.competitions_processed == 1
    assert summary.completed_matches_used == 3
    assert summary.standings_snapshots_written == 6
    assert len(snapshots) == 6
    assert usa_snapshot is not None
    assert usa_snapshot.played == 1
    assert usa_snapshot.won == 1
    assert usa_snapshot.points == 3
    assert usa_snapshot.metadata_json["basis"] == "post_result_group_table"


def test_refresh_live_tournament_state_ignores_unfinished_matches(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    scheduled_match = db_session.scalars(
        select(Match).where(Match.status == "scheduled").order_by(Match.kickoff_at.asc())
    ).first()
    assert scheduled_match is not None

    summary = refresh_live_tournament_state(
        db_session,
        as_of=datetime(2026, 6, 21, 12, tzinfo=timezone.utc),
    )

    assert summary.completed_matches_used == 3
    assert (
        db_session.scalars(
            select(StandingSnapshot).where(
                StandingSnapshot.metadata_json["match_id"].as_string() == scheduled_match.id
            )
        ).first()
        is None
    )
