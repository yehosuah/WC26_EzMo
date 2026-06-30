from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from app.ingestion.demo_data import (
    DEMO_COMPETITIONS,
    DEMO_LINEUP_PLAYERS,
    DEMO_LINEUPS,
    DEMO_MATCHES,
    DEMO_PLAYER_MATCH_STATS,
    DEMO_PLAYER_VALUES,
    DEMO_PLAYERS,
    DEMO_SEASONS,
    DEMO_SOURCE,
    DEMO_TEAM_MEMBERSHIPS,
    DEMO_TEAM_PLAYER_CONFIG,
    DEMO_TEAMS,
)


Record = dict[str, object]


@dataclass(frozen=True)
class SourcePayload:
    competitions: list[Record] = field(default_factory=list)
    seasons: list[Record] = field(default_factory=list)
    teams: list[Record] = field(default_factory=list)
    players: list[Record] = field(default_factory=list)
    team_memberships: list[Record] = field(default_factory=list)
    player_values: list[Record] = field(default_factory=list)
    player_ratings: list[Record] = field(default_factory=list)
    matches: list[Record] = field(default_factory=list)
    player_match_stats: list[Record] = field(default_factory=list)
    team_match_stats: list[Record] = field(default_factory=list)
    lineups: list[Record] = field(default_factory=list)
    lineup_players: list[Record] = field(default_factory=list)
    team_ratings: list[Record] = field(default_factory=list)
    standings_snapshots: list[Record] = field(default_factory=list)
    external_consensus_snapshots: list[Record] = field(default_factory=list)

    @property
    def category_counts(self) -> dict[str, int]:
        return {
            "competitions": len(self.competitions),
            "seasons": len(self.seasons),
            "teams": len(self.teams),
            "players": len(self.players),
            "team_memberships": len(self.team_memberships),
            "player_values": len(self.player_values),
            "player_ratings": len(self.player_ratings),
            "matches": len(self.matches),
            "player_match_stats": len(self.player_match_stats),
            "team_match_stats": len(self.team_match_stats),
            "lineups": len(self.lineups),
            "lineup_players": len(self.lineup_players),
            "team_ratings": len(self.team_ratings),
            "standings_snapshots": len(self.standings_snapshots),
            "external_consensus_snapshots": len(self.external_consensus_snapshots),
        }

    @property
    def records_seen(self) -> int:
        return sum(self.category_counts.values())


class SourceAdapter(Protocol):
    source_key: str
    source_type: str

    def fetch(self) -> SourcePayload:
        ...


SOURCE_TYPES = {
    "fixture_sync": "fixtures",
    "result_sync": "results",
    "lineup_sync": "lineups",
    "player_value_sync": "player_values",
    "elo_sync": "ratings",
    "openfootball_worldcup": "fixtures",
    "openfootball_internationals": "results",
    "openfootball_leagues": "results",
    "statsbomb_open": "match_stats",
    "martj42_international_results": "results",
    "world_football_elo": "ratings",
    "soccerdata_fbref": "match_stats",
    "soccerdata_understat": "match_stats",
    "soccerdata_transfermarkt": "player_values",
    "soccerdata_clubelo": "ratings",
    "football_data_org": "fixtures",
    "api_football_free": "fixtures",
    "official_player_availability_provider": "availability",
    "official_lineup_provider": "lineups",
    "kaggle_public": "imports",
    "manual_public_import": "imports",
}


def demo_team_ratings() -> list[Record]:
    base_rating = 1725
    ratings: list[Record] = []
    for index, team_source_id in enumerate(DEMO_TEAM_PLAYER_CONFIG, start=1):
        ratings.append(
            {
                "source": DEMO_SOURCE,
                "team_source_id": team_source_id,
                "as_of_date": "2026-06-01T00:00:00Z",
                "rating_type": "seed_elo",
                "rating_value": base_rating + index * 18,
                "uncertainty": 75.0,
                "model_version": "demo_seed_v0",
                "metadata_json": {"source_key": "elo_sync"},
            }
        )
    return ratings


@dataclass(frozen=True)
class WorldCup2026FixtureAdapter:
    source_key: str

    @property
    def source_type(self) -> str:
        return SOURCE_TYPES[self.source_key]

    def fetch(self) -> SourcePayload:
        from app.ingestion.worldcup import build_worldcup_2026_payload

        return build_worldcup_2026_payload()


@dataclass(frozen=True)
class DemoSourceAdapter:
    source_key: str

    @property
    def source_type(self) -> str:
        return SOURCE_TYPES[self.source_key]

    def fetch(self) -> SourcePayload:
        if self.source_key in {"fixture_sync", "result_sync"}:
            return SourcePayload(
                competitions=list(DEMO_COMPETITIONS),
                seasons=list(DEMO_SEASONS),
                teams=list(DEMO_TEAMS),
                matches=list(DEMO_MATCHES),
            )
        if self.source_key == "lineup_sync":
            return SourcePayload(
                competitions=list(DEMO_COMPETITIONS),
                seasons=list(DEMO_SEASONS),
                teams=list(DEMO_TEAMS),
                players=list(DEMO_PLAYERS),
                team_memberships=list(DEMO_TEAM_MEMBERSHIPS),
                matches=list(DEMO_MATCHES),
                lineups=list(DEMO_LINEUPS),
                lineup_players=list(DEMO_LINEUP_PLAYERS),
            )
        if self.source_key == "player_value_sync":
            return SourcePayload(
                teams=list(DEMO_TEAMS),
                players=list(DEMO_PLAYERS),
                team_memberships=list(DEMO_TEAM_MEMBERSHIPS),
                player_values=list(DEMO_PLAYER_VALUES),
            )
        if self.source_key == "elo_sync":
            return SourcePayload(
                teams=list(DEMO_TEAMS),
                team_ratings=demo_team_ratings(),
            )
        raise ValueError(f"Unsupported demo source key: {self.source_key}")


@dataclass(frozen=True)
class PublicFreeSourceAdapter:
    source_key: str

    @property
    def source_type(self) -> str:
        return SOURCE_TYPES[self.source_key]

    def fetch(self) -> SourcePayload:
        from app.ingestion.public_sources import build_provider_payload

        return build_provider_payload(self.source_key)


def registered_source_keys() -> list[str]:
    return sorted(SOURCE_TYPES)


def get_source_adapter(source_key: str) -> SourceAdapter:
    if source_key not in SOURCE_TYPES:
        raise ValueError(f"Unknown source sync key: {source_key}")
    if source_key in {"fixture_sync", "result_sync"}:
        return WorldCup2026FixtureAdapter(source_key=source_key)
    if source_key not in {
        "lineup_sync",
        "player_value_sync",
        "elo_sync",
    }:
        return PublicFreeSourceAdapter(source_key=source_key)
    return DemoSourceAdapter(source_key=source_key)
