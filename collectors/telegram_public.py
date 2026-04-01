from __future__ import annotations

import re
from datetime import date, datetime, timezone

import requests
from bs4 import BeautifulSoup
from dateutil import parser as dtparser

from app.settings import MUZTV_TG_CHANNEL, REQUEST_TIMEOUT, USER_AGENT
from app.utils import calc_erv, find_alias_in_text, parse_human_number, sum_visible_numbers, utcnow
from collectors.base import load_artists

HEADERS = {"User-Agent": USER_AGENT}


def parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = dtparser.parse(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _in_period(published_at: datetime | None, start_date: date | None, end_date: date | None) -> bool:
    if published_at is None:
        return start_date is None and end_date is None
    d = published_at.date()
    if start_date and d < start_date:
        return False
    if end_date and d > end_date:
        return False
    return True


def _extract_total_reactions(item) -> int:
    text = item.get_text(" ", strip=True)
    view_match = re.search(r"(\d+(?:[.,]\d+)?\s*[KkКкMmМм]?)\s*views", text, flags=re.I)
    if view_match:
        text = text[: view_match.start()]
    return sum_visible_numbers(text)


def collect(limit: int = 120, start_date: date | None = None, end_date: date | None = None):
    artists = load_artists()
    url = f"https://t.me/s/{MUZTV_TG_CHANNEL}"
    response = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "lxml")
    collected_at = utcnow()
    results = []

    items = soup.select("div.tgme_widget_message")
    scanned = 0

    for item in items:
        if scanned >= limit:
            break

        post_key = item.get("data-post", "")
        if not post_key:
            continue

        text_tag = item.select_one("div.tgme_widget_message_text")
        text = text_tag.get_text("\n", strip=True) if text_tag else ""

        date_tag = item.select_one("a.tgme_widget_message_date time")
        published_at = parse_datetime(date_tag.get("datetime") if date_tag else None)
        if not _in_period(published_at, start_date, end_date):
            continue

        scanned += 1

        post_url_tag = item.select_one("a.tgme_widget_message_date")
        post_url = post_url_tag.get("href") if post_url_tag else url

        views_tag = item.select_one("span.tgme_widget_message_views")
        views = parse_human_number(views_tag.get_text(strip=True) if views_tag else 0)

        likes = _extract_total_reactions(item)
        comments = 0
        reposts = 0

        for artist in artists:
            matched_alias = find_alias_in_text(text, artist["aliases"])
            if not matched_alias:
                continue

            results.append(
                {
                    "source": "telegram",
                    "source_post_id": post_key,
                    "artist_name": artist["name"],
                    "matched_alias": matched_alias,
                    "url": post_url,
                    "title": text.split("\n")[0][:200] if text else f"Telegram post {post_key}",
                    "body": text[:10000],
                    "published_at": published_at,
                    "likes": likes,
                    "comments": comments,
                    "reposts": reposts,
                    "views": views,
                    "erv_percent": calc_erv(likes, comments, reposts, views),
                    "raw_payload": {
                        "channel": MUZTV_TG_CHANNEL,
                        "post_key": post_key,
                        "public_mode": True,
                    },
                    "collected_at": collected_at,
                }
            )
    return results
