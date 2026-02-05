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
    list_inventory_items,
    get_inventory_dashboard_data,
    set_location_stock,
    create_inventory_item,
    update_inventory_item,
    delete_inventory_item,
    get_low_stock_alerts,
    get_preset_categories,
    # финансы:
    create_or_update_daily_sales,
    create_or_update_monthly_fixed_costs,
    get_monthly_finance_summary,
)

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from bot import dp, init_bot

app = Flask(__name__)

_flask_secret = os.getenv("FLASK_SECRET_KEY")
if not _flask_secret:
    raise RuntimeError("FLASK_SECRET_KEY is not set")
app.secret_key = _flask_secret

init_db()

API_TOKEN = os.getenv("API_TOKEN")
if not API_TOKEN:
    raise RuntimeError("API_TOKEN is not set")

bot = Bot(
    token=API_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML),
)

# Если нужно где-то использовать (например, в set_webhook.py), задавай через окружение
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "")

# username бота для Telegram Login Widget (ВАЖНО: без "@")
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
        # чтобы login.html (и другие шаблоны) всегда видели переменную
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

    # constant-time compare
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


# ==================== API / ДАШБОРД / ОТЧЁТЫ ====================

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


@app.route("/inventory", methods=["GET", "POST"])
@admin_required
def inventory():
    if request.method == "POST":
        action = request.form.get("action")

        if action == "create_item":
            name = request.form.get("name") or ""
            unit = request.form.get("unit") or ""
            global_stock = float(request.form.get("global_stock") or 0)
            min_global_stock = float(
                request.form.get("min_global_stock") or 0
            )
            create_inventory_item(
                name=name,
                unit=unit,
                global_stock=global_stock,
                min_global_stock=min_global_stock,
            )
            return redirect(url_for("inventory"))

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
                global_stock=float(global_stock)
                if global_stock not in (None, "")
                else None,
                min_global_stock=float(min_global_stock)
                if min_global_stock not in (None, "")
                else None,
            )
            return redirect(url_for("inventory"))

        if action == "delete_item":
            item_id = int(request.form.get("item_id"))
            delete_inventory_item(item_id)
            return redirect(url_for("inventory"))

        if action == "set_location_stock":
            item_id = int(request.form.get("item_id"))
            location_id = int(request.form.get("location_id"))
            current_stock = float(request.form.get("current_stock") or 0)
            min_location_stock = request.form.get("min_location_stock")
            set_location_stock(
                location_id=location_id,
                item_id=item_id,
                current_stock=current_stock,
                min_location_stock=float(min_location_stock)
                if min_location_stock not in (None, "")
                else None,
            )
            return redirect(url_for("inventory"))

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
@admin_required
def api_low_stock():
    alerts = get_low_stock_alerts()
    return jsonify(alerts)


# ==================== ФИНАНСОВЫЙ МОДУЛЬ ====================

def _to_float_or_none(val):
    if val is None or val == "":
        return None
    try:
        return float(val.replace(",", "."))
    except ValueError:
        return None


@app.route("/finance", methods=["GET", "POST"])
@admin_required
def finance():
    locations = get_all_locations()
    now = datetime.now()

    # GET параметры (год/месяц) — приводим к int безопасно
    year = request.args.get("year", default=now.year, type=int)
    month = request.args.get("month", default=now.month, type=int)

    if not month or month < 1 or month > 12:
        month = now.month
    if not year or year < 2000 or year > 2100:
        year = now.year

    # location_id читаем и из query, и из form (для POST сохранений)
    location_id = request.values.get("location_id", type=int)

    # Не автоподставляем первую локацию: пусть пользователь явно выбирает
    selected_location_id = str(location_id) if location_id else ""

    month_start_date = datetime(year, month, 1).date()
    month_end_day = monthrange(year, month)[1]
    month_end_date = datetime(year, month, month_end_day).date()

    daily_start_str = request.args.get("daily_start", "")
    daily_end_str = request.args.get("daily_end", "")

    daily_start_date = parse_date_str(daily_start_str) if daily_start_str else month_start_date
    daily_end_date = parse_date_str(daily_end_str) if daily_end_str else month_end_date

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

    # Месячная сводка (внутри может быть подтяжка Vendista)
    finance_summary = None
    if location_id:
        try:
            finance_summary = get_monthly_finance_summary(location_id, year, month)
        except Exception as e:
            error = error or f"Ошибка расчёта финансов: {e}"
            finance_summary = None

    # Daily report: возвращаем всегда (даже нули), чтобы шаблон мог показать блоки
    daily_report = None
    if location_id:
        db = SessionLocal()
        try:
            start_iso = daily_start_date.isoformat()
            end_iso = daily_end_date.isoformat()

            totals = (
                db.query(
                    func.coalesce(func.sum(DailySales.revenue_total), 0).label("total"),
                    func.coalesce(func.sum(DailySales.revenue_cash), 0).label("cash"),
                    func.coalesce(func.sum(DailySales.revenue_card), 0).label("card"),
                    func.coalesce(func.sum(DailySales.checks_count), 0).label("checks"),
                )
                .filter(DailySales.location_id == location_id)
                # func.date(...) работает и если в колонке DATE, и если DATETIME в SQLite
                .filter(func.date(DailySales.date) >= start_iso)
                .filter(func.date(DailySales.date) <= end_iso)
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
        selected_location_id=selected_location_id,  # строка для корректного selected в шаблоне
        year=year,
        month=month,
        finance=finance_summary,
        message=message,
        error=error,
        active_page="finance",
        currentdate=datetime.now().strftime("%d.%m.%Y"),
        daily_start=daily_start_date.strftime("%Y-%m-%d"),
        daily_end=daily_end_date.strftime("%Y-%m-%d"),
        daily_report=daily_report,
    )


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


if __name__ == "__main__":
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("DEBUG", "0") == "1"
    app.run(host=host, port=port, debug=debug)
