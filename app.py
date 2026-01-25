import os
import asyncio
from datetime import datetime, timedelta

from flask import Flask, render_template, jsonify, request, redirect, url_for, Response
from sqlalchemy.orm import joinedload
from sqlalchemy import func

from models import SessionLocal, CleaningReport, init_db
from database import (
    get_all_locations,
    get_location_summary,
    get_monthly_supplies_by_location,
    # склад:
    list_inventory_items,
    get_inventory_dashboard_data,
    set_location_stock,
    create_inventory_item,
    update_inventory_item,
    delete_inventory_item,
    get_low_stock_alerts,
    get_preset_categories,
)

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from bot import dp, init_bot

app = Flask(__name__)

init_db()

API_TOKEN = os.getenv("API_TOKEN")
if not API_TOKEN:
    raise RuntimeError("API_TOKEN is not set")

bot = Bot(
    token=API_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML),
)

WEBHOOK_URL = "https://coffeebudybot.onrender.com/webhook"

# один общий event loop на процесс
loop = asyncio.new_event_loop()
asyncio.set_event_loop(loop)

_bot_inited = False


async def _init_bot_async():
    await init_bot(bot)


def ensure_bot_inited():
    global _bot_inited
    if not _bot_inited:
        print(">>> init_bot() start")
        loop.run_until_complete(_init_bot_async())
        _bot_inited = True
        print(">>> init_bot() done")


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

        # алерты по складу для метрики
        inventory_data = get_inventory_dashboard_data()
        alert_items_count = 0
        for _id, item in inventory_data.items():
            if item["below_global_min"]:
                alert_items_count += 1
                continue
            for s in item["locations"]:
                if s["below_min"]:
                    alert_items_count += 1
                    break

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
            alert_items_count=alert_items_count,
            active_page="dashboard",
        )
    finally:
        db.close()


@app.route("/export/reports")
def export_reports_csv():
    """Экспорт отчётов за период в CSV."""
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

        reports = (
            db.query(CleaningReport)
            .options(joinedload(CleaningReport.location))
            .filter(CleaningReport.created_at >= start_dt)
            .filter(CleaningReport.created_at <= end_dt)
            .order_by(CleaningReport.created_at.desc())
            .all()
        )

        lines = ["id;location;date;start_time;end_time;user_id;total_cost"]
        for r in reports:
            loc_name = r.location.name if r.location else ""
            date_str = r.created_at.strftime("%d.%m.%Y") if r.created_at else ""
            start_str = r.start_time.strftime("%H:%M") if r.start_time else ""
            end_str = r.end_time.strftime("%H:%M") if r.end_time else ""
            user_id = r.user_id or ""
            total_cost = r.total_cost or 0
            line = f"{r.id};{loc_name};{date_str};{start_str};{end_str};{user_id};{total_cost}"
            lines.append(line)

        csv_data = "\n".join(lines)
        filename = f"reports_{start_date.strftime('%Y%m%d')}_{end_date.strftime('%Y%m%d')}.csv"

        return Response(
            csv_data,
            mimetype="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f"attachment; filename={filename}",
            },
        )
    finally:
        db.close()


@app.route("/export/inventory")
def export_inventory_csv():
    """Экспорт текущего состояния склада в CSV."""
    inventory_data = get_inventory_dashboard_data()

    lines = ["item_id;name;unit;global_stock;min_global_stock;location;location_stock;min_location_stock"]
    for _id, item in inventory_data.items():
        base = f"{item['item_id']};{item['name']};{item['unit']};{item['global_stock']};{item['min_global_stock']}"
        if item["locations"]:
            for s in item["locations"]:
                loc_name = s["location_name"] or ""
                line = f"{base};{loc_name};{s['current_stock']};{s['min_location_stock']}"
                lines.append(line)
        else:
            line = f"{base};;;"
            lines.append(line)

    csv_data = "\n".join(lines)
    filename = "inventory.csv"

    return Response(
        csv_data,
        mimetype="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename={filename}",
        },
    )


@app.route("/inventory", methods=["GET", "POST"])
def inventory():
    """
    Страница склада.
    GET: показывает таблицу номенклатуры и остатков по локациям.
    POST: простейшие операции редактирования (добавить/обновить/удалить/обновить остаток).
    """
    if request.method == "POST":
        action = request.form.get("action")

        # Добавить номенклатуру
        if action == "create_item":
            name = request.form.get("name") or ""
            unit = request.form.get("unit") or ""
            global_stock = float(request.form.get("global_stock") or 0)
            min_global_stock = float(request.form.get("min_global_stock") or 0)
            create_inventory_item(
                name=name,
                unit=unit,
                global_stock=global_stock,
                min_global_stock=min_global_stock,
            )
            return redirect(url_for("inventory"))

        # Обновить номенклатуру
        if action == "update_item":
            item_id = int(request.form.get("item_id"))
            name = request.form.get("name")
            unit = request.form.get("unit")
            global_stock = request.form.get("global_stock")
            min_global_stock = request.form.get("min_global_stock")
            update_inventory_item(
                item_id=item_id,
                name=name,
                unit=unit,
                global_stock=float(global_stock) if global_stock not in (None, "") else None,
                min_global_stock=float(min_global_stock) if min_global_stock not in (None, "") else None,
            )
            return redirect(url_for("inventory"))

        # Удалить номенклатуру
        if action == "delete_item":
            item_id = int(request.form.get("item_id"))
            delete_inventory_item(item_id)
            return redirect(url_for("inventory"))

        # Установить/обновить остаток по локации
        if action == "set_location_stock":
            item_id = int(request.form.get("item_id"))
            location_id = int(request.form.get("location_id"))
            current_stock = float(request.form.get("current_stock") or 0)
            min_location_stock = request.form.get("min_location_stock")
            set_location_stock(
                location_id=location_id,
                item_id=item_id,
                current_stock=current_stock,
                min_location_stock=float(min_location_stock) if min_location_stock not in (None, "") else None,
            )
            return redirect(url_for("inventory"))

    # GET: данные для отображения
    inventory_data = get_inventory_dashboard_data()
    locations = get_all_locations()
    preset_categories = get_preset_categories()
    return render_template(
        "inventory.html",
        inventory_data=inventory_data,
        locations=locations,
        preset_categories=preset_categories,
        active_page="inventory",
        currentdate=datetime.now().strftime("%d.%m.%Y"),
    )


@app.route("/api/low_stock")
def api_low_stock():
    """API для алертов по складу (бот/интеграции)."""
    alerts = get_low_stock_alerts()
    return jsonify(alerts)


@app.route("/webhook", methods=["POST"])
def telegram_webhook():
    ensure_bot_inited()

    print(">>> /webhook called")
    data = request.get_json(force=True, silent=True)
    print(">>> incoming json:", data)

    if not data:
        return "no data", 400

    # используем один и тот же loop для всех апдейтов
    loop.run_until_complete(dp.feed_raw_update(bot, data))

    return "ok", 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
