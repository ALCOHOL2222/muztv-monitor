from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Iterable


def normalize_text(value: str | None) -> str:
    if not value:
        return ""
    value = value.replace("ё", "е").replace("Ё", "Е")
    value = re.sub(r"\s+", " ", value)
    return value.strip().lower()


def make_aliases(name: str, aliases: Iterable[str]) -> list[str]:
    items = [name, *aliases]
    cleaned: list[str] = []
    for item in items:
        item = item.strip()
        if item and item not in cleaned:
            cleaned.append(item)
    return cleaned


def find_alias_in_text(text: str, aliases: Iterable[str]) -> str | None:
    haystack = normalize_text(text)
    for alias in aliases:
        needle = normalize_text(alias)
        if needle and needle in haystack:
            return alias
    return None


def parse_human_number(value: str | int | float | None) -> int:
    if value is None:
        return 0
    if isinstance(value, (int, float)):
        return int(value)

    s = str(value).strip().replace("\xa0", "").replace(" ", "")
    if not s:
        return 0

    match = re.search(r"(\d+(?:[.,]\d+)?)([KkКкMmМм]?)", s)
    if not match:
        digits = re.sub(r"[^0-9]", "", s)
        return int(digits) if digits else 0

    number = float(match.group(1).replace(",", "."))
    suffix = match.group(2).lower()

    multiplier = 1
    if suffix in ("k", "к"):
        multiplier = 1000
    elif suffix in ("m", "м"):
        multiplier = 1000000

    return int(round(number * multiplier))


def safe_int(value: str | int | None) -> int:
    return parse_human_number(value)


def sum_visible_numbers(value: str | None) -> int:
    if not value:
        return 0
    tokens = re.findall(r"\d+(?:[.,]\d+)?\s*[KkКкMmМм]?", str(value))
    total = 0
    for token in tokens:
        total += parse_human_number(token)
    return total


def calc_erv(likes: int, comments: int, reposts: int, views: int) -> float:
    if views <= 0:
        return 0.0
    return round(((likes + comments + reposts) / views) * 100, 2)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def dumps_json(value: dict | list | None) -> str:
    return json.dumps(value or {}, ensure_ascii=False)
