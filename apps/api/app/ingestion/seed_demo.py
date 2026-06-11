from __future__ import annotations

from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.ingestion.demo_data import (
    DEMO_COMPETITIONS,
    DEMO_LINEUP_PLAYERS,
    DEMO_LINEUPS,
    DEMO_MATCHES,
    DEMO_PLAYER_MATCH_STATS,
    DEMO_PLAYER_VALUES,
    DEMO_PLAYERS,
    DEMO_SEASONS,
    DEMO_TEAM_MEMBERSHIPS,
    DEMO_TEAMS,
)
from app.ingestion.normalizer import (
    upsert_competition,
    upsert_lineup,
    upsert_lineup_player,
    upsert_match,
    upsert_player,
    upsert_player_match_stat,
    upsert_player_value,
    upsert_season,
    upsert_team,
    upsert_team_membership,
)


def seed_demo_data(db: Session) -> None:
    for competition in DEMO_COMPETITIONS:
        upsert_competition(db, competition)
    db.flush()

    for season in DEMO_SEASONS:
        upsert_season(db, season)
    db.flush()

    for team in DEMO_TEAMS:
        upsert_team(db, team)
    db.flush()

    for player in DEMO_PLAYERS:
        upsert_player(db, player)
    db.flush()

    for membership in DEMO_TEAM_MEMBERSHIPS:
        upsert_team_membership(db, membership)
    db.flush()

    for player_value in DEMO_PLAYER_VALUES:
        upsert_player_value(db, player_value)
    db.flush()

    for match in DEMO_MATCHES:
        upsert_match(db, match)
    db.flush()

    for player_stat in DEMO_PLAYER_MATCH_STATS:
        upsert_player_match_stat(db, player_stat)
    db.flush()

    for lineup in DEMO_LINEUPS:
        upsert_lineup(db, lineup)
    db.flush()

    for lineup_player in DEMO_LINEUP_PLAYERS:
        upsert_lineup_player(db, lineup_player)
    db.commit()


def main() -> None:
    with SessionLocal() as db:
        seed_demo_data(db)
        print("Seeded demo_seed competitions, teams, and matches.")


if __name__ == "__main__":
    main()
