from __future__ import annotations

import os

try:
    import streamlit as st
except Exception:
    st = None


def _from_streamlit_secrets(name: str) -> str | None:
    try:
        if st is not None and name in st.secrets:
            value = st.secrets[name]
            if value is None:
                return None
            return str(value).strip()
    except Exception:
        return None
    return None


def get_setting(name: str, default: str | None = None) -> str | None:
    env_value = os.getenv(name)
    if env_value is not None and str(env_value).strip() != "":
        return str(env_value).strip()

    secret_value = _from_streamlit_secrets(name)
    if secret_value is not None and secret_value != "":
        return secret_value

    return default


DATABASE_URL = get_setting("DATABASE_URL")
MUZTV_SITEMAP_URL = get_setting("MUZTV_SITEMAP_URL", "https://static-muztv.ctc.media/storage/sitemap.xml")
MUZTV_TG_CHANNEL = get_setting("MUZTV_TG_CHANNEL", "muztv")
REQUEST_TIMEOUT = int(get_setting("REQUEST_TIMEOUT", "20") or "20")
USER_AGENT = get_setting(
    "USER_AGENT",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0 Safari/537.36",
)
