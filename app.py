import os
import asyncio
import hmac
import hashlib
from datetime import datetime, timedelta
from calendar import monthrange

from flask import (
    Flask,
    render_template,
    jsonify,
    request,
    redirect,
    url_for,
    Response,
    session,
    abort,
)
from sqlalchemy.orm import joinedload
from sqlalchemy import func
from werkzeug.security import check_password_hash

from models import SessionLocal, CleaningReport, User, Location, DailySales, init_db
from database import (
    get_all_locations,
    get_location_summary,
    get_monthly_supplies_by_location,
    # склад:
    get_inventory_dashboard_data,
    get_low_stock_alerts,
    get_preset_categories,
    create_inventory_purchase,
    update_inventory_purchase,
    delete_inventory_purchase,
    list_recent_purchases,
    # финансы:
    create_or_update_daily_sales,
    create_or_update_monthly_fixed_costs,
    get_monthly_finance_summary,
    get_monthly_fixed_costs,
    _env_float,
    _env_int,
)

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from bot import dp, init_bot

app = Flask(__name__)

_flask_secret = os.getenv("FLASK_SECRET_KEY") or "dev-secret"
app.secret_key = _flask_secret

init_db()

API_TOKEN = os.getenv("API_TOKEN")
if not API_TOKEN:
    raise RuntimeError("API_TOKEN is not set")

bot = Bot(
    token=API_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML),
)

WEBHOOK_URL = os.getenv("WEBHOOK_URL", "")

TG_BOT_USERNAME = (os.getenv("TG_BOT_USERNAME") or "").strip().lstrip("@")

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


# ==================== АВТОРИЗАЦИЯ / РОЛИ ====================

ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()}


def is_admin_telegram_id(telegram_id: int) -> bool:
    return telegram_id in ADMIN_IDS


def get_current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    db = SessionLocal()
    try:
        return db.query(User).filter(User.id == uid).first()
    finally:
        db.close()


def login_required(f):
    from functools import wraps

    @wraps(f)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            next_url = request.path
            return redirect(url_for("login", next=next_url))
        return f(*args, **kwargs)

    return wrapper


def admin_required(f):
    from functools import wraps

    @wraps(f)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user or user.role != "admin":
            abort(403)
        return f(*args, **kwargs)

    return wrapper


@app.context_processor
def inject_user():
    user = get_current_user()
    return {
        "current_user": user,
        "current_role": user.role if user else None,
        "tg_bot_username": TG_BOT_USERNAME,
    }


def verify_telegram_auth(data: dict, bot_token: str) -> bool:
    received_hash = data.get("hash")
    if not received_hash:
        return False

    auth_data = {k: v for k, v in data.items() if k != "hash"}
    data_check_arr = [f"{k}={auth_data[k]}" for k in sorted(auth_data.keys())]
    data_check_string = "\n".join(data_check_arr)

    secret_key = hashlib.sha256(bot_token.encode()).digest()
    calculated_hash = hmac.new(
        secret_key, data_check_string.encode(), hashlib.sha256
    ).hexdigest()

    return hmac.compare_digest(calculated_hash, received_hash)


@app.route("/auth/telegram", methods=["GET", "POST"])
def telegram_auth():
    print(">>> /auth/telegram called")
    print(">>> args:", dict(request.args))
    print(">>> form:", dict(request.form))

    data = dict(request.args)
    if not data:
        data = dict(request.form)

    if not data:
        print(">>> telegram_auth: no data")
        abort(400)

    if not verify_telegram_auth(data, API_TOKEN):
        print(">>> telegram_auth: invalid hash")
        abort(403)

    telegram_id_raw = data.get("id")
    try:
        telegram_id = int(telegram_id_raw)
    except (TypeError, ValueError):
        print(">>> telegram_auth: invalid telegram id", telegram_id_raw)
        abort(400)

    username = data.get("username") or data.get("first_name") or f"user_{telegram_id}"
    print(">>> telegram_auth: ok, telegram_id=", telegram_id, "username=", username)

    if not is_admin_telegram_id(telegram_id):
        print(f">>> telegram_auth: access denied for non-admin {telegram_id}")
        return render_template("access_denied.html"), 403

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if not user:
            user = User(
                username=username,
                password="",
                role="admin",
            )
            db.add(user)
            db.commit()
            db.refresh(user)
            print(">>> telegram_auth: created admin user id=", user.id)
        else:
            if user.role != "admin":
                user.role = "admin"
                db.commit()
                print(">>> telegram_auth: upgraded user to admin id=", user.id)
            print(">>> telegram_auth: existing user id=", user.id)

        session["user_id"] = user.id
        session["role"] = user.role

        next_url = request.args.get("next") or url_for("dashboard")
        print(">>> telegram_auth: redirect to", next_url)
        return redirect(next_url)
    finally:
        db.close()


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        db = SessionLocal()
        try:
            user = db.query(User).filter(User.username == username).first()
        finally:
            db.close()

        if user and user.password and check_password_hash(user.password, password):
            session["user_id"] = user.id
            session["role"] = user.role
            next_url = request.args.get("next") or url_for("dashboard")
            return redirect(next_url)
        else:
            error = "Неверный логин или пароль"

    return render_template("login.html", error=error, tg_bot_username=TG_BOT_USERNAME)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/debug_users", methods=["GET", "POST"])
@admin_required
def debug_users():
    if os.getenv("ENABLE_DEBUG_USERS", "0") != "1":
        abort(404)

    db = SessionLocal()
    try:
        if request.method == "POST":
            user_id = request.form.get("user_id")
            new_role = request.form.get("role")

            if user_id and new_role in ("admin", "worker"):
                user = db.query(User).filter(User.id == int(user_id)).first()
                if user:
                    user.role = new_role
                    db.commit()

        users = db.query(User).all()
    except Exception as e:
        db.rollback()
        return f"Error: {e}", 500
    finally:
        db.close()

    rows = []
    for u in users:
        rows.append(
            f"<tr>"
            f"<td>{u.id}</td>"
            f"<td>{u.username}</td>"
            f"<td>{u.role}</td>"
            f"</tr>"
        )

    rows_html = "\n".join(rows)

    html = f"""
    <html>
    <head>
        <meta charset="utf-8">
        <title>Debug users</title>
    </head>
    <body>
        <h1>Users</h1>
        <table border="1" cellpadding="5" cellspacing="0">
            <tr><th>id</th><th>username</th><th>role</th></tr>
            {rows_html}
        </table>

        <h2>Change role</h2>
        <form method="post">
            <label>User ID:
                <input type="number" name="user_id" required>
            </label>
            <label>Role:
                <select name="role">
                    <option value="worker">worker</option>
                    <option value="admin">admin</option>
                </select>
            </label>
            <button type="submit">Update role</button>
        </form>
    </body>
    </html>
    """
    return html


# ==================== API / ДАШБОРД ====================

@app.get("/health")
def health():
    return "ok", 200


@app.route("/api/reports")
@login_required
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
@app.route("/dashboard")
@admin_required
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
        all_reportcount = db.query(CleaningReport.id).count() or 0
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
@admin_required
def export_reports_csv():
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


@app.route("/export/photo-report")
@admin_required
def export_photo_report():
    return Response(
        "Экспорт фотоотчёта пока в разработке.\n"
        "В отчёты уже сохраняется Telegram file_id основного фото, "
        "но сам ZIP-экспорт ещё не реализован.",
        mimetype="text/plain; charset=utf-8",
    )


@app.route("/export/inventory")
@admin_required
def export_inventory_csv():
    inventory_data = get_inventory_dashboard_data()

    lines = [
        "item_id;name;unit;global_stock;min_global_stock;location;location_stock;min_location_stock"
    ]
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


# =============== /inventory: склад и закупки ======================

@app.route("/inventory", methods=["GET", "POST"])
@admin_required
def inventory():
    if request.method == "POST":
        action = request.form.get("action")

        if action == "add_purchase":
            item_id = int(request.form.get("item_id") or 0)
            quantity_str = request.form.get("purchase_quantity") or ""
            unit_cost_str = request.form.get("purchase_unit_cost") or ""

            try:
                quantity = float(quantity_str.replace(",", ".")) if quantity_str else 0.0
                unit_cost = float(unit_cost_str.replace(",", ".")) if unit_cost_str else 0.0
            except ValueError:
                return redirect(url_for("inventory"))

            if item_id > 0 and quantity > 0 and unit_cost > 0:
                print("DEBUG add_purchase:", item_id, quantity, unit_cost)
                create_inventory_purchase(
                    item_id=item_id,
                    quantity=quantity,
                    unit_cost=unit_cost,
                )

            return redirect(url_for("inventory"))

        if action == "delete_purchase":
            purchase_id = int(request.form.get("purchase_id") or 0)
            if purchase_id > 0:
                delete_inventory_purchase(purchase_id)
            return redirect(url_for("inventory"))

        if action == "edit_purchase":
            purchase_id = int(request.form.get("purchase_id") or 0)
            qty_str = request.form.get("edit_quantity") or ""
            cost_str = request.form.get("edit_unit_cost") or ""

            try:
                new_qty = float(qty_str.replace(",", ".")) if qty_str else 0.0
                new_cost = float(cost_str.replace(",", ".")) if cost_str else 0.0
            except ValueError:
                return redirect(url_for("inventory"))

            if purchase_id > 0 and new_qty > 0 and new_cost > 0:
                update_inventory_purchase(purchase_id, new_qty, new_cost)

            return redirect(url_for("inventory"))

    inventory_data = get_inventory_dashboard_data()

    preset = get_preset_categories()
    ingredients = []
    consumables = []

    for cat in preset:
        if cat["code"] == "ingredients":
            for it in cat["items"]:
                ingredients.append({"name": it["name"], "unit": it["unit"]})
        elif cat["code"] in ("equipment", "other"):
            for it in cat["items"]:
                consumables.append({"name": it["name"], "unit": it["unit"]})

    items_by_name = {item["name"]: item for item in inventory_data.values()}

    def attach_id(lst):
        result = []
        for it in lst:
            name = it["name"]
            base = items_by_name.get(name)
            if base:
                result.append(
                    {
                        "id": base["item_id"],
                        "name": name,
                        "unit": base["unit"],
                    }
                )
        return result

    ingredients_with_ids = attach_id(ingredients)
    consumables_with_ids = attach_id(consumables)

    purchases = list_recent_purchases(limit=50)

    return render_template(
        "inventory.html",
        inventory_data=inventory_data,
        ingredients=ingredients_with_ids,
        consumables=consumables_with_ids,
        purchases=purchases,
        active_page="inventory",
        currentdate=datetime.now().strftime("%d.%м.%Y"),
    )


@app.route("/api/low_stock")
@admin_required
def api_low_stock():
    alerts = get_low_stock_alerts()
    return jsonify(alerts)


# ==================== ФИНАНСЫ ====================

def _to_float_or_none(val):
    if val is None or val == "":
        return None
    try:
        return float(str(val).replace(",", "."))
    except ValueError:
        return None


@app.route("/finance", methods=["GET", "POST"])
@admin_required
def finance():
    locations = get_all_locations()
    now = datetime.now()

    year = request.args.get("year", default=now.year, type=int)
    month = request.args.get("month", default=now.month, type=int)

    if not month or month < 1 or month > 12:
        month = now.month
    if not year or year < 2000 or year > 2100:
        year = now.year

    location_id = request.values.get("location_id", type=int)
    selected_location_id = str(location_id) if location_id else ""

    month_start_date = datetime(year, month, 1).date()
    month_end_day = monthrange(year, month)[1]
    month_end_date = datetime(year, month, month_end_day).date()

    period_start_str = request.args.get("period_start", "")
    period_end_str = request.args.get("period_end", "")

    try:
        period_start_date = datetime.strptime(period_start_str, "%Y-%m-%d").date() if period_start_str else month_start_date
    except ValueError:
        period_start_date = month_start_date

    try:
        period_end_date = datetime.strptime(period_end_str, "%Y-%m-%d").date() if period_end_str else month_end_date
    except ValueError:
        period_end_date = month_end_date

    if period_end_date < period_start_date:
        period_end_date = period_start_date

    message = None
    error = None

    if request.method == "POST":
        if not location_id:
            error = "Не выбрана локация"
        else:
            action = request.form.get("action")

            if action == "save_daily_sales":
                date_str = request.form.get("date")
                revenue_total = float(request.form.get("revenue_total") or 0)
                revenue_cash = float(request.form.get("revenue_cash") or 0)
                revenue_card = float(request.form.get("revenue_card") or 0)
                checks_count = int(request.form.get("checks_count") or 0)

                try:
                    date_obj = datetime.strptime(date_str, "%Y-%m-%d")
                    ok = create_or_update_daily_sales(
                        location_id=location_id,
                        date=date_obj,
                        revenue_total=revenue_total,
                        revenue_cash=revenue_cash,
                        revenue_card=revenue_card,
                        checks_count=checks_count,
                    )
                    message = "Дневная выручка сохранена" if ok else "Ошибка при сохранении дневной выручки"
                except Exception as e:
                    error = f"Неверный формат даты: {e}"

            elif action == "save_monthly_costs":
                rent = _to_float_or_none(request.form.get("rent"))
                payroll = _to_float_or_none(request.form.get("payroll"))
                logistics = _to_float_or_none(request.form.get("logistics"))
                other = _to_float_or_none(request.form.get("other"))

                sbp_manual = _to_float_or_none(request.form.get("sbp_commission_manual"))
                terminal_manual = _to_float_or_none(request.form.get("terminal_commission_manual"))
                vendista_service_manual = _to_float_or_none(request.form.get("vendista_service_manual"))
                taxes = _to_float_or_none(request.form.get("taxes"))

                ok = create_or_update_monthly_fixed_costs(
                    location_id=location_id,
                    year=year,
                    month=month,
                    rent=rent,
                    payroll=payroll,
                    logistics=logistics,
                    sbp_commission_manual=sbp_manual,
                    terminal_commission_manual=terminal_manual,
                    vendista_service_manual=vendista_service_manual,
                    taxes=taxes,
                    other=other,
                )
                message = "Постоянные расходы за месяц сохранены" if ok else "Ошибка при сохранении постоянных расходов"

        return redirect(
            url_for(
                "finance",
                location_id=location_id,
                year=year,
                month=month,
                period_start=period_start_date.strftime("%Y-%m-%d"),
                period_end=period_end_date.strftime("%Y-%m-%d"),
            )
        )

    finance_summary = None
    if location_id:
        try:
            finance_summary = get_monthly_finance_summary(location_id, year, month)
        except Exception as e:
            error = error or f"Ошибка расчёта финансов: {e}"
            finance_summary = None

    if location_id:
        db = SessionLocal()
        try:
            period_start_dt = datetime.combine(period_start_date, datetime.min.time())
            period_end_dt = datetime.combine(period_end_date, datetime.max.time())

            totals = (
                db.query(
                    func.coalesce(func.sum(DailySales.revenue_total), 0).label("total"),
                    func.coalesce(func.sum(DailySales.revenue_cash), 0).label("cash"),
                    func.coalesce(func.sum(DailySales.revenue_card), 0).label("card"),
                    func.coalesce(func.sum(DailySales.checks_count), 0).label("checks"),
                )
                .filter(DailySales.location_id == location_id)
                .filter(DailySales.date >= period_start_dt)
                .filter(DailySales.date <= period_end_dt)
                .one()
            )

            revenue_total_period = float(totals.total or 0.0)
            revenue_cash_period = float(totals.cash or 0.0)
            revenue_card_period = float(totals.card or 0.0)
            checks_period = int(totals.checks or 0)

            cogs_rows = (
                db.query(CleaningReport.total_cost)
                .filter(CleaningReport.location_id == location_id)
                .filter(CleaningReport.created_at >= period_start_dt)
                .filter(CleaningReport.created_at <= period_end_dt)
                .all()
            )
            cogs_period = float(sum(r[0] or 0.0 for r in cogs_rows))
        finally:
            db.close()
    else:
        revenue_total_period = revenue_cash_period = revenue_card_period = 0.0
        checks_period = 0
        cogs_period = 0.0

    gross_profit_period = revenue_total_period - cogs_period

    if location_id:
        fixed_dict = get_monthly_fixed_costs(location_id, year, month)
    else:
        fixed_dict = {
            "rent": 0.0,
            "payroll": 0.0,
            "logistics": 0.0,
            "sbp_commission": 0.0,
            "terminal_commission": 0.0,
            "vendista_service": 0.0,
            "taxes": 0.0,
            "other": 0.0,
        }

    vendista_service_eff = float(fixed_dict.get("vendista_service", 0.0) or 0.0)
    if vendista_service_eff <= 0:
        per_terminal = _env_float("VENDISTA_SERVICE_PER_TERMINAL_RUB", 70.0)
        terminals_count = _env_int("VENDISTA_TERMINALS_COUNT", 1)
        if terminals_count < 1:
            terminals_count = 1
        vendista_service_eff = per_terminal * terminals_count

    fixed_month_total = (
        float(fixed_dict.get("rent", 0.0) or 0.0)
        + float(fixed_dict.get("payroll", 0.0) or 0.0)
        + float(fixed_dict.get("logistics", 0.0) or 0.0)
        + float(fixed_dict.get("other", 0.0) or 0.0)
        + float(vendista_service_eff or 0.0)
    )

    if finance_summary:
        revenue_total_month = finance_summary.get("revenue_total", 0.0)
        revenue_card_month = finance_summary.get("revenue_card", 0.0)
    else:
        revenue_total_month = 0.0
        revenue_card_month = 0.0

    sbp_override = float(fixed_dict.get("sbp_commission", 0.0) or 0.0)
    terminal_override = float(fixed_dict.get("terminal_commission", 0.0) or 0.0)
    taxes_override = float(fixed_dict.get("taxes", 0.0) or 0.0)

    # Use automatic values when manual overrides are not set.
    sbp_month = sbp_override if sbp_override > 0 else (0.024 * revenue_card_month)
    terminal_month = terminal_override if terminal_override > 0 else (0.001 * revenue_card_month)
    taxes_month = taxes_override if taxes_override > 0 else (0.10 * revenue_total_month)

    days_in_month = (month_end_date - month_start_date).days + 1
    days_in_period = (period_end_date - period_start_date).days + 1
    if days_in_month <= 0:
        days_in_month = 1

    period_share = days_in_period / days_in_month

    fixed_period = fixed_month_total * period_share
    sbp_period = sbp_month * period_share
    terminal_period = terminal_month * period_share
    taxes_period = taxes_month * period_share

    net_profit_period = gross_profit_period - fixed_period - sbp_period - terminal_period - taxes_period

    if finance_summary is None:
        finance_summary = {}

    finance_summary.update(
        {
            "revenue_total_period": round(revenue_total_period, 2),
            "revenue_cash_period": round(revenue_cash_period, 2),
            "revenue_card_period": round(revenue_card_period, 2),
            "checks_period": checks_period,
            "cogs_period": round(cogs_period, 2),
            "gross_profit_period": round(gross_profit_period, 2),
            "net_profit_period": round(net_profit_period, 2),
            "rent": fixed_dict.get("rent", 0.0),
            "payroll": fixed_dict.get("payroll", 0.0),
            "logistics": fixed_dict.get("logistics", 0.0),
            "other": fixed_dict.get("other", 0.0),
            "sbp_commission": sbp_month,
            "terminal_commission": terminal_month,
            "vendista_service": vendista_service_eff,
            "taxes": taxes_month,
        }
    )

    daily_report = None
    if location_id:
        db = SessionLocal()
        try:
            totals = (
                db.query(
                    func.coalesce(func.sum(DailySales.revenue_total), 0).label("total"),
                    func.coalesce(func.sum(DailySales.revenue_cash), 0).label("cash"),
                    func.coalesce(func.sum(DailySales.revenue_card), 0).label("card"),
                    func.coalesce(func.sum(DailySales.checks_count), 0).label("checks"),
                )
                .filter(DailySales.location_id == location_id)
                .filter(DailySales.date >= datetime.combine(period_start_date, datetime.min.time()))
                .filter(DailySales.date <= datetime.combine(period_end_date, datetime.max.time()))
                .one()
            )

            daily_report = {
                "total": float(totals.total or 0),
                "cash": float(totals.cash or 0),
                "card": float(totals.card or 0),
                "checks": int(totals.checks or 0),
            }
        finally:
            db.close()

    return render_template(
        "finance.html",
        locations=locations,
        current_location_id=location_id,
        selected_location_id=selected_location_id,
        year=year,
        month=month,
        finance=finance_summary,
        message=message,
        error=error,
        active_page="finance",
        currentdate=datetime.now().strftime("%d.%m.%Y"),
        period_start=period_start_date.strftime("%Y-%m-%d"),
        period_end=period_end_date.strftime("%Y-%m-%d"),
        daily_start=period_start_date.strftime("%Y-%m-%d"),
        daily_end=period_end_date.strftime("%Y-%m-%d"),
        daily_report=daily_report,
    )


# ============== DEBUG: DAILY SALES ПО ПЕРИОДУ ==============

@app.route("/debug/daily_sales")
@admin_required
def debug_daily_sales():
    location_id = request.args.get("location_id", type=int)
    start_str = request.args.get("start")  # YYYY-MM-DD
    end_str = request.args.get("end")      # YYYY-MM-DD
    if not location_id or not start_str or not end_str:
        return "usage: /debug/daily_sales?location_id=1&start=2025-02-01&end=2025-02-07", 400

    try:
        start_date = datetime.strptime(start_str, "%Y-%m-%d").date()
        end_date = datetime.strptime(end_str, "%Y-%m-%d").date()
    except ValueError as e:
        return f"bad date: {e}", 400

    if end_date < start_date:
        end_date = start_date

    db = SessionLocal()
    try:
        rows = (
            db.query(DailySales)
            .filter(DailySales.location_id == location_id)
            .filter(DailySales.date >= datetime.combine(start_date, datetime.min.time()))
            .filter(DailySales.date <= datetime.combine(end_date, datetime.max.time()))
            .order_by(DailySales.date.asc())
            .all()
        )
    finally:
        db.close()

    total = sum(float(r.revenue_total or 0) for r in rows)

    lines = [f"location_id={location_id}, period={start_str}..{end_str}", f"sum={total:.2f}"]
    for r in rows:
        lines.append(
            f"{r.date.date()}  total={r.revenue_total:.2f}  cash={r.revenue_cash:.2f}  card={r.revenue_card:.2f}  checks={r.checks_count}"
        )

    return "<pre>" + "\n".join(lines) + "</pre>"


# ==================== TELEGRAM WEBHOOK ====================

@app.route("/webhook", methods=["POST"])
def telegram_webhook():
    ensure_bot_inited()

    print(">>> /webhook called")
    data = request.get_json(force=True, silent=True)
    print(">>> incoming json:", data)

    if not data:
        return "no data", 400

    loop.run_until_complete(dp.feed_raw_update(bot, data))

    return "ok", 200

# ============== DEBUG: RAW VENDISTA TRANSACTIONS ==============

@app.route("/debug/vendista_transactions")
@admin_required
def debug_vendista_transactions():
    from database import vendista_fetch_transactions, VENDISTA_TERMINALS_BY_LOCATION_ID
    
    location_id = request.args.get("location_id", type=int)
    start_str = request.args.get("start")  # YYYY-MM-DD
    end_str = request.args.get("end")      # YYYY-MM-DD
    dump = request.args.get("dump", type=int)  # 1 -> add raw samples
    dump_id = request.args.get("dump_id")      # specific tx id to dump
    
    if not location_id or not start_str or not end_str:
        return "usage: /debug/vendista_transactions?location_id=5&start=2026-02-01&end=2026-02-07", 400

    try:
        start_date = datetime.strptime(start_str, "%Y-%m-%d")
        end_date = datetime.strptime(end_str, "%Y-%m-%d")
        end_date = end_date.replace(hour=23, minute=59, second=59)
    except ValueError as e:
        return f"bad date: {e}", 400

    term_ids = VENDISTA_TERMINALS_BY_LOCATION_ID.get(location_id, [])
    if not term_ids:
        return f"No terminals mapped for location_id={location_id}", 400

    all_transactions = []
    for term_id in term_ids:
        try:
            items = vendista_fetch_transactions(term_id, start_date, end_date)
            all_transactions.extend(items)
        except Exception as e:
            return f"Error fetching from TermId={term_id}: {e}", 500

    lines = [
        f"location_id={location_id}, period={start_str}..{end_str}",
        f"terminals={term_ids}",
        f"total_transactions={len(all_transactions)}",
        "",
        "id | time | result | status | response_code | reverse_id | reverse_time | mti | sum | type"
    ]

    total_sum = 0.0
    filtered_sum = 0.0
    filtered_count = 0
    filtered_sum_rc0 = 0.0
    filtered_count_rc0 = 0
    filtered_sum_rc0_no_reverse = 0.0
    filtered_count_rc0_no_reverse = 0
    by_item = {}

    for tx in all_transactions:
        tx_id = tx.get("id", "")
        time_str = tx.get("time", "")
        result = tx.get("result", "")
        status = tx.get("status", "")
        sum_raw = tx.get("sum", 0)
        response_code = tx.get("response_code", "")
        reverse_id = tx.get("reverse_id", "")
        reverse_time = tx.get("reverse_time", "")
        mti = tx.get("mti", "")
        tx_type = tx.get("type", "")
        machine_item = tx.get("machine_item") or []
        machine_item_ids = []
        for mi in machine_item:
            if not isinstance(mi, dict):
                continue
            mid = mi.get("machine_item_id")
            if mid is not None:
                machine_item_ids.append(str(mid))

        try:
            amount_rub = float(int(sum_raw)) / 100.0
        except (TypeError, ValueError):
            amount_rub = 0.0

        total_sum += amount_rub

        try:
            result_int = int(result)
            status_int = int(status)
        except (TypeError, ValueError):
            result_int = 0
            status_int = 0

        try:
            response_code_int = int(response_code)
        except (TypeError, ValueError):
            response_code_int = 0

        try:
            reverse_id_int = int(reverse_id)
        except (TypeError, ValueError):
            reverse_id_int = 0

        # Vendista success uses response_code=0 (ISO "00")
        is_filtered = result_int == 1 and status_int == 1 and response_code_int == 0 and amount_rub > 0
        is_rc0 = result_int == 1 and status_int == 1 and response_code_int == 0 and amount_rub > 0
        is_rc0_no_reverse = is_rc0 and reverse_id_int == 0 and not reverse_time

        if is_filtered:
            filtered_sum += amount_rub
            filtered_count += 1
            marker = "✓"
        else:
            marker = "✗"

        if is_rc0:
            filtered_sum_rc0 += amount_rub
            filtered_count_rc0 += 1

        if is_rc0_no_reverse:
            filtered_sum_rc0_no_reverse += amount_rub
            filtered_count_rc0_no_reverse += 1

        if machine_item_ids:
            for mid in machine_item_ids:
                agg = by_item.get(mid)
                if not agg:
                    agg = {"sum": 0.0, "count": 0}
                    by_item[mid] = agg
                agg["sum"] += amount_rub
                agg["count"] += 1

        lines.append(
            f"{marker} {tx_id} | {time_str} | result={result} | status={status} | response_code={response_code} | "
            f"reverse_id={reverse_id} | reverse_time={reverse_time} | mti={mti} | item_ids={','.join(machine_item_ids) or '-'} | {amount_rub:.2f} ₽ | type={tx_type}"
        )

    lines.insert(3, f"total_sum_all={total_sum:.2f} ₽")
    lines.insert(4, f"filtered_sum (result=1, status=1, response_code=0, >0)={filtered_sum:.2f} ₽")
    lines.insert(5, f"filtered_count={filtered_count}")
    lines.insert(6, f"filtered_sum (result=1, status=1, response_code=0, >0)={filtered_sum_rc0:.2f} ₽")
    lines.insert(7, f"filtered_count_rc0={filtered_count_rc0}")
    lines.insert(8, f"filtered_sum (rc=0, no reverse)={filtered_sum_rc0_no_reverse:.2f} ₽")
    lines.insert(9, f"filtered_count_rc0_no_reverse={filtered_count_rc0_no_reverse}")

    if by_item:
        lines.insert(10, "by_item_id (sum/count): " + ", ".join(
            f"{mid}={by_item[mid]['sum']:.2f}/{by_item[mid]['count']}"
            for mid in sorted(by_item, key=lambda x: int(x))
        ))

    if dump or dump_id:
        import json as _json
        lines.append("")
        lines.append("--- RAW SAMPLE ---")

        samples = []
        if dump_id:
            for tx in all_transactions:
                if str(tx.get("id")) == str(dump_id):
                    samples = [tx]
                    break
        else:
            samples = all_transactions[:3]

        if not samples:
            lines.append("no samples")
        else:
            for tx in samples:
                try:
                    lines.append(_json.dumps(tx, ensure_ascii=False, indent=2))
                except Exception as e:
                    lines.append(f"raw dump error: {e}")

    return "<pre>" + "\n".join(lines) + "</pre>"


if __name__ == "__main__":
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("DEBUG", "0") == "1"
    app.run(host=host, port=port, debug=debug)
