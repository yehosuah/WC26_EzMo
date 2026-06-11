from __future__ import annotations

import hashlib

from wc26.data.aliases import slugify


def stable_hash(*parts: object) -> str:
    joined = "|".join("" if part is None else str(part) for part in parts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:10]


def stable_id(prefix: str, *parts: object, readable: str | None = None) -> str:
    readable_slug = slugify(readable or str(parts[-1] if parts else prefix))
    return f"{prefix}_{readable_slug}_{stable_hash(*parts)}"


def compact_id(prefix: str, readable: str, suffix: str | None = None) -> str:
    slug = slugify(readable)
    if suffix:
        return f"{prefix}_{slug}_{suffix}"
    return f"{prefix}_{slug}"

