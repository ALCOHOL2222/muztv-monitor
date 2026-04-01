from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from urllib.parse import urljoin, urlparse
import re

import pandas as pd
import requests
import streamlit as st
from bs4 import BeautifulSoup
from dateutil import parser as dtparser

APP_VERSION = "v4.1.1"
REQUEST_TIMEOUT = 20
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0 Safari/537.36"
HEADERS = {"User-Agent": USER_AGENT}
MUZ_BASE = "https://muz-tv.ru"
TG_CHANNEL = "muztv"


def normalize_text(value: str | None) -> str:
    if not value:
        return ""
    value = value.replace("ё", "е").replace("Ё", "Е")
    value = re.sub(r"\s+", " ", value)
    return value.strip().lower()


def parse_aliases(main_name: str, aliases_raw: str) -> list[str]:
    items = [main_name.strip()]
    items.extend([x.strip() for x in aliases_raw.split(",") if x.strip()])
    result: list[str] = []
    seen = set()
    for item in items:
        key = normalize_text(item)
        if item and key not in seen:
            seen.add(key)
            result.append(item)
    return result


def find_alias(text: str, aliases: list[str]) -> str | None:
    haystack = normalize_text(text)
    for alias in aliases:
        if normalize_text(alias) in haystack:
            return alias
    return None


def parse_human_number(value: str | int | float | None) -> int:
    if value is None:
        return 0
    if isinstance(value, (int, float)):
        return int(value)

    s = str(value).replace("\xa0", "").replace(" ", "").strip()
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


def sum_visible_numbers(value: str | None) -> int:
    if not value:
        return 0
    total = 0
    for token in re.findall(r"\d+(?:[.,]\d+)?\s*[KkКкMmМм]?", str(value)):
        total += parse_human_number(token)
    return total


def calc_erv(likes: int, comments: int, reposts: int, views: int) -> float:
    if views <= 0:
        return 0.0
    return round(((likes + comments + reposts) / views) * 100, 2)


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


def date_to_bounds(start_date: date, end_date: date) -> tuple[datetime, datetime]:
    start_dt = datetime.combine(start_date, time.min).replace(tzinfo=timezone.utc)
    end_dt = datetime.combine(end_date + timedelta(days=1), time.min).replace(tzinfo=timezone.utc)
    return start_dt, end_dt


def in_period(published_at: datetime | None, start_dt: datetime, end_dt: datetime) -> bool:
    if published_at is None:
        return False
    dt = published_at.astimezone(timezone.utc) if published_at.tzinfo else published_at.replace(tzinfo=timezone.utc)
    return start_dt <= dt < end_dt


# =========================
# SITE MUZ-TV
# =========================

def is_site_article_url(url: str) -> bool:
    if not url.startswith(MUZ_BASE):
        return False

    path = urlparse(url).path.rstrip("/")
    if path in ("", "/news", "/video"):
        return False

    if path.startswith("/news/") or path.startswith("/video/"):
        return len(path.split("/")) >= 3

    return False


def build_listing_urls() -> list[str]:
    urls = [
        "https://muz-tv.ru/news/",
        "https://muz-tv.ru/video/",
        "https://muz-tv.ru/",
    ]
    for n in range(2, 121):
        urls.append(f"https://muz-tv.ru/news/page/{n}/")
        urls.append(f"https://muz-tv.ru/news/?page={n}")
        urls.append(f"https://muz-tv.ru/video/page/{n}/")
        urls.append(f"https://muz-tv.ru/video/?page={n}")
    return urls


def fetch_site_candidate_links() -> tuple[list[str], int]:
    results: list[str] = []
    seen = set()
    empty_streak = 0
    pages_checked = 0

    for list_url in build_listing_urls():
        try:
            response = requests.get(list_url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
            if response.status_code >= 400:
                empty_streak += 1
                if empty_streak >= 12:
                    break
                continue
        except Exception:
            empty_streak += 1
            if empty_streak >= 12:
                break
            continue

        pages_checked += 1
        soup = BeautifulSoup(response.text, "lxml")
        page_added = 0

        for a in soup.select("a[href]"):
            href = (a.get("href") or "").strip()
            if not href:
                continue

            full = urljoin(list_url, href).split("#")[0]
            if "?" in full:
                full = full.split("?", 1)[0]

            if not is_site_article_url(full):
                continue
            if full in seen:
                continue

            seen.add(full)
            results.append(full)
            page_added += 1

        if page_added == 0:
            empty_streak += 1
        else:
            empty_streak = 0

    return results, pages_checked


def parse_site_article(url: str) -> dict[str, Any] | None:
    try:
        response = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
    except Exception:
        return None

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

    article = soup.find("article") or soup.find("main") or soup
    body_parts: list[str] = []

    for tag in article.find_all(["p", "h2", "h3", "li"]):
        text = tag.get_text(" ", strip=True)
        if text:
            body_parts.append(text)

    body = "\n".join(body_parts)

    return {
        "url": url,
        "title": title,
        "body": body,
        "published_at": published_at,
    }


def search_muztv_site(artist_name: str, aliases_raw: str, start_date: date, end_date: date):
    aliases = parse_aliases(artist_name, aliases_raw)
    start_dt, end_dt = date_to_bounds(start_date, end_date)
    candidate_urls, pages_checked = fetch_site_candidate_links()

    parsed_articles: list[dict[str, Any]] = []

    with ThreadPoolExecutor(max_workers=12) as executor:
        futures = {executor.submit(parse_site_article, url): url for url in candidate_urls}
        for future in as_completed(futures):
            article = future.result()
            if article:
                parsed_articles.append(article)

    rows: list[dict[str, Any]] = []

    for article in parsed_articles:
        if not in_period(article["published_at"], start_dt, end_dt):
            continue

        text = f'{article["title"]}\n{article["body"]}'
        matched_alias = find_alias(text, aliases)
        if not matched_alias:
            continue

        rows.append(
            {
                "Источник": "Сайт MUZ-TV",
                "Артист": artist_name.strip(),
                "Совпадение": matched_alias,
                "Заголовок": article["title"] or "(без заголовка)",
                "Дата": article["published_at"].astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M") if article["published_at"] else "",
                "Ссылка": article["url"],
                "Лайки": 0,
                "Комментарии": 0,
                "Репосты": 0,
                "Просмотры": 0,
                "ERV %": 0.0,
            }
        )

    rows.sort(key=lambda x: x["Дата"], reverse=True)
    df = pd.DataFrame(rows)
    meta = {
        "listing_pages_checked": pages_checked,
        "candidate_links_found": len(candidate_urls),
        "articles_parsed": len(parsed_articles),
        "matches": len(rows),
    }
    return df, meta


# =========================
# TELEGRAM MUZ-TV
# =========================

def extract_reactions_from_item(item: BeautifulSoup) -> int:
    for selector in [
        ".tgme_widget_message_reactions",
        "[class*='reactions']",
        "[class*='reaction']",
    ]:
        node = item.select_one(selector)
        if node:
            total = sum_visible_numbers(node.get_text(" ", strip=True))
            if total > 0:
                return total

    full_text = item.get_text(" ", strip=True)
    view_match = re.search(r"(\d+(?:[.,]\d+)?\s*[KkКкMmМм]?)\s*views", full_text, flags=re.I)
    if view_match:
        full_text = full_text[: view_match.start()]
    return sum_visible_numbers(full_text)


def extract_comments_from_item(item: BeautifulSoup) -> int:
    selectors = [
        "a.tgme_widget_message_comments",
        "a.tgme_widget_message_comment",
        "a.tgme_widget_message_replies",
        "[class*='comment']",
        "[class*='reply']",
        "[class*='repl']",
    ]
    for selector in selectors:
        nodes = item.select(selector)
        for node in nodes:
            value = parse_human_number(node.get_text(" ", strip=True))
            if value > 0:
                return value

    text = item.get_text(" ", strip=True)
    m = re.search(r"(\d+(?:[.,]\d+)?\s*[KkКкMmМм]?)\s*(comments|comment|replies|reply)", text, flags=re.I)
    if m:
        return parse_human_number(m.group(1))
    return 0


def extract_reposts_from_item(item: BeautifulSoup) -> int:
    selectors = [
        "[class*='forward']",
        "[class*='share']",
        "[class*='repost']",
    ]
    for selector in selectors:
        nodes = item.select(selector)
        for node in nodes:
            value = parse_human_number(node.get_text(" ", strip=True))
            if value > 0:
                return value
    return 0


def _extract_post_id(item: BeautifulSoup) -> int | None:
    data_post = item.get("data-post", "")
    m = re.search(r"/(\d+)$", data_post)
    if m:
        return int(m.group(1))

    link = item.select_one("a.tgme_widget_message_date")
    if link and link.get("href"):
        m = re.search(r"/(\d+)$", link.get("href"))
        if m:
            return int(m.group(1))
    return None


def _fetch_tg_page(before_id: int | None = None) -> BeautifulSoup | None:
    if before_id:
        url = f"https://t.me/s/{TG_CHANNEL}?before={before_id}"
    else:
        url = f"https://t.me/s/{TG_CHANNEL}"

    try:
        response = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
    except Exception:
        return None

    return BeautifulSoup(response.text, "lxml")


def _iter_visible_tg_items_until_period(start_dt: datetime, end_dt: datetime):
    seen_post_ids = set()
    before_id = None
    stale_pages = 0

    for _ in range(80):
        soup = _fetch_tg_page(before_id=before_id)
        if soup is None:
            break

        items = soup.select("div.tgme_widget_message")
        if not items:
            break

        page_new = 0
        min_post_id = None
        page_oldest_dt = None

        for item in items:
            post_id = _extract_post_id(item)
            if post_id is None or post_id in seen_post_ids:
                continue

            seen_post_ids.add(post_id)
            page_new += 1

            if min_post_id is None or post_id < min_post_id:
                min_post_id = post_id

            date_tag = item.select_one("a.tgme_widget_message_date time")
            published_at = parse_datetime(date_tag.get("datetime") if date_tag else None)

            if published_at is not None:
                dt = published_at.astimezone(timezone.utc) if published_at.tzinfo else published_at.replace(tzinfo=timezone.utc)
                if page_oldest_dt is None or dt < page_oldest_dt:
                    page_oldest_dt = dt

            yield item, published_at

        if page_new == 0:
            stale_pages += 1
            if stale_pages >= 2:
                break
        else:
            stale_pages = 0

        if page_oldest_dt is not None and page_oldest_dt < start_dt:
            break

        if min_post_id is None:
            break

        before_id = min_post_id


def search_muztv_telegram(artist_name: str, aliases_raw: str, start_date: date, end_date: date):
    aliases = parse_aliases(artist_name, aliases_raw)
    start_dt, end_dt = date_to_bounds(start_date, end_date)

    rows: list[dict[str, Any]] = []
    scanned = 0

    for item, published_at in _iter_visible_tg_items_until_period(start_dt, end_dt):
        if not in_period(published_at, start_dt, end_dt):
            continue

        scanned += 1

        post_key = item.get("data-post", "")
        text_tag = item.select_one("div.tgme_widget_message_text")
        text = text_tag.get_text("\n", strip=True) if text_tag else item.get_text("\n", strip=True)

        matched_alias = find_alias(text, aliases)
        if not matched_alias:
            continue

        post_url_tag = item.select_one("a.tgme_widget_message_date")
        post_url = post_url_tag.get("href") if post_url_tag else f"https://t.me/s/{TG_CHANNEL}"

        views_tag = item.select_one("span.tgme_widget_message_views")
        views = parse_human_number(views_tag.get_text(strip=True) if views_tag else 0)

        likes = extract_reactions_from_item(item)
        comments = extract_comments_from_item(item)
        reposts = extract_reposts_from_item(item)

        rows.append(
            {
                "Источник": "Telegram MUZ-TV",
                "Артист": artist_name.strip(),
                "Совпадение": matched_alias,
                "Заголовок": text.split("\n")[0][:220] if text else post_key,
                "Дата": published_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M") if published_at else "",
                "Ссылка": post_url,
                "Лайки": likes,
                "Комментарии": comments,
                "Репосты": reposts,
                "Просмотры": views,
                "ERV %": calc_erv(likes, comments, reposts, views),
            }
        )

    rows.sort(key=lambda x: x["Дата"], reverse=True)
    df = pd.DataFrame(rows)
    meta = {
        "visible_posts_scanned": scanned,
        "matches": len(rows),
    }
    return df, meta


# =========================
# UI
# =========================

def metrics_from_df(df: pd.DataFrame) -> dict[str, Any]:
    if df.empty:
        return {
            "posts": 0,
            "likes": 0,
            "comments": 0,
            "reposts": 0,
            "views": 0,
            "avg_erv": 0.0,
        }

    return {
        "posts": int(len(df)),
        "likes": int(df["Лайки"].fillna(0).sum()),
        "comments": int(df["Комментарии"].fillna(0).sum()),
        "reposts": int(df["Репосты"].fillna(0).sum()),
        "views": int(df["Просмотры"].fillna(0).sum()),
        "avg_erv": round(float(df["ERV %"].fillna(0).mean()), 2),
    }


def render_results(df: pd.DataFrame, kind: str, meta: dict[str, Any]) -> None:
    metrics = metrics_from_df(df)

    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("Посты", metrics["posts"])
    c2.metric("Лайки / реакции", metrics["likes"])
    c3.metric("Комментарии", metrics["comments"])
    c4.metric("Репосты", metrics["reposts"])
    c5.metric("Просмотры", metrics["views"])
    c6.metric("Средний ERV %", f'{metrics["avg_erv"]:.2f}')

    if kind == "site":
        st.info(
            "Сайт считается по живым разделам news/video и их пагинации. "
            "Публичных метрик лайков/комментариев/просмотров у статей нет, поэтому там нули."
        )
        st.caption(
            f"Проверено страниц-разделов: {meta.get('listing_pages_checked', 0)} · "
            f"найдено кандидатных ссылок: {meta.get('candidate_links_found', 0)} · "
            f"разобрано статей: {meta.get('articles_parsed', 0)}"
        )
    else:
        st.info(
            "Telegram теперь листается по страницам канала через before-пагинацию. "
            "Views и видимые реакции считаются сразу, комментарии и репосты — по видимым счетчикам, где они есть."
        )
        st.caption(f"Просканировано видимых постов канала за период: {meta.get('visible_posts_scanned', 0)}")

    if df.empty:
        st.warning("Ничего не найдено. Попробуй расширить период или добавить больше алиасов.")
        return

    st.subheader("Материалы")
    st.dataframe(
        df,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Ссылка": st.column_config.LinkColumn("Ссылка", display_text="Открыть"),
            "ERV %": st.column_config.NumberColumn("ERV %", format="%.2f"),
        },
    )

    st.subheader("Только ссылки")
    links_df = df[["Источник", "Артист", "Заголовок", "Дата", "Ссылка"]].copy()

    st.dataframe(
        links_df,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Ссылка": st.column_config.LinkColumn("Ссылка", display_text="Открыть материал"),
        },
    )

    st.download_button(
        "Скачать CSV",
        data=df.to_csv(index=False).encode("utf-8-sig"),
        file_name=f"muztv_{kind}_results.csv",
        mime="text/csv",
        use_container_width=True,
    )


st.set_page_config(page_title=f"MUZ-TV Artist Monitor {APP_VERSION}", layout="wide")

st.markdown(
    f"""
    <style>
    .main {{
        background: radial-gradient(circle at top left, #2a1242 0%, #111321 48%, #0c0d17 100%);
    }}
    .block-container {{
        padding-top: 1.4rem;
        padding-bottom: 2rem;
        max-width: 1420px;
    }}
    h1, h2, h3, label, p, div {{
        color: #f5f6fb;
    }}
    .app-card {{
        background: rgba(255,255,255,0.06);
        border: 1px solid rgba(255,255,255,0.10);
        border-radius: 22px;
        padding: 18px 20px;
        margin-bottom: 18px;
        box-shadow: 0 12px 38px rgba(0,0,0,0.28);
    }}
    .badge {{
        display: inline-block;
        padding: 6px 10px;
        border-radius: 999px;
        background: linear-gradient(90deg, #7c3aed 0%, #ec4899 100%);
        color: white;
        font-size: 12px;
        font-weight: 700;
        margin-left: 8px;
    }}
    .muted {{
        color: #cfd3e6;
        font-size: 14px;
    }}
    .stButton > button, .stDownloadButton > button, button[kind="primary"] {{
        border-radius: 14px;
        border: 0;
        background: linear-gradient(90deg, #7c3aed 0%, #ec4899 100%);
        color: white;
        font-weight: 700;
        padding: 0.75rem 1rem;
    }}
    div[data-baseweb="tab-list"] {{
        gap: 10px;
    }}
    button[data-baseweb="tab"] {{
        border-radius: 14px !important;
        background: rgba(255,255,255,0.06) !important;
        color: white !important;
        padding: 10px 16px !important;
    }}
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown(
    f"""
    <div class="app-card">
        <h1 style="margin-bottom:6px;">MUZ-TV Artist Monitor <span class="badge">{APP_VERSION}</span></h1>
        <div class="muted">
            Упрощенная версия по вкладкам: отдельно считаем сайт и отдельно Telegram, без базы и без ручных обновлений.
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

today = date.today()
default_start = today - timedelta(days=90)

tab_site, tab_tg = st.tabs(["Сайт MUZ-TV", "Telegram MUZ-TV"])

with tab_site:
    st.markdown('<div class="app-card">', unsafe_allow_html=True)
    with st.form("site_form"):
        s1, s2 = st.columns([2, 2])
        with s1:
            site_artist = st.text_input("Имя артиста", placeholder="Например: Сергей Лазарев")
        with s2:
            site_aliases = st.text_input("Алиасы через запятую", placeholder="Лазарев, Sergey Lazarev, Lazarev")

        s3, s4 = st.columns([1, 1])
        with s3:
            site_start = st.date_input("Дата с", value=default_start, format="DD.MM.YYYY", key="site_start")
        with s4:
            site_end = st.date_input("Дата по", value=today, format="DD.MM.YYYY", key="site_end")

        site_submit = st.form_submit_button("Посчитать сайт MUZ-TV", use_container_width=True)

    st.markdown("</div>", unsafe_allow_html=True)

    if site_submit:
        if not site_artist.strip():
            st.error("Введи имя артиста.")
        else:
            with st.spinner("Считаю сайт MUZ-TV..."):
                df_site, meta_site = search_muztv_site(site_artist.strip(), site_aliases, site_start, site_end)
                st.session_state["site_df"] = df_site
                st.session_state["site_meta"] = meta_site

    if "site_df" in st.session_state:
        render_results(st.session_state["site_df"], "site", st.session_state.get("site_meta", {}))

with tab_tg:
    st.markdown('<div class="app-card">', unsafe_allow_html=True)
    with st.form("tg_form"):
        t1, t2 = st.columns([2, 2])
        with t1:
            tg_artist = st.text_input("Имя артиста", placeholder="Например: Клава Кока")
        with t2:
            tg_aliases = st.text_input("Алиасы через запятую", placeholder="Кока, Klava Koka, Клава")

        t3, t4 = st.columns([1, 1])
        with t3:
            tg_start = st.date_input("Дата с", value=default_start, format="DD.MM.YYYY", key="tg_start")
        with t4:
            tg_end = st.date_input("Дата по", value=today, format="DD.MM.YYYY", key="tg_end")

        tg_submit = st.form_submit_button("Посчитать Telegram MUZ-TV", use_container_width=True)

    st.markdown("</div>", unsafe_allow_html=True)

    if tg_submit:
        if not tg_artist.strip():
            st.error("Введи имя артиста.")
        else:
            with st.spinner("Считаю Telegram MUZ-TV..."):
                df_tg, meta_tg = search_muztv_telegram(tg_artist.strip(), tg_aliases, tg_start, tg_end)
                st.session_state["tg_df"] = df_tg
                st.session_state["tg_meta"] = meta_tg

    if "tg_df" in st.session_state:
        render_results(st.session_state["tg_df"], "telegram", st.session_state.get("tg_meta", {}))
