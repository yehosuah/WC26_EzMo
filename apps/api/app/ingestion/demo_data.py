DEMO_SOURCE = "demo_seed"

DEMO_COMPETITIONS = [
    {
        "source": DEMO_SOURCE,
        "source_id": "wc26",
        "id": "comp_demo_wc26",
        "slug": "demo_wc26",
        "name": "Demo WC26",
        "country_code": "INT",
        "competition_type": "international",
        "team_type": "national",
        "has_neutral_sites": True,
    }
]

DEMO_SEASONS = [
    {
        "competition_id": "comp_demo_wc26",
        "season_key": "2026",
        "name": "2026",
        "start_date": "2026-06-01",
        "end_date": "2026-07-19",
    }
]

DEMO_TEAMS = [
    {
        "source": DEMO_SOURCE,
        "source_id": "usa",
        "canonical_name": "United States",
        "country_code": "USA",
        "team_type": "national",
    },
    {
        "source": DEMO_SOURCE,
        "source_id": "mexico",
        "canonical_name": "Mexico",
        "country_code": "MEX",
        "team_type": "national",
    },
    {
        "source": DEMO_SOURCE,
        "source_id": "canada",
        "canonical_name": "Canada",
        "country_code": "CAN",
        "team_type": "national",
    },
    {
        "source": DEMO_SOURCE,
        "source_id": "germany",
        "canonical_name": "Germany",
        "country_code": "GER",
        "team_type": "national",
    },
    {
        "source": DEMO_SOURCE,
        "source_id": "japan",
        "canonical_name": "Japan",
        "country_code": "JPN",
        "team_type": "national",
    },
    {
        "source": DEMO_SOURCE,
        "source_id": "brazil",
        "canonical_name": "Brazil",
        "country_code": "BRA",
        "team_type": "national",
    },
    {
        "source": DEMO_SOURCE,
        "canonical_name": "Springfield FC",
        "country_code": "USA",
        "team_type": "club",
    },
    {
        "source": DEMO_SOURCE,
        "canonical_name": "Springfield FC",
        "country_code": "ENG",
        "team_type": "club",
    },
]

DEMO_MATCHES = [
    {
        "source": DEMO_SOURCE,
        "source_match_id": "wc26-001",
        "competition_id": "comp_demo_wc26",
        "season_key": "2026",
        "home_team_source_id": "usa",
        "away_team_source_id": "mexico",
        "kickoff_at": "2026-06-03T19:00:00Z",
        "stage": "Group Stage",
        "round": "Matchday 1",
        "status": "final",
        "home_score_ft": 2,
        "away_score_ft": 1,
        "is_neutral_site": True,
        "venue_type": "neutral",
        "venue_name": "MetLife Stadium",
        "venue_city": "East Rutherford",
        "venue_country_code": "USA",
    },
    {
        "source": DEMO_SOURCE,
        "source_match_id": "wc26-002",
        "competition_id": "comp_demo_wc26",
        "season_key": "2026",
        "home_team_source_id": "canada",
        "away_team_source_id": "germany",
        "kickoff_at": "2026-06-04T21:00:00Z",
        "stage": "Group Stage",
        "round": "Matchday 1",
        "status": "final",
        "home_score_ft": 1,
        "away_score_ft": 1,
        "is_neutral_site": True,
        "venue_type": "neutral",
        "venue_name": "BMO Field",
        "venue_city": "Toronto",
        "venue_country_code": "CAN",
    },
    {
        "source": DEMO_SOURCE,
        "source_match_id": "wc26-003",
        "competition_id": "comp_demo_wc26",
        "season_key": "2026",
        "home_team_source_id": "japan",
        "away_team_source_id": "brazil",
        "kickoff_at": "2026-06-05T22:00:00Z",
        "stage": "Group Stage",
        "round": "Matchday 1",
        "status": "final",
        "home_score_ft": 0,
        "away_score_ft": 2,
        "is_neutral_site": True,
        "venue_type": "neutral",
        "venue_name": "SoFi Stadium",
        "venue_city": "Inglewood",
        "venue_country_code": "USA",
    },
    {
        "source": DEMO_SOURCE,
        "source_match_id": "wc26-004",
        "competition_id": "comp_demo_wc26",
        "season_key": "2026",
        "home_team_source_id": "usa",
        "away_team_source_id": "germany",
        "kickoff_at": "2026-06-20T19:00:00Z",
        "stage": "Group Stage",
        "round": "Matchday 2",
        "status": "scheduled",
        "home_score_ft": None,
        "away_score_ft": None,
        "is_neutral_site": True,
        "venue_type": "host_country_neutral",
        "venue_name": "AT&T Stadium",
        "venue_city": "Arlington",
        "venue_country_code": "USA",
    },
    {
        "source": DEMO_SOURCE,
        "source_match_id": "wc26-005",
        "competition_id": "comp_demo_wc26",
        "season_key": "2026",
        "home_team_source_id": "mexico",
        "away_team_source_id": "canada",
        "kickoff_at": "2026-06-21T20:00:00Z",
        "stage": "Group Stage",
        "round": "Matchday 2",
        "status": "scheduled",
        "home_score_ft": None,
        "away_score_ft": None,
        "is_neutral_site": True,
        "venue_type": "neutral",
        "venue_name": "Estadio Azteca",
        "venue_city": "Mexico City",
        "venue_country_code": "MEX",
    },
    {
        "source": DEMO_SOURCE,
        "source_match_id": "wc26-006",
        "competition_id": "comp_demo_wc26",
        "season_key": "2026",
        "home_team_source_id": "brazil",
        "away_team_source_id": "japan",
        "kickoff_at": "2026-06-22T23:00:00Z",
        "stage": "Group Stage",
        "round": "Matchday 2",
        "status": "scheduled",
        "home_score_ft": None,
        "away_score_ft": None,
        "is_neutral_site": True,
        "venue_type": "neutral",
        "venue_name": "Lumen Field",
        "venue_city": "Seattle",
        "venue_country_code": "USA",
    },
]

DEMO_TEAM_PLAYER_CONFIG = {
    "usa": ("United States", "USA"),
    "mexico": ("Mexico", "MEX"),
    "canada": ("Canada", "CAN"),
    "germany": ("Germany", "GER"),
    "japan": ("Japan", "JPN"),
    "brazil": ("Brazil", "BRA"),
}

DEMO_PLAYER_POSITIONS = [
    "GK",
    "CB",
    "CB",
    "FB",
    "FB",
    "DM",
    "CM",
    "CM",
    "Winger",
    "Winger",
    "ST",
    "GK",
    "CB",
    "AM",
    "ST",
]

DEMO_COMPLETED_TEAM_MATCHES = {
    "usa": ("wc26-001", "2026-06-03T22:30:00Z"),
    "mexico": ("wc26-001", "2026-06-03T22:30:00Z"),
    "canada": ("wc26-002", "2026-06-05T00:30:00Z"),
    "germany": ("wc26-002", "2026-06-05T00:30:00Z"),
    "japan": ("wc26-003", "2026-06-05T23:30:00Z"),
    "brazil": ("wc26-003", "2026-06-05T23:30:00Z"),
}

DEMO_MISSING_VALUE_PLAYERS = {
    "usa_01",
    "germany_09",
}

DEMO_SKIP_STAT_PLAYERS = {
    "usa_01",
    "usa_12",
}


def _player_source_id(team_source_id: str, index: int) -> str:
    return f"{team_source_id}_{index:02d}"


def _player_name(team_name: str, position: str, index: int) -> str:
    return f"{team_name} {position} {index:02d}"


def _build_demo_players() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for team_source_id, (team_name, country_code) in DEMO_TEAM_PLAYER_CONFIG.items():
        for index, position in enumerate(DEMO_PLAYER_POSITIONS, start=1):
            rows.append(
                {
                    "source": DEMO_SOURCE,
                    "source_id": _player_source_id(team_source_id, index),
                    "canonical_name": _player_name(team_name, position, index),
                    "country_code": country_code,
                    "primary_position": position,
                }
            )
    return rows


def _build_demo_memberships() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for team_source_id in DEMO_TEAM_PLAYER_CONFIG:
        for index in range(1, len(DEMO_PLAYER_POSITIONS) + 1):
            rows.append(
                {
                    "source": DEMO_SOURCE,
                    "team_source_id": team_source_id,
                    "player_source_id": _player_source_id(team_source_id, index),
                    "valid_from": "2026-01-01T00:00:00Z",
                    "valid_to": None,
                    "as_of_date": "2026-01-01T00:00:00Z",
                    "squad_status": "active",
                    "shirt_number": index,
                }
            )
    return rows


def _build_demo_values() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for team_index, team_source_id in enumerate(DEMO_TEAM_PLAYER_CONFIG, start=1):
        for index, position in enumerate(DEMO_PLAYER_POSITIONS, start=1):
            source_id = _player_source_id(team_source_id, index)
            if source_id in DEMO_MISSING_VALUE_PLAYERS:
                continue
            position_multiplier = {
                "GK": 0.85,
                "CB": 0.9,
                "FB": 0.88,
                "DM": 0.95,
                "CM": 1.0,
                "AM": 1.08,
                "Winger": 1.12,
                "ST": 1.18,
            }[position]
            rows.append(
                {
                    "source": DEMO_SOURCE,
                    "team_source_id": team_source_id,
                    "player_source_id": source_id,
                    "as_of_date": "2026-05-25T00:00:00Z",
                    "market_value": round((7_000_000 + team_index * 750_000 + index * 210_000) * position_multiplier, 2),
                    "currency": "EUR",
                }
            )
    return rows


def _build_demo_player_match_stats() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for team_source_id, (match_source_id, as_of_date) in DEMO_COMPLETED_TEAM_MATCHES.items():
        for index, position in enumerate(DEMO_PLAYER_POSITIONS, start=1):
            source_id = _player_source_id(team_source_id, index)
            if source_id in DEMO_SKIP_STAT_PLAYERS:
                continue
            rows.append(
                {
                    "source": DEMO_SOURCE,
                    "match_source_id": match_source_id,
                    "team_source_id": team_source_id,
                    "player_source_id": source_id,
                    "as_of_date": as_of_date,
                    "position": position,
                    "position_group": position,
                    "is_starter": index <= 11,
                    "minutes": 90 if index <= 11 else 18,
                }
            )
    return rows


def _build_demo_lineups() -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    lineups = [
        {
            "id": "lineup_demo_future_usa_wc26_004",
            "source": DEMO_SOURCE,
            "match_source_id": "wc26-004",
            "team_source_id": "usa",
            "status": "confirmed",
            "formation": "4-3-3",
            "as_of_date": "2026-06-20T18:00:00Z",
        },
        {
            "id": "lineup_demo_postmatch_germany_wc26_004",
            "source": DEMO_SOURCE,
            "match_source_id": "wc26-004",
            "team_source_id": "germany",
            "status": "confirmed",
            "formation": "4-2-3-1",
            "as_of_date": None,
        },
    ]
    lineup_players: list[dict[str, object]] = []
    for lineup in lineups:
        team_source_id = str(lineup["team_source_id"])
        for index, position in enumerate(DEMO_PLAYER_POSITIONS[:11], start=1):
            lineup_players.append(
                {
                    "source": DEMO_SOURCE,
                    "lineup_id": lineup["id"],
                    "team_source_id": team_source_id,
                    "player_source_id": _player_source_id(team_source_id, index),
                    "is_starter": True,
                    "position": position,
                    "position_group": position,
                    "sort_order": index,
                    "minutes": None,
                }
            )
    return lineups, lineup_players


DEMO_PLAYERS = _build_demo_players()
DEMO_TEAM_MEMBERSHIPS = _build_demo_memberships()
DEMO_PLAYER_VALUES = _build_demo_values()
DEMO_PLAYER_MATCH_STATS = _build_demo_player_match_stats()
DEMO_LINEUPS, DEMO_LINEUP_PLAYERS = _build_demo_lineups()
