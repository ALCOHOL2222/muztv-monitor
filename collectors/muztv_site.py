from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from dateutil import parser as dtparser

from app.settings import REQUEST_TIMEOUT, USER_AGENT
from app.utils import calc_erv, find_alias_in_text, utcnow
from collectors.base import load_artists

HEADERS = {"User-Agent": USER_AGENT}

LIST_PAGES = [
    "https://muz-tv.ru/news/",
    "https://muz-tv.ru/video/",
    "https://muz-tv.ru/",
]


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


def _is_article_url(url: str) -> bool:
    if not url.startswith("https://muz-tv.ru/"):
        return False

    parsed = urlparse(url)
    path = parsed.path.rstrip("/")

    if path in ("", "/news", "/video"):
        return False

    if path.startswith("/news/"):
        return len(path.split("/")) >= 3
    if path.startswith("/video/"):
        return len(path.split("/")) >= 3

    return False


def fetch_listing_urls(limit: int = 300) -> list[str]:
    results: list[str] = []
    seen = set()

    for list_url in LIST_PAGES:
        try:
            response = requests.get(list_url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
        except Exception:
            continue

        soup = BeautifulSoup(response.text, "lxml")
        for a in soup.select("a[href]"):
            href = (a.get("href") or "").strip()
            if not href:
                continue

            full = urljoin(list_url, href).split("#")[0]
            if not _is_article_url(full):
                continue
            if full in seen:
                continue

            seen.add(full)
            results.append(full)

            if len(results) >= limit:
                return results

    return results


def parse_article(url: str) -> dict[str, Any]:
    response = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "lxml")

    title = ""
    h1 = soup.find("h1")
    if h1:
        title = h1.get_text(" ", strip=True)
    else:
        og = soup.find("meta", property="og:title")
        if og:
            title = (og.get("content") or "").strip()

    published_at = None
    date_meta = (
        soup.find("meta", property="article:published_time")
        or soup.find("meta", attrs={"name": "article:published_time"})
        or soup.find("time")
    )
    if date_meta:
        published_at = parse_datetime(date_meta.get("content") or date_meta.get_text(strip=True))

    body_parts: list[str] = []
    article = soup.find("article") or soup.find("main") or soup
    for tag in article.find_all(["p", "h2", "h3", "li"]):
        text = tag.get_text(" ", strip=True)
        if text:
            body_parts.append(text)

    body = "\n".join(body_parts)

    return {
        "title": title,
        "body": body,
        "published_at": published_at,
        "raw_payload": {"url": url},
    }


def _in_period(published_at: datetime | None, start_date: date | None, end_date: date | None) -> bool:
    if published_at is None:
        return start_date is None and end_date is None
    d = published_at.date()
    if start_date and d < start_date:
        return False
    if end_date and d > end_date:
        return False
    return True


def collect(limit: int = 300, start_date: date | None = None, end_date: date | None = None) -> list[dict[str, Any]]:
    artists = load_artists()
    urls = fetch_listing_urls(limit=limit)
    collected_at = utcnow()
    results: list[dict[str, Any]] = []

    for url in urls:
        try:
            article = parse_article(url)
        except Exception:
            continue

        if not _in_period(article["published_at"], start_date, end_date):
            continue

        text_for_search = f"{article['title']}\n{article['body']}"
        for artist in artists:
            matched_alias = find_alias_in_text(text_for_search, artist["aliases"])
            if not matched_alias:
                continue

            source_post_id = url.rstrip("/").split("/")[-1]
            results.append(
                {
                    "source": "muztv_site",
                    "source_post_id": source_post_id,
                    "artist_name": artist["name"],
                    "matched_alias": matched_alias,
                    "url": url,
                    "title": article["title"],
                    "body": article["body"][:10000],
                    "published_at": article["published_at"],
                    "likes": 0,
                    "comments": 0,
                    "reposts": 0,
                    "views": 0,
                    "erv_percent": calc_erv(0, 0, 0, 0),
                    "raw_payload": article["raw_payload"],
                    "collected_at": collected_at,
                }
            )
    return results
