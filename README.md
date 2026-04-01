# MUZ-TV Artist Monitor

Стартовый каркас публичного дашборда для учета упоминаний артистов на ресурсах MUZ-TV.

## Что уже умеет
- публичный Streamlit-интерфейс;
- база Postgres через Supabase;
- ручное добавление артистов и алиасов;
- сбор упоминаний с сайта MUZ-TV по sitemap;
- базовый сбор Telegram-постов с публичной web-страницы канала;
- автоматический запуск по расписанию через GitHub Actions.

## Что добавим следующим этапом
- VK;
- OK;
- Instagram через Meta API;
- более точные метрики Telegram (через Telethon / доступы).

## Быстрый запуск локально
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export DATABASE_URL="postgresql://..."
python jobs/init_db.py
streamlit run streamlit_app.py
```
