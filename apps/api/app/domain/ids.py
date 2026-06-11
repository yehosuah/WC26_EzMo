from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Optional


def slugify(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    lowered = normalized.lower()
    slug = re.sub(r"[^a-z0-9]+", "_", lowered).strip("_")
    return slug or "unknown"


def stable_hash(*parts: object) -> str:
    joined = "|".join("" if part is None else str(part) for part in parts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:10]


def stable_entity_id(prefix: str, *parts: object, readable: Optional[str] = None) -> str:
    readable_slug = slugify(readable or str(parts[-1] if parts else prefix))
    return f"{prefix}_{readable_slug}_{stable_hash(*parts)}"
