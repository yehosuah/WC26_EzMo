from __future__ import annotations

import re
import unicodedata


TEAM_ALIASES = {
    "bosnia & herzegovina": "Bosnia and Herzegovina",
    "bosnia and herzegovina": "Bosnia and Herzegovina",
    "bosnia herzegovina": "Bosnia and Herzegovina",
    "cabo verde": "Cape Verde",
    "cape verde": "Cape Verde",
    "congo dr": "DR Congo",
    "curacao": "Curaçao",
    "curaçao": "Curaçao",
    "czechia": "Czech Republic",
    "cote d ivoire": "Ivory Coast",
    "cote d'ivoire": "Ivory Coast",
    "cote divoire": "Ivory Coast",
    "côte d'ivoire": "Ivory Coast",
    "côte d’ivoire": "Ivory Coast",
    "democratic republic of the congo": "DR Congo",
    "dr congo": "DR Congo",
    "ivory coast": "Ivory Coast",
    "korea republic": "South Korea",
    "republic of korea": "South Korea",
    "south korea": "South Korea",
    "turkiye": "Turkey",
    "türkiye": "Turkey",
    "u s a": "United States",
    "u.s.a.": "United States",
    "usa": "United States",
    "united states of america": "United States",
    "united states": "United States",
}

COUNTRY_CODES = {
    "Algeria": "ALG",
    "Argentina": "ARG",
    "Australia": "AUS",
    "Austria": "AUT",
    "Belgium": "BEL",
    "Bosnia and Herzegovina": "BIH",
    "Brazil": "BRA",
    "Canada": "CAN",
    "Cape Verde": "CPV",
    "China PR": "CHN",
    "Colombia": "COL",
    "Croatia": "CRO",
    "Curaçao": "CUW",
    "Czech Republic": "CZE",
    "DR Congo": "COD",
    "Egypt": "EGY",
    "Ecuador": "ECU",
    "England": "ENG",
    "France": "FRA",
    "Germany": "GER",
    "Ghana": "GHA",
    "Haiti": "HAI",
    "Iran": "IRN",
    "Iraq": "IRQ",
    "Ivory Coast": "CIV",
    "Japan": "JPN",
    "Jordan": "JOR",
    "Mexico": "MEX",
    "Morocco": "MAR",
    "Netherlands": "NED",
    "New Zealand": "NZL",
    "Norway": "NOR",
    "Panama": "PAN",
    "Paraguay": "PAR",
    "Portugal": "POR",
    "Qatar": "QAT",
    "Saudi Arabia": "KSA",
    "Scotland": "SCO",
    "Senegal": "SEN",
    "South Africa": "RSA",
    "South Korea": "KOR",
    "Spain": "ESP",
    "Sweden": "SWE",
    "Switzerland": "SUI",
    "Tunisia": "TUN",
    "Turkey": "TUR",
    "Uruguay": "URU",
    "United States": "USA",
    "Uzbekistan": "UZB",
}


def strip_accents(value: str) -> str:
    return unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()


def slugify(value: str) -> str:
    normalized = strip_accents(value).lower()
    slug = re.sub(r"[^a-z0-9]+", "_", normalized).strip("_")
    return slug or "unknown"


def alias_key(value: str) -> str:
    normalized = strip_accents(value).lower()
    normalized = normalized.replace("’", "'")
    normalized = re.sub(r"[^a-z0-9.']+", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized


def canonical_team_name(name: str) -> str:
    stripped = re.sub(r"\s+", " ", name).strip()
    return TEAM_ALIASES.get(alias_key(stripped), stripped)


def canonical_team_slug(name: str) -> str:
    return slugify(canonical_team_name(name))


def country_code_for_team(name: str) -> str | None:
    return COUNTRY_CODES.get(canonical_team_name(name))
