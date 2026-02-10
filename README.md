# CoffeeBudyBot

Админка и бот для кофе‑точек на Flask: отчёты уборки, склад, финансы, синхронизация Vendista.

## Что внутри
- Отчёты уборки (`CleaningReport`) и списание расходников.
- Склад (`InventoryItem`, `LocationStock`, `InventoryPurchase`).
- Финансы:
  - Vendista sync → `DailySales` (только успешные транзакции: `result=1`, `status=1`).
  - Сводка месяца и периода в `get_monthly_finance_summary()` и `get_period_finance_summary()`.

## Стек
- Python 3.x
- Flask
- SQLAlchemy
- SQLite (по умолчанию)

## Структура
- `app.py` — веб‑админка (финансы, склад, отчёты).
- `bot.py` — телеграм‑бот.
- `database.py` — слой доступа к БД и расчёты.
- `models.py` — модели SQLAlchemy.
- `templates/` — HTML‑шаблоны.
- `static/` — статика.

## Установка (локально)
```bash
python -m venv venv
.\venv\Scripts\python -m pip install -U pip
.\venv\Scripts\python -m pip install -r requirements.txt
```

## Переменные окружения
Сервис читает переменные из файла `EnvironmentFile` (systemd) или из `.env` при локальном запуске.

Пример:
```bash
# Vendista
VENDISTA_TOKEN=xxxxx
VENDISTA_BASE_URL=https://api.vendista.ru:99
VENDISTA_SYNC_ON_READ=1
VENDISTA_SYNC_TTL_MINUTES=15
VENDISTA_ITEMS_PER_PAGE=50
VENDISTA_TIMEOUT_SEC=50
VENDISTA_MAX_PAGES=500
VENDISTA_SERVICE_PER_TERMINAL_RUB=70
VENDISTA_TERMINALS_COUNT=1

# Flask
FLASK_SECRET_KEY=xxxxx
TG_BOT_USERNAME=coffeebudybot
```

## Vendista: привязка терминалов
В `database.py` задан маппинг `Location.id` → `term_id`:
```python
VENDISTA_TERMINALS_BY_LOCATION_ID = {
    1: [174292],
    2: [178429],
    # ...
}
```
Если добавляются новые точки/терминалы — обновить этот словарь.

## Проверка синхронизации (ручной запуск)
Пример: пересинхронизировать январь 2026 для `loc_id=1`:
```bash
.\venv\Scripts\python -c "from database import vendista_sync_month_to_dailysales; print(vendista_sync_month_to_dailysales(1, 2026, 1, force=True))"
```

## Деплой на Linux (systemd)
1) Подготовка:
```bash
cd /root/coffee-bot
python3 -m venv venv
./venv/bin/python -m pip install -U pip
./venv/bin/python -m pip install -r requirements.txt
```

2) Файл окружения:
`/etc/coffee-bot/env`
```bash
VENDISTA_TOKEN=xxxxx
VENDISTA_BASE_URL=https://api.vendista.ru:99
FLASK_SECRET_KEY=xxxxx
```
Права:
```bash
chmod 600 /etc/coffee-bot/env
```

3) Unit‑файл:
`/etc/systemd/system/coffee-bot.service`
```ini
[Unit]
Description=CoffeeBudyBot
After=network.target

[Service]
WorkingDirectory=/root/coffee-bot
EnvironmentFile=/etc/coffee-bot/env
ExecStart=/root/coffee-bot/venv/bin/python /root/coffee-bot/main.py
Restart=always

[Install]
WantedBy=multi-user.target
```

4) Запуск:
```bash
systemctl daemon-reload
systemctl enable coffee-bot.service
systemctl restart coffee-bot.service
journalctl -u coffee-bot.service -n 200 --no-pager
```

## Git / backup
Не коммитить:
- `venv/`, `.venv/`
- `__pycache__/`, `*.pyc`
- `*.db`, `*.sqlite`, `*.sqlite3`
- `.env`, `*.env`, `.env.*`
- `*.log`

## Запуск админки
```bash
python main.py
```

## Репозиторий
`https://github.com/carelless/coffeebudybot.git`
