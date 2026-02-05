# Coffee Bot (Flask) + Vendista sync

Админка и бот для кофе-точек (Flask), склад/отчёты/финансы.  
Финансы автоматически подтягиваются из Vendista `/transactions` и записываются в таблицу `DailySales`.

## Что внутри
- Отчёты уборки (`CleaningReport`) + списание расходников.
- Склад (`InventoryItem`, `LocationStock`).
- Финансы:
  - Vendista sync -> `DailySales` (только проведённые: `result=1`, `status=1`, оплата картой).
  - Сводка месяца `get_monthly_finance_summary()`.

## Требования
- Linux server (systemd)
- Python 3.x
- Виртуальное окружение `venv`

## Установка
```bash
cd /root/coffee-bot
python3 -m venv venv
./venv/bin/python -m pip install -U pip
./venv/bin/python -m pip install -r requirements.txt
Переменные окружения (systemd EnvironmentFile)
Сервис читает переменные из файла:
/etc/coffee-bot/env

Формат: KEY=value (по одной переменной на строку). Не коммитить этот файл в git.

Пример /etc/coffee-bot/env:

bash
# Vendista
VENDISTA_TOKEN=xxxxx
VENDISTA_BASE_URL=https://api.vendista.ru:99
VENDISTA_SYNC_ON_READ=1
VENDISTA_SYNC_TTL_MINUTES=15
VENDISTA_ITEMS_PER_PAGE=50
VENDISTA_TIMEOUT_SEC=50
VENDISTA_MAX_PAGES=500

# Flask
FLASK_SECRET_KEY=xxxxx
TG_BOT_USERNAME=coffeebudybot
Права:

bash
chmod 600 /etc/coffee-bot/env
systemd service
Пример unit-файла:
/etc/systemd/system/coffee-bot.service

Важно:

WorkingDirectory=/root/coffee-bot

EnvironmentFile=/etc/coffee-bot/env

ExecStart=/root/coffee-bot/venv/bin/python /root/coffee-bot/main.py

Команды:

bash
systemctl daemon-reload
systemctl restart coffee-bot.service
journalctl -u coffee-bot.service -n 200 --no-pager
Vendista: привязка терминалов
В database.py задан маппинг Location.id -> term_id Vendista.

Если добавляются новые точки/терминалы — обновить VENDISTA_TERMINALS_BY_LOCATION_ID.

Принудительная синхронизация (проверка)
Пример: пересинхронизировать январь 2026 для loc_id=1

bash
cd /root/coffee-bot
./venv/bin/python -c "from database import vendista_sync_month_to_dailysales; print(vendista_sync_month_to_dailysales(1, 2026, 1, force=True))"
Git / backup
Не коммитить:

venv/

__pycache__/

*.pyc

*.db (SQLite)

любые *.env/секреты

Рекомендуемый сценарий:

репозиторий хранит код и шаблоны конфигурации (env.example)

реальные секреты лежат только в /etc/coffee-bot/env

text

## 2) Добавь .gitignore (готовый)
Создай `/root/coffee-bot/.gitignore`:

```gitignore
# Python
__pycache__/
*.pyc
*.pyo
*.pyd

# venv
venv/
.venv/

# Env / secrets (на всякий)
.env
*.env
.env.*

# DB / local data
*.db
*.sqlite
*.sqlite3

# Logs
*.log

# OS
.DS_Store
Если venv/ или *.db уже случайно попадали в git, то одного .gitignore мало — надо убрать из индекса git rm --cached ....
​

3) Инициализируй git и сделай первый коммит
Выполни:

bash
cd /root/coffee-bot
git init
git add README.md .gitignore .
git commit -m "Initial commit: coffee-bot with Vendista sync"
Типовой порядок: git init -> add -> commit.

4) Запушь в удалённый репозиторий (GitHub/GitLab)
Создай пустой репозиторий на GitHub/GitLab (без README).

Подключи remote и запушь (на main):

bash
git branch -M main
git remote add origin https://github.com/<USER>/<REPO>.git
git push -u origin main
git push origin main — стандартная команда для отправки коммитов на remote.

5) Быстрый “бэкап” через git дальше
Каждый раз, когда хочешь сохранить состояние:

bash
cd /root/coffee-bot
git status
git add .
git commit -m "backup: <кратко что изменил>"
git push