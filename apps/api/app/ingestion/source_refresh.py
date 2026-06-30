from __future__ import annotations

import os
import json
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterator
from urllib.request import Request, urlopen

from wc26.data.aliases import canonical_team_name
from wc26.data.sources import ingest_stage7

RESULT_TEAM_ALIASES = {
    "Czechia": "Czech Republic",
}
DEFAULT_STALE_LOCK_SECONDS = 15 * 60
LOCK_OWNER_FILE = "owner.json"


def stage7_raw_root() -> Path:
    configured = os.getenv("WC26_STAGE7_RAW_ROOT")
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[4] / "data" / "raw" / "stage7"


def stage7_data_root() -> Path:
    raw_root = stage7_raw_root()
    if raw_root.name == "stage7" and raw_root.parent.name == "raw":
        return raw_root.parents[1]
    return raw_root


def refresh_stage7_sources(source: str = "all", *, force: bool = True) -> dict[str, int]:
    with source_refresh_lock():
        counts = ingest_stage7(data_root=stage7_data_root(), source=source, force=force)
        if source in {"all", "worldcup"}:
            counts["espn_worldcup_results"] = merge_espn_worldcup_results(
                stage7_raw_root() / "worldcup" / "worldcup_2026.json"
            )
        return counts


def merge_espn_worldcup_results(raw_path: Path) -> int:
    if not raw_path.exists():
        return 0
    document = json.loads(raw_path.read_text(encoding="utf-8"))
    matches = document.get("matches", [])
    if not isinstance(matches, list):
        return 0

    updates = 0
    for result in fetch_espn_worldcup_results():
        found = find_raw_match(matches, result)
        if found is None:
            continue
        raw_match, reverse_score = found
        score = (
            [result["away_score"], result["home_score"]]
            if reverse_score
            else [result["home_score"], result["away_score"]]
        )
        if raw_match.get("score") != score:
            raw_match["score"] = score
            raw_match["score_source"] = "espn_scoreboard"
            updates += 1
    if updates:
        temporary = raw_path.with_suffix(f"{raw_path.suffix}.tmp")
        temporary.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
        temporary.replace(raw_path)
    return updates


def fetch_espn_worldcup_results(today: date | None = None) -> list[dict[str, object]]:
    today = today or datetime.now(timezone.utc).date()
    start = date(2026, 6, 11)
    end = min(today + timedelta(days=1), date(2026, 8, 1))
    results: list[dict[str, object]] = []
    current = start
    while current <= end:
        payload = fetch_json(
            "https://site.api.espn.com/apis/site/v2/sports/soccer/fifa.world/scoreboard"
            f"?dates={current:%Y%m%d}"
        )
        for event in payload.get("events", []):
            result = espn_event_result(event)
            if result is not None:
                results.append(result)
        current += timedelta(days=1)
    return results


def fetch_json(
    url: str,
    *,
    attempts: int = 3,
    base_delay_seconds: float = 0.5,
    sleep: Callable[[float], object] = time.sleep,
    opener: Callable[..., object] = urlopen,
) -> dict[str, object]:
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    for attempt in range(1, attempts + 1):
        request = Request(url, headers={"User-Agent": "wc26-source-refresh/0.1"})
        try:
            with opener(request, timeout=30) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Expected ESPN JSON response to be an object")
            return payload
        except Exception:
            if attempt == attempts:
                raise
            sleep(base_delay_seconds * (2 ** (attempt - 1)))
    raise RuntimeError("unreachable fetch_json retry state")


def espn_event_result(event: object) -> dict[str, object] | None:
    if not isinstance(event, dict):
        return None
    competitions = event.get("competitions")
    if not isinstance(competitions, list) or not competitions:
        return None
    competition = competitions[0]
    if not isinstance(competition, dict):
        return None
    status = competition.get("status")
    if not isinstance(status, dict):
        return None
    status_type = status.get("type")
    if not isinstance(status_type, dict) or not status_type.get("completed"):
        return None
    competitors = competition.get("competitors")
    if not isinstance(competitors, list):
        return None

    sides: dict[str, dict[str, object]] = {}
    for competitor in competitors:
        if not isinstance(competitor, dict):
            continue
        home_away = competitor.get("homeAway")
        team = competitor.get("team")
        if home_away not in {"home", "away"} or not isinstance(team, dict):
            continue
        sides[str(home_away)] = {
            "team": result_team_name(str(team.get("displayName") or team.get("name") or "")),
            "score": int(competitor.get("score") or 0),
        }
    if "home" not in sides or "away" not in sides:
        return None
    return {
        "home_team": sides["home"]["team"],
        "away_team": sides["away"]["team"],
        "home_score": sides["home"]["score"],
        "away_score": sides["away"]["score"],
    }


def find_raw_match(
    matches: list[object],
    result: dict[str, object],
) -> tuple[dict[str, object], bool] | None:
    result_home = result_team_name(str(result["home_team"]))
    result_away = result_team_name(str(result["away_team"]))
    for match in matches:
        if not isinstance(match, dict):
            continue
        raw_home = result_team_name(str(match.get("team1") or ""))
        raw_away = result_team_name(str(match.get("team2") or ""))
        if raw_home == result_home and raw_away == result_away:
            return match, False
        if raw_home == result_away and raw_away == result_home:
            return match, True
    return None


def result_team_name(value: str) -> str:
    return canonical_team_name(RESULT_TEAM_ALIASES.get(value, value))


@contextmanager
def source_refresh_lock(
    timeout_seconds: float = 120.0,
    *,
    stale_after_seconds: float | None = None,
) -> Iterator[None]:
    lock_dir = stage7_raw_root() / ".refresh.lock"
    stale_after_seconds = (
        float(os.getenv("WC26_SOURCE_REFRESH_STALE_LOCK_SECONDS", DEFAULT_STALE_LOCK_SECONDS))
        if stale_after_seconds is None
        else stale_after_seconds
    )
    start = time.monotonic()
    acquired = False
    while not acquired:
        try:
            lock_dir.mkdir(parents=True)
            write_lock_owner(lock_dir)
            acquired = True
        except FileExistsError:
            if clear_stale_refresh_lock(lock_dir, stale_after_seconds=stale_after_seconds):
                continue
            if time.monotonic() - start >= timeout_seconds:
                raise TimeoutError(f"Timed out waiting for source refresh lock: {lock_dir}")
            time.sleep(0.25)
    try:
        yield
    finally:
        release_refresh_lock(lock_dir)


def write_lock_owner(lock_dir: Path) -> None:
    owner = {
        "pid": os.getpid(),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    (lock_dir / LOCK_OWNER_FILE).write_text(json.dumps(owner), encoding="utf-8")


def clear_stale_refresh_lock(lock_dir: Path, *, stale_after_seconds: float) -> bool:
    if stale_after_seconds <= 0 or not lock_dir.exists():
        return False
    try:
        age_seconds = time.time() - lock_dir.stat().st_mtime
    except FileNotFoundError:
        return True
    if age_seconds < stale_after_seconds:
        return False
    return remove_refresh_lock_dir(lock_dir)


def release_refresh_lock(lock_dir: Path) -> None:
    remove_refresh_lock_dir(lock_dir)


def remove_refresh_lock_dir(lock_dir: Path) -> bool:
    try:
        entries = list(lock_dir.iterdir())
    except FileNotFoundError:
        return True
    allowed_files = {LOCK_OWNER_FILE}
    if any(entry.name not in allowed_files or not entry.is_file() for entry in entries):
        return False
    for entry in entries:
        entry.unlink(missing_ok=True)
    try:
        lock_dir.rmdir()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True
