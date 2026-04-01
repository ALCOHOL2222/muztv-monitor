from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pandas as pd

from app.metrics import MetricSummary
from app.settings import DATABASE_URL

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
SQLITE_PATH = DATA_DIR / "muztv_monitor.db"


def _resolve_db_path() -> Path:
    if DATABASE_URL and DATABASE_URL.startswith("sqlite:///"):
        raw = DATABASE_URL.replace("sqlite:///", "", 1)
        return Path(raw).expanduser().resolve()
    return SQLITE_PATH.resolve()


def get_connection() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    db_path = _resolve_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def ensure_schema() -> None:
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            create table if not exists artists (
                id integer primary key autoincrement,
                name text not null unique,
                aliases text not null default '[]',
                is_active integer not null default 1,
                created_at text not null default (datetime('now'))
            )
            """
        )
        cur.execute(
            """
            create table if not exists mentions (
                id integer primary key autoincrement,
                source text not null,
                source_post_id text not null,
                artist_name text not null,
                matched_alias text,
                url text not null,
                title text,
                body text,
                published_at text,
                likes integer not null default 0,
                comments integer not null default 0,
                reposts integer not null default 0,
                views integer not null default 0,
                erv_percent real not null default 0,
                raw_payload text,
                collected_at text not null default (datetime('now')),
                unique (source, source_post_id, artist_name)
            )
            """
        )
        cur.execute("create index if not exists idx_mentions_artist_name on mentions (artist_name)")
        cur.execute("create index if not exists idx_mentions_source on mentions (source)")
        cur.execute("create index if not exists idx_mentions_published_at on mentions (published_at desc)")
        cur.execute("create index if not exists idx_mentions_url on mentions (url)")
        conn.commit()


def _to_json(value: Any) -> str:
    return json.dumps(value or [], ensure_ascii=False)


def _from_json(value: str | None) -> Any:
    if not value:
        return []
    try:
        return json.loads(value)
    except Exception:
        return []


def _dt_to_str(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def add_artist(name: str, aliases: list[str]) -> None:
    ensure_schema()
    query = """
        insert into artists (name, aliases, is_active)
        values (?, ?, 1)
        on conflict(name) do update set
            aliases = excluded.aliases,
            is_active = 1
    """
    with get_connection() as conn:
        conn.execute(query, (name.strip(), _to_json(aliases)))
        conn.commit()


def deactivate_artist(name: str) -> None:
    ensure_schema()
    with get_connection() as conn:
        conn.execute("update artists set is_active = 0 where name = ?", (name,))
        conn.commit()


def get_active_artists() -> list[dict[str, Any]]:
    ensure_schema()
    with get_connection() as conn:
        rows = conn.execute(
            "select name, aliases from artists where is_active = 1 order by name"
        ).fetchall()
    return [{"name": row["name"], "aliases": _from_json(row["aliases"])} for row in rows]


def upsert_mentions(rows: list[dict[str, Any]]) -> int:
    ensure_schema()
    if not rows:
        return 0

    query = """
        insert into mentions (
            source, source_post_id, artist_name, matched_alias, url, title, body,
            published_at, likes, comments, reposts, views, erv_percent, raw_payload, collected_at
        )
        values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        on conflict(source, source_post_id, artist_name)
        do update set
            matched_alias = excluded.matched_alias,
            url = excluded.url,
            title = excluded.title,
            body = excluded.body,
            published_at = excluded.published_at,
            likes = excluded.likes,
            comments = excluded.comments,
            reposts = excluded.reposts,
            views = excluded.views,
            erv_percent = excluded.erv_percent,
            raw_payload = excluded.raw_payload,
            collected_at = excluded.collected_at
    """

    payload = []
    for row in rows:
        payload.append(
            (
                row.get("source"),
                row.get("source_post_id"),
                row.get("artist_name"),
                row.get("matched_alias"),
                row.get("url"),
                row.get("title"),
                row.get("body"),
                _dt_to_str(row.get("published_at")),
                int(row.get("likes", 0) or 0),
                int(row.get("comments", 0) or 0),
                int(row.get("reposts", 0) or 0),
                int(row.get("views", 0) or 0),
                float(row.get("erv_percent", 0) or 0),
                json.dumps(row.get("raw_payload") or {}, ensure_ascii=False),
                _dt_to_str(row.get("collected_at")),
            )
        )

    with get_connection() as conn:
        conn.executemany(query, payload)
        conn.commit()
    return len(rows)


def get_mentions_df(
    artist_name: str | None = None,
    source: str | None = None,
    start_dt: str | None = None,
    end_dt: str | None = None,
) -> pd.DataFrame:
    ensure_schema()
    where = []
    params: list[Any] = []

    if artist_name and artist_name != "Все":
        where.append("artist_name = ?")
        params.append(artist_name)
    if source and source != "Все":
        where.append("source = ?")
        params.append(source)
    if start_dt:
        where.append("(published_at is not null and published_at >= ?)")
        params.append(start_dt)
    if end_dt:
        where.append("(published_at is not null and published_at < ?)")
        params.append(end_dt)

    sql = """
        select source, artist_name, url, title, published_at, likes, comments, reposts, views, erv_percent
        from mentions
    """
    if where:
        sql += " where " + " and ".join(where)
    sql += " order by published_at desc, collected_at desc"

    with get_connection() as conn:
        df = pd.read_sql_query(sql, conn, params=params)
    return df


def get_summary(
    artist_name: str | None = None,
    source: str | None = None,
    start_dt: str | None = None,
    end_dt: str | None = None,
) -> MetricSummary:
    ensure_schema()
    where = []
    params: list[Any] = []

    if artist_name and artist_name != "Все":
        where.append("artist_name = ?")
        params.append(artist_name)
    if source and source != "Все":
        where.append("source = ?")
        params.append(source)
    if start_dt:
        where.append("(published_at is not null and published_at >= ?)")
        params.append(start_dt)
    if end_dt:
        where.append("(published_at is not null and published_at < ?)")
        params.append(end_dt)

    sql = """
        select
            count(*) as posts,
            coalesce(sum(likes), 0) as likes,
            coalesce(sum(comments), 0) as comments,
            coalesce(sum(reposts), 0) as reposts,
            coalesce(sum(views), 0) as views,
            coalesce(avg(erv_percent), 0) as avg_erv_percent
        from mentions
    """
    if where:
        sql += " where " + " and ".join(where)

    with get_connection() as conn:
        row = conn.execute(sql, params).fetchone()

    row = dict(row) if row else {}
    return MetricSummary(
        posts=int(row.get("posts", 0) or 0),
        likes=int(row.get("likes", 0) or 0),
        comments=int(row.get("comments", 0) or 0),
        reposts=int(row.get("reposts", 0) or 0),
        views=int(row.get("views", 0) or 0),
        avg_erv_percent=round(float(row.get("avg_erv_percent", 0) or 0), 2),
    )
