from __future__ import annotations

import json
from pathlib import Path

from wc26.data.aliases import canonical_team_name, canonical_team_slug
from wc26.data.stage7 import (
    NormalizedStage7Data,
    audit_normalized_data,
    default_national_training_matches,
    detect_duplicate_matches,
    normalize_documents,
    normalize_stage7,
    parse_football_txt,
)
from wc26.data.storage import read_table


def test_target_encoding_for_completed_historical_matches() -> None:
    data = normalize_documents(
        [
            (
                "worldcup",
                "worldcup_2022.json",
                {
                    "name": "World Cup 2022",
                    "matches": [
                        {
                            "round": "Matchday 1",
                            "date": "2022-11-20",
                            "time": "19:00",
                            "team1": "Qatar",
                            "team2": "Ecuador",
                            "score": {"ft": [0, 2]},
                            "group": "Group A",
                            "ground": "Al Bayt Stadium, Al Khor",
                        },
                        {
                            "round": "Final",
                            "date": "2022-12-18",
                            "team1": "Argentina",
                            "team2": "France",
                            "score": {"ft": [3, 3]},
                            "ground": "Lusail Stadium, Lusail",
                        },
                    ],
                },
            )
        ]
    )

    targets = {match["source_match_id"]: match["target_wdl"] for match in data.matches}

    assert targets["worldcup_2022_2022_11_20_qatar_ecuador"] == "A"
    assert targets["worldcup_2022_2022_12_18_argentina_france"] == "D"


def test_wc26_scheduled_fixture_preserves_group_and_host_country_neutral_site() -> None:
    data = normalize_documents(
        [
            (
                "worldcup",
                "worldcup_2026.json",
                {
                    "name": "World Cup 2026",
                    "matches": [
                        {
                            "round": "Matchday 1",
                            "date": "2026-06-11",
                            "time": "13:00 UTC-6",
                            "team1": "Mexico",
                            "team2": "South Africa",
                            "group": "Group A",
                            "ground": "Mexico City",
                        }
                    ],
                },
            )
        ]
    )

    match = data.matches[0]

    assert match["status"] == "scheduled"
    assert match["target_wdl"] is None
    assert match["round"] == "Matchday 1"
    assert match["stage"] == "Group A"
    assert match["group"] == "Group A"
    assert match["is_neutral_site"] is True
    assert match["venue_type"] == "host_country_neutral"
    assert match["host_country_match_flag"] is True
    assert match["venue_country_code"] == "MEX"


def test_aliases_canonicalize_common_country_names() -> None:
    assert canonical_team_name("USA") == "United States"
    assert canonical_team_name("Côte d'Ivoire") == "Ivory Coast"
    assert canonical_team_name("Korea Republic") == "South Korea"
    assert canonical_team_slug("USA") == canonical_team_slug("United States")
    assert canonical_team_slug("Côte d'Ivoire") == canonical_team_slug("Ivory Coast")
    assert canonical_team_slug("Korea Republic") == canonical_team_slug("South Korea")


def test_duplicate_detection_uses_canonical_aliases() -> None:
    data = NormalizedStage7Data(
        competitions=[],
        seasons=[],
        teams=[],
        venues=[],
        matches=[
            {
                "match_id": "m1",
                "match_date_utc": "2026-06-15T20:00:00+00:00",
                "home_team_id": "team_united_states_nat",
                "away_team_id": "team_south_korea_nat",
            },
            {
                "match_id": "m2",
                "match_date_utc": "2026-06-15T20:00:00+00:00",
                "home_team_id": "team_united_states_nat",
                "away_team_id": "team_south_korea_nat",
            },
        ],
        source_entity_mappings=[],
        source_sync_runs=[],
    )

    duplicates = detect_duplicate_matches(data.matches)

    assert duplicates == [
        {
            "match_ids": ["m1", "m2"],
            "match_date_utc": "2026-06-15T20:00:00+00:00",
            "home_team_id": "team_united_states_nat",
            "away_team_id": "team_south_korea_nat",
        }
    ]


def test_club_matches_are_excluded_from_default_national_training_data() -> None:
    data = normalize_documents(
        [
            (
                "internationals",
                "internationals_2024.json",
                {
                    "name": "International Results 2024",
                    "matches": [
                        {
                            "round": "Friendly",
                            "date": "2024-03-23",
                            "team1": "USA",
                            "team2": "Korea Republic",
                            "score": [2, 1],
                        }
                    ],
                },
            ),
            (
                "leagues",
                "en.1_2024_25.json",
                {
                    "name": "English Premier League 2024/25",
                    "matches": [
                        {
                            "round": "Matchday 1",
                            "date": "2024-08-17",
                            "team1": "Arsenal FC",
                            "team2": "Wolverhampton Wanderers FC",
                            "score": {"ft": [2, 0]},
                        }
                    ],
                },
            ),
        ]
    )

    league_match = next(match for match in data.matches if match["source"] == "leagues")
    training_matches = default_national_training_matches(data.matches)

    assert league_match["team_type"] == "club"
    assert league_match["competition_type"] == "league"
    assert [match["team_type"] for match in training_matches] == ["national"]


def test_offline_stage7_normalize_and_audit_writes_readable_tables(tmp_path: Path) -> None:
    raw_root = tmp_path / "data" / "raw" / "stage7"
    (raw_root / "worldcup").mkdir(parents=True)
    (raw_root / "internationals").mkdir()
    (raw_root / "leagues").mkdir()
    (raw_root / "worldcup" / "worldcup_2026.json").write_text(
        json.dumps(
            {
                "name": "World Cup 2026",
                "matches": [
                    {
                        "round": "Matchday 1",
                        "date": "2026-06-11",
                        "time": "13:00 UTC-6",
                        "team1": "Mexico",
                        "team2": "South Africa",
                        "group": "Group A",
                        "ground": "Mexico City",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (raw_root / "internationals" / "sample.json").write_text(
        json.dumps(
            {
                "name": "International Results 2024",
                "matches": [
                    {
                        "round": "FIFA World Cup qualification",
                        "date": "2024-10-10",
                        "team1": "USA",
                        "team2": "Korea Republic",
                        "score": [1, 1],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (raw_root / "leagues" / "en.1_2024_25.json").write_text(
        json.dumps(
            {
                "name": "English Premier League 2024/25",
                "matches": [
                    {
                        "round": "Matchday 1",
                        "date": "2024-08-17",
                        "team1": "Arsenal FC",
                        "team2": "Wolverhampton Wanderers FC",
                        "score": {"ft": [2, 0]},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    data = normalize_stage7(data_root=tmp_path / "data")
    audit = audit_normalized_data(data)
    matches = read_table(tmp_path / "data" / "interim" / "stage7" / "matches.parquet")

    assert len(matches) == 3
    assert audit["scheduled_wc26_fixtures"] == 1
    assert audit["completed_historic_matches"] == 2
    assert audit["source_counts"] == {"internationals": 1, "leagues": 1, "worldcup": 1}
    assert (tmp_path / "data" / "interim" / "stage7" / "teams.parquet").exists()


def test_champions_league_football_txt_layout_is_parsed() -> None:
    parsed = parse_football_txt(
        """
= UEFA Champions League 2025/26

▪ League, Matchday 1
  Tue Sep 16 2025
    18:45  Athletic Club (ESP)     v Arsenal FC (ENG)         0-2 (0-0)
           PSV (NED)               v Royale Union Saint-Gilloise (BEL)  1-3 (0-2)
""",
        "champions_league_2025_26.txt",
    )

    assert parsed["name"] == "UEFA Champions League 2025/26"
    assert parsed["matches"] == [
        {
            "round": "League, Matchday 1",
            "date": "2025-09-16",
            "team1": "Athletic Club",
            "team2": "Arsenal FC",
            "score": [0, 2],
        },
        {
            "round": "League, Matchday 1",
            "date": "2025-09-16",
            "team1": "PSV",
            "team2": "Royale Union Saint-Gilloise",
            "score": [1, 3],
        },
    ]
