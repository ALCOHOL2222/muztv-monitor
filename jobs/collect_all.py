from __future__ import annotations

from app.db import ensure_schema, upsert_mentions
from collectors.instagram_stub import collect as collect_instagram
from collectors.muztv_site import collect as collect_site
from collectors.ok_stub import collect as collect_ok
from collectors.telegram_public import collect as collect_tg
from collectors.vk_stub import collect as collect_vk


def main() -> None:
    ensure_schema()

    all_rows = []
    all_rows.extend(collect_site(limit=150))
    all_rows.extend(collect_tg(limit=80))
    all_rows.extend(collect_vk(limit=100))
    all_rows.extend(collect_ok(limit=100))
    all_rows.extend(collect_instagram(limit=100))

    saved = upsert_mentions(all_rows)
    print(f"Сохранено/обновлено строк: {saved}")


if __name__ == "__main__":
    main()
