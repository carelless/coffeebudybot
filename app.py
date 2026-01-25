import os
import asyncio
from datetime import datetime, timedelta

from flask import Flask, render_template, jsonify, request
from sqlalchemy.orm import joinedload
from sqlalchemy import func

from models import SessionLocal, CleaningReport, init_db
from database import (
    get_all_locations,
    get_location_summary,
    get_monthly_supplies_by_location,
)

# >>> добавлено: импорт из bot.py
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import Update
from bot import dp, router, init_bot


# >>> создаём Flask
app = Flask(__name__)

init_db()

# >>> конфиг токена (используем API_TOKEN, как в bot.py;
# >>> на Render должен быть Environment Variable API_TOKEN)
API_TOKEN = os.getenv("API_TOKEN")
if not API_TOKEN:
    raise RuntimeError("API_TOKEN is not set")

# >>> создаём Bot и Dispatcher один раз
bot = Bot(
    token=API_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML),
)
# dp уже создан внутри bot.py, router уже включён в dp
# (dp = Dispatcher(); router = Router(); dp.include_router(router))
WEBHOOK_URL = "https://coffeebudybot.onrender.com/webhook"


# >>> инициализируем глобальный bot внутри bot.py,
# >>> чтобы save_photo_locally и save_to_database могли работать
async def _init_bot():
    await init_bot(bot)

# при импорте модуля запускаем инициализацию в текущем event loop
loop = asyncio.get_event_loop()
loop.run_until_complete(_init_bot())


def parse_date_str(s):
    if not s:
        return None
    for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unknown date format: {s}")


@app.route("/api/reports")
def api_reports():
    db = SessionLocal()
    try:
        reports = (
            db.query(CleaningReport)
            .options(joinedload(CleaningReport.location))
            .order_by(CleaningReport.created_at.desc())
            .limit(100)
            .all()
        )
        data = []
        for r in reports:
            data.append(
                {
                    "id": r.id,
                    "location": r.location.name if r.location else None,
                    "date": r.created_at.strftime("%d.%m.%Y %H:%M") if r.created_at else None,
                    "cost": r.total_cost,
                    "supplies_count": len(r.supplies) if r.supplies else 0,
                }
            )
        return jsonify(data)
    finally:
        db.close()


@app.route("/")
def dashboard():
    db = SessionLocal()
    try:
        start_param = request.args.get("start", "")
        end_param = request.args.get("end", "")

        if start_param:
            start_date = parse_date_str(start_param)
        else:
            start_date = (datetime.now() - timedelta(days=30)).date()

        if end_param:
            end_date = parse_date_str(end_param)
        else:
            end_date = datetime.now().date()

        start_dt = datetime.combine(start_date, datetime.min.time())
        end_dt = datetime.combine(end_date, datetime.max.time())

        locations = get_all_locations()

        recentreports = (
            db.query(CleaningReport)
            .options(joinedload(CleaningReport.location))
            .filter(CleaningReport.created_at >= start_dt)
            .filter(CleaningReport.created_at <= end_dt)
            .order_by(CleaningReport.created_at.desc())
            .limit(1000)
            .all()
        )

        period_totalcost = (
            db.query(func.coalesce(func.sum(CleaningReport.total_cost), 0))
            .filter(
                CleaningReport.created_at >= start_dt,
                CleaningReport.created_at <= end_dt,
            )
            .scalar()
            or 0
        )

        all_totalcost = (
            db.query(func.coalesce(func.sum(CleaningReport.total_cost), 0))
            .scalar()
            or 0
        )
        all_reportcount = db.query(func.count(CleaningReport.id)).scalar() or 0
        currentyear = datetime.now().year

        locationstats = []
        for loc in locations:
            try:
                summary = get_location_summary(loc.name)
            except Exception:
                summary = {}
            locationstats.append(summary)

        monthlybylocation = {}
        for loc in locations:
            try:
                monthlybylocation[loc.name] = get_monthly_supplies_by_location(loc.name)
            except Exception:
                monthlybylocation[loc.name] = {}

        recentreports_by_location = {}
        for r in recentreports:
            if not r.location:
                continue
            loc_id = r.location.id
            recentreports_by_location.setdefault(loc_id, []).append(r)

        return render_template(
            "dashboard.html",
            locations=locations,
            recentreports=recentreports,
            recentreports_by_location=recentreports_by_location,
            totalcost=round(period_totalcost, 2),
            reportcount=len(recentreports),
            currentdate=datetime.now().strftime("%d.%m.%Y"),
            start_date=start_date.strftime("%d.%m.%Y"),
            end_date=end_date.strftime("%d.%m.%Y"),
            currentyear=currentyear,
            all_totalcost=round(all_totalcost, 2),
            all_reportcount=all_reportcount,
            locationstats=locationstats,
            monthlybylocation=monthlybylocation,
        )
    finally:
        db.close()


# >>> новый роут для Telegram webhook
@app.route("/webhook", methods=["POST"])
def telegram_webhook():
    data = request.get_json(force=True, silent=True)
    if not data:
        return {"ok": False}, 400

    loop = asyncio.get_event_loop()
    loop.create_task(dp.feed_raw_update(bot, data))

    return {"ok": True}, 200


@app.before_first_request
def setup_webhook():
    async def _set():
        await bot.set_webhook(WEBHOOK_URL)
        print("WEBHOOK SET TO", WEBHOOK_URL)
    asyncio.get_event_loop().create_task(_set())

if __name__ == "__main__":
    # Локальный запуск (на Render будет gunicorn app:app)
    app.run(host="0.0.0.0", port=5000, debug=True)
