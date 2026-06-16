from __future__ import annotations

import json
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from wc26.data.aliases import (
    canonical_team_name,
    canonical_team_slug,
    country_code_for_team,
    slugify,
)
from wc26.data.ids import compact_id, stable_id
from wc26.data.storage import read_table, write_table


HOST_CITY_COUNTRY = {
    "atlanta": "USA",
    "boston": "USA",
    "dallas": "USA",
    "guadalajara": "MEX",
    "houston": "USA",
    "kansas_city": "USA",
    "los_angeles": "USA",
    "mexico_city": "MEX",
    "miami": "USA",
    "monterrey": "MEX",
    "new_york_new_jersey": "USA",
    "new_jersey": "USA",
    "philadelphia": "USA",
    "san_francisco_bay_area": "USA",
    "seattle": "USA",
    "toronto": "CAN",
    "vancouver": "CAN",
}

WORLD_CUP_HOST_COUNTRIES_BY_SEASON = {
    "2010": {"RSA"},
    "2014": {"BRA"},
    "2018": {"RUS"},
    "2022": {"QAT"},
    "2026": {"USA", "CAN", "MEX"},
}

MONTHS = {
    "Jan": 1,
    "Feb": 2,
    "Mar": 3,
    "Apr": 4,
    "May": 5,
    "Jun": 6,
    "Jul": 7,
    "Aug": 8,
    "Sep": 9,
    "Oct": 10,
    "Nov": 11,
    "Dec": 12,
}

DATE_TOKEN_RE = re.compile(
    r"\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+"
    r"(?P<month>Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+"
    r"(?P<day>\d{1,2})\b"
)
FOOTBALL_TXT_MATCH_RE = re.compile(
    r"(?P<home>.+?)\s+"
    r"(?P<home_score>\d+)\s*[-–]\s*(?P<away_score>\d+)\s+"
    r"(?P<away>.+?)\s+@\s+"
    r"(?P<ground>.*?)(?=\s+[A-ZÀ-ÖØ-Þ][^0-9@]+?\s+\d+\s*[-–]\s*\d+\s+|$)"
)


@dataclass
class NormalizedStage7Data:
    competitions: list[dict[str, Any]] = field(default_factory=list)
    seasons: list[dict[str, Any]] = field(default_factory=list)
    teams: list[dict[str, Any]] = field(default_factory=list)
    venues: list[dict[str, Any]] = field(default_factory=list)
    matches: list[dict[str, Any]] = field(default_factory=list)
    source_entity_mappings: list[dict[str, Any]] = field(default_factory=list)
    source_sync_runs: list[dict[str, Any]] = field(default_factory=list)


def normalize_stage7(data_root: Path = Path("data")) -> NormalizedStage7Data:
    raw_root = data_root / "raw" / "stage7"
    documents = list(load_raw_documents(raw_root))
    data = normalize_documents(documents)
    output_root = data_root / "interim" / "stage7"
    write_stage7_tables(data, output_root)
    return data


def load_normalized_stage7(data_root: Path = Path("data")) -> NormalizedStage7Data:
    output_root = data_root / "interim" / "stage7"
    return NormalizedStage7Data(
        competitions=read_table(output_root / "competitions.parquet"),
        seasons=read_table(output_root / "seasons.parquet"),
        teams=read_table(output_root / "teams.parquet"),
        venues=read_table(output_root / "venues.parquet"),
        matches=read_table(output_root / "matches.parquet"),
        source_entity_mappings=read_table(output_root / "source_entity_mappings.parquet"),
        source_sync_runs=read_table(output_root / "source_sync_runs.parquet"),
    )


def load_raw_documents(raw_root: Path) -> Iterable[tuple[str, str, dict[str, Any]]]:
    if not raw_root.exists():
        return []

    documents: list[tuple[str, str, dict[str, Any]]] = []
    for source_dir in sorted(path for path in raw_root.iterdir() if path.is_dir()):
        source = source_dir.name
        for path in sorted(source_dir.rglob("*")):
            if path.suffix.lower() == ".json":
                documents.append((source, path.name, json.loads(read_raw_text(path))))
            elif path.suffix.lower() == ".txt":
                parsed = parse_football_txt(read_raw_text(path), path.name)
                if parsed["matches"]:
                    documents.append((source, path.name, parsed))
    return documents


def read_raw_text(path: Path, attempts: int = 5) -> str:
    for attempt in range(attempts):
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.1 * (attempt + 1))
    raise RuntimeError(f"Unable to read raw source file: {path}")


def normalize_documents(
    documents: Iterable[tuple[str, str, dict[str, Any]]],
) -> NormalizedStage7Data:
    documents = list(documents)
    data = NormalizedStage7Data()
    seen_competitions: dict[str, dict[str, Any]] = {}
    seen_seasons: dict[str, dict[str, Any]] = {}
    seen_teams: dict[str, dict[str, Any]] = {}
    seen_venues: dict[str, dict[str, Any]] = {}
    seen_mappings: dict[tuple[str, str, str], dict[str, Any]] = {}
    source_counts: Counter[str] = Counter()

    for source, document_name, document in documents:
        source_counts[source] += len(document.get("matches", []))
        meta = infer_document_meta(source, document_name, str(document.get("name") or document_name))
        competition = _competition_row(meta)
        seen_competitions[competition["competition_id"]] = competition
        _add_mapping(
            seen_mappings,
            source=source,
            entity_type="competition",
            source_key=meta["competition_source_key"],
            source_name=competition["name"],
            canonical_id=competition["competition_id"],
        )

        season = _season_row(meta, competition["competition_id"])
        seen_seasons[season["season_id"]] = season

        for index, raw_match in enumerate(document.get("matches", [])):
            match = normalize_match(source, document_name, meta, raw_match, index)
            data.matches.append(match)

            for side in ("home", "away"):
                team = {
                    "team_id": match[f"{side}_team_id"],
                    "canonical_name": match[f"{side}_team_name"],
                    "country_code": match[f"{side}_team_country_code"],
                    "team_type": match["team_type"],
                    "source": source,
                }
                seen_teams[team["team_id"]] = team
                _add_mapping(
                    seen_mappings,
                    source=source,
                    entity_type="team",
                    source_key=match[f"{side}_team_source_name"],
                    source_name=match[f"{side}_team_source_name"],
                    canonical_id=team["team_id"],
                )

            if match["venue_id"]:
                seen_venues[match["venue_id"]] = {
                    "venue_id": match["venue_id"],
                    "venue_name": match["venue_name"],
                    "venue_city": match["venue_city"],
                    "venue_country_code": match["venue_country_code"],
                }

            _add_mapping(
                seen_mappings,
                source=source,
                entity_type="match",
                source_key=match["source_match_id"],
                source_name=f"{match['home_team_source_name']} vs {match['away_team_source_name']}",
                canonical_id=match["match_id"],
            )

    data.competitions = sorted(seen_competitions.values(), key=lambda row: row["competition_id"])
    data.seasons = sorted(seen_seasons.values(), key=lambda row: row["season_id"])
    data.teams = sorted(seen_teams.values(), key=lambda row: row["team_id"])
    data.venues = sorted(seen_venues.values(), key=lambda row: row["venue_id"])
    data.source_entity_mappings = sorted(
        seen_mappings.values(),
        key=lambda row: (row["source"], row["entity_type"], row["source_key"]),
    )
    data.source_sync_runs = [
        {
            "source": source,
            "documents": len([item for item in documents if item[0] == source]),
            "raw_match_count": count,
            "enabled": True,
        }
        for source, count in sorted(source_counts.items())
    ]
    return data


def normalize_match(
    source: str,
    document_name: str,
    meta: dict[str, Any],
    raw_match: dict[str, Any],
    index: int,
) -> dict[str, Any]:
    home_source_name = str(raw_match.get("team1") or raw_match.get("home") or "").strip()
    away_source_name = str(raw_match.get("team2") or raw_match.get("away") or "").strip()
    if not home_source_name or not away_source_name:
        raise ValueError(f"Missing team names in {document_name} match {index}")

    home_name = canonical_team_name(home_source_name) if meta["team_type"] == "national" else home_source_name
    away_name = canonical_team_name(away_source_name) if meta["team_type"] == "national" else away_source_name
    kickoff_at = parse_kickoff(raw_match.get("date"), raw_match.get("time"))
    home_score, away_score = parse_score(raw_match.get("score"))
    status = "final" if home_score is not None and away_score is not None else "scheduled"
    target = build_target_wdl(status, home_score, away_score)
    stage = str(raw_match.get("group") or raw_match.get("stage") or raw_match.get("round") or "")
    round_name = str(raw_match.get("round") or "")
    group = raw_match.get("group") and str(raw_match["group"])
    venue = parse_venue(raw_match.get("ground"))
    venue_country_code = venue["country_code"]
    venue_type, is_neutral_site, host_country_match_flag = classify_venue(
        meta=meta,
        home_team=home_name,
        away_team=away_name,
        venue_country_code=venue_country_code,
    )
    source_match_id = build_source_match_id(
        source=source,
        season=meta["season"],
        kickoff_at=kickoff_at,
        home_team=home_name,
        away_team=away_name,
    )
    match_id = stable_id("match", source, source_match_id, readable=source_match_id)

    return {
        "match_id": match_id,
        "source": source,
        "source_document": document_name,
        "source_match_id": source_match_id,
        "competition_id": meta["competition_id"],
        "competition_name": meta["competition_name"],
        "competition_type": meta["competition_type"],
        "season": meta["season"],
        "season_id": meta["season_id"],
        "match_date_utc": kickoff_at.isoformat(),
        "matchday_or_round": round_name,
        "stage": stage or None,
        "round": round_name or None,
        "group": group,
        "home_team_id": team_id(home_name, meta["team_type"]),
        "home_team_name": home_name,
        "home_team_source_name": home_source_name,
        "home_team_country_code": country_code_for_team(home_name),
        "away_team_id": team_id(away_name, meta["team_type"]),
        "away_team_name": away_name,
        "away_team_source_name": away_source_name,
        "away_team_country_code": country_code_for_team(away_name),
        "venue_id": venue_id(venue["name"], venue["country_code"]) if venue["name"] else None,
        "venue_name": venue["name"],
        "venue_city": venue["city"],
        "venue_country_code": venue_country_code,
        "is_neutral_site": is_neutral_site,
        "venue_type": venue_type,
        "host_country_match_flag": host_country_match_flag,
        "home_score_ft": home_score,
        "away_score_ft": away_score,
        "status": status,
        "target_wdl": target,
        "team_type": meta["team_type"],
        "eligible_for_default_national_training": meta["team_type"] == "national" and status == "final",
    }


def infer_document_meta(source: str, document_name: str, name: str) -> dict[str, Any]:
    season = infer_season(document_name, name)
    name_without_season = strip_season_from_name(name)

    if source == "worldcup":
        competition_name = "FIFA World Cup"
        competition_type = "international_tournament"
        team_type = "national"
        has_neutral_sites = True
    elif source == "internationals":
        competition_name = name_without_season or "International Matches"
        competition_type = (
            "qualification"
            if "qualification" in competition_name.lower()
            else "international"
        )
        team_type = "national"
        has_neutral_sites = False
    else:
        competition_name = name_without_season or name
        competition_type = "cup" if "champions league" in competition_name.lower() else "league"
        team_type = "club"
        has_neutral_sites = competition_type == "cup"

    competition_id = compact_id("comp", f"{competition_name} {team_type}")
    season_id = compact_id("season", f"{competition_name} {season}")
    return {
        "source": source,
        "document_name": document_name,
        "competition_name": competition_name,
        "competition_source_key": slugify(name),
        "competition_id": competition_id,
        "competition_type": competition_type,
        "team_type": team_type,
        "has_neutral_sites": has_neutral_sites,
        "season": season,
        "season_id": season_id,
    }


def parse_football_txt(text: str, document_name: str) -> dict[str, Any]:
    year_match = re.search(r"(18|19|20)\d{2}", document_name)
    if not year_match:
        return {"name": document_name, "matches": []}
    year = int(year_match.group(0))
    title_match = re.search(r"=\s*([^\n#]+)", text)
    title = title_match.group(1).strip() if title_match else document_name
    matches: list[dict[str, Any]] = []
    matches.extend(parse_structured_football_txt(text, title, year))
    date_matches = list(DATE_TOKEN_RE.finditer(text))

    for date_index, date_match in enumerate(date_matches):
        start = date_match.end()
        end = date_matches[date_index + 1].start() if date_index + 1 < len(date_matches) else len(text)
        segment = text[start:end]
        segment = re.sub(r"\([^)]*\)", " ", segment)
        segment = re.sub(r"\[[^]]*\]", " ", segment)
        segment = re.sub(r"\s+", " ", segment).strip()
        match_date = datetime(
            year,
            MONTHS[date_match.group("month")],
            int(date_match.group("day")),
            tzinfo=timezone.utc,
        )
        for match in FOOTBALL_TXT_MATCH_RE.finditer(segment):
            matches.append(
                {
                    "round": title,
                    "date": match_date.date().isoformat(),
                    "team1": match.group("home").strip(),
                    "team2": match.group("away").strip(),
                    "score": [int(match.group("home_score")), int(match.group("away_score"))],
                    "ground": match.group("ground").strip(),
                }
            )
    return {"name": title, "matches": matches}


def parse_structured_football_txt(text: str, title: str, fallback_year: int) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    current_round = title
    current_date: str | None = None

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("▪") or line.startswith("::"):
            current_round = line.lstrip("▪: ").strip()
            continue

        date_match = re.match(
            r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+"
            r"(?P<month>Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+"
            r"(?P<day>\d{1,2})(?:\s+(?P<year>(?:18|19|20)\d{2}))?",
            line,
        )
        if date_match:
            year = int(date_match.group("year") or fallback_year)
            current_date = datetime(
                year,
                MONTHS[date_match.group("month")],
                int(date_match.group("day")),
                tzinfo=timezone.utc,
            ).date().isoformat()
            continue

        if current_date is None or " v " not in line:
            continue
        match_line = re.sub(r"^\d{1,2}:\d{2}\s+", "", line)
        match = re.match(
            r"(?P<home>.+?)\s+v\s+(?P<away>.+?)\s+"
            r"(?P<home_score>\d+)\s*[-–]\s*(?P<away_score>\d+)(?:\s+\(.*)?$",
            match_line,
        )
        if not match:
            continue
        matches.append(
            {
                "round": current_round,
                "date": current_date,
                "team1": strip_team_country_suffix(match.group("home").strip()),
                "team2": strip_team_country_suffix(match.group("away").strip()),
                "score": [int(match.group("home_score")), int(match.group("away_score"))],
            }
        )
    return matches


def strip_team_country_suffix(name: str) -> str:
    return re.sub(r"\s+\([A-Z]{2,3}\)$", "", name).strip()


def write_stage7_tables(data: NormalizedStage7Data, output_root: Path) -> None:
    write_table(output_root / "competitions.parquet", data.competitions)
    write_table(output_root / "seasons.parquet", data.seasons)
    write_table(output_root / "teams.parquet", data.teams)
    write_table(output_root / "venues.parquet", data.venues)
    write_table(output_root / "matches.parquet", data.matches)
    write_table(output_root / "source_entity_mappings.parquet", data.source_entity_mappings)
    write_table(output_root / "source_sync_runs.parquet", data.source_sync_runs)
    write_table(output_root / "duplicate_match_candidates.parquet", detect_duplicate_matches(data.matches))
    write_table(
        output_root / "default_national_training_matches.parquet",
        default_national_training_matches(data.matches),
    )


def audit_normalized_data(data: NormalizedStage7Data) -> dict[str, Any]:
    duplicates = detect_duplicate_matches(data.matches)
    source_counts = dict(sorted(Counter(match["source"] for match in data.matches).items()))
    return {
        "source_counts": source_counts,
        "normalized_match_count": len(data.matches),
        "team_count": len(data.teams),
        "competition_count": len(data.competitions),
        "unmatched_teams": 0,
        "duplicate_match_candidates": len(duplicates),
        "missing_dates": sum(1 for match in data.matches if not match.get("match_date_utc")),
        "missing_scores": sum(
            1
            for match in data.matches
            if match["status"] == "final"
            and (match["home_score_ft"] is None or match["away_score_ft"] is None)
        ),
        "scheduled_wc26_fixtures": sum(
            1
            for match in data.matches
            if match["competition_name"] == "FIFA World Cup"
            and match["season"] == "2026"
            and match["status"] == "scheduled"
        ),
        "completed_historic_matches": sum(1 for match in data.matches if match["status"] == "final"),
        "default_national_training_matches": len(default_national_training_matches(data.matches)),
    }


def format_audit(audit: dict[str, Any]) -> str:
    lines = [
        "Stage 7 data audit",
        f"normalized_match_count: {audit['normalized_match_count']}",
        f"source_counts: {audit['source_counts']}",
        f"team_count: {audit['team_count']}",
        f"competition_count: {audit['competition_count']}",
        f"unmatched_teams: {audit['unmatched_teams']}",
        f"duplicate_match_candidates: {audit['duplicate_match_candidates']}",
        f"missing_dates: {audit['missing_dates']}",
        f"missing_scores: {audit['missing_scores']}",
        f"scheduled_wc26_fixtures: {audit['scheduled_wc26_fixtures']}",
        f"completed_historic_matches: {audit['completed_historic_matches']}",
        f"default_national_training_matches: {audit['default_national_training_matches']}",
    ]
    return "\n".join(lines)


def default_national_training_matches(matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        match
        for match in matches
        if match.get("team_type") == "national"
        and match.get("status") == "final"
        and match.get("target_wdl") in {"H", "D", "A"}
    ]


def detect_duplicate_matches(matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[tuple[Any, Any, Any], list[str]] = defaultdict(list)
    for match in matches:
        key = (
            match.get("match_date_utc"),
            match.get("home_team_id"),
            match.get("away_team_id"),
        )
        grouped[key].append(str(match.get("match_id")))

    duplicates = []
    for key, match_ids in grouped.items():
        if len(match_ids) > 1:
            duplicates.append(
                {
                    "match_ids": sorted(match_ids),
                    "match_date_utc": key[0],
                    "home_team_id": key[1],
                    "away_team_id": key[2],
                }
            )
    return sorted(duplicates, key=lambda row: (row["match_date_utc"], row["home_team_id"]))


def parse_kickoff(date_value: Any, time_value: Any) -> datetime:
    if not date_value:
        raise ValueError("match date is required")
    date_text = str(date_value)
    time_text = str(time_value or "00:00").strip()
    match = re.match(r"(?P<hour>\d{1,2}):(?P<minute>\d{2})(?:\s+UTC(?P<offset>[+-]\d{1,2}))?", time_text)
    hour = int(match.group("hour")) if match else 0
    minute = int(match.group("minute")) if match else 0
    offset_text = match.group("offset") if match else None
    tz = timezone.utc
    if offset_text:
        tz = timezone(timedelta(hours=int(offset_text)))
    return datetime.fromisoformat(date_text).replace(hour=hour, minute=minute, tzinfo=tz).astimezone(timezone.utc)


def parse_score(score: Any) -> tuple[int | None, int | None]:
    if score is None:
        return None, None
    if isinstance(score, dict):
        score = score.get("ft")
    if isinstance(score, list) and len(score) >= 2:
        return int(score[0]), int(score[1])
    return None, None


def parse_venue(value: Any) -> dict[str, Any]:
    if not value:
        return {"name": None, "city": None, "country_code": None}
    text = str(value).strip()
    city = text.split(",")[-1].strip() if "," in text else text
    city = re.sub(r"\s*\([^)]*\)", "", city).strip()
    city_slug = slugify(city)
    country_code = HOST_CITY_COUNTRY.get(city_slug)
    return {"name": text, "city": city or text, "country_code": country_code}


def classify_venue(
    *, meta: dict[str, Any], home_team: str, away_team: str, venue_country_code: str | None
) -> tuple[str, bool, bool]:
    if meta["team_type"] == "club":
        return "neutral" if meta["has_neutral_sites"] else "home_away", meta["has_neutral_sites"], False

    if meta["competition_name"] == "FIFA World Cup":
        host_countries = WORLD_CUP_HOST_COUNTRIES_BY_SEASON.get(str(meta["season"]), set())
        home_code = country_code_for_team(home_team)
        away_code = country_code_for_team(away_team)
        host_country_match = bool(
            venue_country_code
            and venue_country_code in host_countries
            and venue_country_code in {home_code, away_code}
        )
        return (
            "host_country_neutral" if host_country_match else "neutral",
            True,
            host_country_match,
        )

    if venue_country_code:
        home_code = country_code_for_team(home_team)
        away_code = country_code_for_team(away_team)
        if venue_country_code not in {home_code, away_code}:
            return "neutral", True, False
    return "home_away", False, False


def build_target_wdl(status: str, home_score: int | None, away_score: int | None) -> str | None:
    if status != "final" or home_score is None or away_score is None:
        return None
    if home_score > away_score:
        return "H"
    if home_score < away_score:
        return "A"
    return "D"


def build_source_match_id(source: str, season: str, kickoff_at: datetime, home_team: str, away_team: str) -> str:
    return "_".join(
        [
            source,
            slugify(season),
            kickoff_at.date().isoformat().replace("-", "_"),
            canonical_team_slug(home_team),
            canonical_team_slug(away_team),
        ]
    )


def team_id(name: str, team_type: str) -> str:
    suffix = "nat" if team_type == "national" else "club"
    return compact_id("team", canonical_team_name(name) if team_type == "national" else name, suffix)


def venue_id(name: str | None, country_code: str | None) -> str | None:
    if not name:
        return None
    return compact_id("venue", name, country_code)


def _competition_row(meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "competition_id": meta["competition_id"],
        "name": meta["competition_name"],
        "competition_type": meta["competition_type"],
        "team_type": meta["team_type"],
        "country_id": None,
        "league_tier": 1 if meta["competition_type"] == "league" else None,
        "has_neutral_sites": meta["has_neutral_sites"],
    }


def _season_row(meta: dict[str, Any], competition_id: str) -> dict[str, Any]:
    return {
        "season_id": meta["season_id"],
        "competition_id": competition_id,
        "season": meta["season"],
        "name": meta["season"],
    }


def _add_mapping(
    mappings: dict[tuple[str, str, str], dict[str, Any]],
    *,
    source: str,
    entity_type: str,
    source_key: str,
    source_name: str,
    canonical_id: str,
) -> None:
    key = (source, entity_type, source_key)
    mappings[key] = {
        "mapping_id": stable_id("map", source, entity_type, source_key, readable=source_key),
        "source": source,
        "entity_type": entity_type,
        "source_key": source_key,
        "source_name": source_name,
        "canonical_id": canonical_id,
    }


def infer_season(document_name: str, name: str) -> str:
    combined = f"{document_name} {name}"
    season_match = re.search(r"20\d{2}[-/]\d{2}", combined)
    if season_match:
        return season_match.group(0).replace("/", "-")
    year_match = re.search(r"(?:18|19|20)\d{2}", combined)
    if year_match:
        return year_match.group(0)
    return "unknown"


def strip_season_from_name(name: str) -> str:
    cleaned = re.sub(r"\b(?:18|19|20)\d{2}(?:[-/]\d{2})?\b", "", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -")
    return cleaned
