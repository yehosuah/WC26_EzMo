from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.models import Match, SourceEntityMapping, Team


def test_repeated_demo_seed_keeps_team_ids_stable(db_session: Session) -> None:
    seed_demo_data(db_session)
    first_ids = {
        (team.canonical_name, team.country_code, team.team_type): team.id
        for team in db_session.scalars(select(Team)).all()
    }

    seed_demo_data(db_session)
    second_ids = {
        (team.canonical_name, team.country_code, team.team_type): team.id
        for team in db_session.scalars(select(Team)).all()
    }

    assert second_ids == first_ids
    assert db_session.scalar(select(func.count()).select_from(Team)) == len(first_ids)


def test_duplicate_source_team_names_do_not_create_unstable_ids(db_session: Session) -> None:
    seed_demo_data(db_session)
    springfield_ids = sorted(
        team.id
        for team in db_session.scalars(
            select(Team).where(Team.canonical_name == "Springfield FC")
        ).all()
    )
    mappings_before = sorted(
        mapping.canonical_id
        for mapping in db_session.scalars(
            select(SourceEntityMapping).where(
                SourceEntityMapping.entity_type == "team",
                SourceEntityMapping.source_name == "Springfield FC",
            )
        ).all()
    )

    seed_demo_data(db_session)
    springfield_ids_after = sorted(
        team.id
        for team in db_session.scalars(
            select(Team).where(Team.canonical_name == "Springfield FC")
        ).all()
    )
    mappings_after = sorted(
        mapping.canonical_id
        for mapping in db_session.scalars(
            select(SourceEntityMapping).where(
                SourceEntityMapping.entity_type == "team",
                SourceEntityMapping.source_name == "Springfield FC",
            )
        ).all()
    )

    assert len(springfield_ids) == 2
    assert springfield_ids_after == springfield_ids
    assert mappings_after == mappings_before == springfield_ids


def test_neutral_site_fields_are_preserved(db_session: Session) -> None:
    seed_demo_data(db_session)

    neutral_match = db_session.scalars(
        select(Match).where(Match.is_neutral_site.is_(True))
    ).first()

    assert neutral_match is not None
    assert neutral_match.venue_type == "neutral"
    assert neutral_match.venue_name == "MetLife Stadium"
    assert neutral_match.venue_city == "East Rutherford"
    assert neutral_match.venue_country_code == "USA"
