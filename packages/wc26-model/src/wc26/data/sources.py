from __future__ import annotations

import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


WORLDCUP_YEARS = ["2010", "2014", "2018", "2022", "2026"]
LEAGUE_SEASONS = [
    "2018-19",
    "2019-20",
    "2020-21",
    "2021-22",
    "2022-23",
    "2023-24",
    "2024-25",
    "2025-26",
]
YEAR_SEASONS = ["2018", "2019", "2020", "2021", "2022", "2023", "2024", "2025"]
TOP_LEAGUE_CODES = ["en.1", "es.1", "de.1", "it.1", "fr.1", "mx.1", "mls"]


@dataclass(frozen=True)
class Stage7Source:
    name: str
    enabled_by_default: bool
    description: str


class Stage7SourceRegistry:
    def __init__(self, sources: Iterable[Stage7Source]) -> None:
        self._sources = {source.name: source for source in sources}

    def get(self, name: str) -> Stage7Source:
        return self._sources[name]

    def resolve_names(self, requested: str) -> list[str]:
        if requested == "all":
            return [
                source.name
                for source in self._sources.values()
                if source.enabled_by_default
            ]
        if requested not in self._sources:
            raise ValueError(f"Unknown Stage 7 source: {requested}")
        return [requested]


def build_stage7_source_registry() -> Stage7SourceRegistry:
    return Stage7SourceRegistry(
        [
            Stage7Source("worldcup", True, "OpenFootball World Cup JSON"),
            Stage7Source("internationals", True, "OpenFootball internationals Football.TXT"),
            Stage7Source("leagues", True, "OpenFootball public league JSON and Champions League TXT"),
            Stage7Source("football_data", False, "Optional football-data.org API adapter"),
            Stage7Source("statsbomb", False, "Optional StatsBomb Open Data adapter"),
        ]
    )


def ingest_stage7(data_root: Path = Path("data"), source: str = "all", force: bool = False) -> dict[str, int]:
    registry = build_stage7_source_registry()
    selected = registry.resolve_names(source)
    raw_root = data_root / "raw" / "stage7"
    counts: dict[str, int] = {}
    for name in selected:
        if name == "worldcup":
            counts[name] = ingest_worldcup(raw_root / name, force=force)
        elif name == "internationals":
            counts[name] = ingest_internationals(raw_root / name, force=force)
        elif name == "leagues":
            counts[name] = ingest_leagues(raw_root / name, force=force)
        else:
            counts[name] = 0
    return counts


def ingest_worldcup(destination: Path, *, force: bool = False) -> int:
    destination.mkdir(parents=True, exist_ok=True)
    count = 0
    for year in WORLDCUP_YEARS:
        url = f"https://raw.githubusercontent.com/openfootball/worldcup.json/master/{year}/worldcup.json"
        if download_url(url, destination / f"worldcup_{year}.json", force=force):
            count += 1
    return count


def ingest_leagues(destination: Path, *, force: bool = False) -> int:
    destination.mkdir(parents=True, exist_ok=True)
    count = 0
    for season in LEAGUE_SEASONS:
        for code in TOP_LEAGUE_CODES:
            url = f"https://raw.githubusercontent.com/openfootball/football.json/master/{season}/{code}.json"
            if download_url(url, destination / f"{code}_{season.replace('-', '_')}.json", force=force):
                count += 1
    for season in YEAR_SEASONS:
        for code in ("mls", "mx.1"):
            url = f"https://raw.githubusercontent.com/openfootball/football.json/master/{season}/{code}.json"
            if download_url(url, destination / f"{code}_{season}.json", force=force):
                count += 1
    for season in LEAGUE_SEASONS:
        url = f"https://raw.githubusercontent.com/openfootball/champions-league/master/{season}/cl.txt"
        if download_url(url, destination / f"champions_league_{season.replace('-', '_')}.txt", force=force):
            count += 1
    return count


def ingest_internationals(destination: Path, *, force: bool = False) -> int:
    destination.mkdir(parents=True, exist_ok=True)
    index_text = fetch_text(
        "https://raw.githubusercontent.com/openfootball/internationals/master/TOURNAMENTS_BY_YEAR.md"
    )
    count = 0
    for label, relative_path in international_links(index_text):
        year = int(relative_path.split("/")[-1][:4])
        if year < 2018 or year > 2026:
            continue
        filename = relative_path.replace("/", "__")
        url = f"https://raw.githubusercontent.com/openfootball/internationals/master/{relative_path}"
        if download_url(url, destination / filename, force=force):
            count += 1
    return count


def international_links(index_text: str) -> list[tuple[str, str]]:
    links = []
    for label, path in re.findall(r"\[([^]]+)\]\(([^)]+\.txt)\)", index_text):
        basename = path.split("/")[-1]
        if re.match(r"20(?:18|19|20|21|22|23|24|25|26)_", basename):
            links.append((label, path))
    return links


def download_url(url: str, destination: Path, *, force: bool = False) -> bool:
    if destination.exists() and not force:
        return True
    try:
        payload = fetch_bytes(url)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return False
        raise
    except urllib.error.URLError:
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(f"{destination.suffix}.tmp")
    temporary.write_bytes(payload)
    temporary.replace(destination)
    return True


def fetch_text(url: str) -> str:
    return fetch_bytes(url).decode("utf-8")


def fetch_bytes(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "wc26-stage7-ingest/0.1"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()
