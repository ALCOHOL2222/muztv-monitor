from __future__ import annotations

from typing import Any

from app.db import get_active_artists
from app.utils import make_aliases


def load_artists() -> list[dict[str, Any]]:
    artists = []
    for row in get_active_artists():
        name = row["name"]
        aliases = row.get("aliases") or []
        artists.append({"name": name, "aliases": make_aliases(name, aliases)})
    return artists
