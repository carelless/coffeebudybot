from flask import Flask, render_template, jsonify, request, Response
from datetime import datetime, timedelta
from sqlalchemy.orm import joinedload
from sqlalchemy import func
import os
import csv
import io

from models import SessionLocal, CleaningReport, init_db
from database import (
    get_all_locations,
    get_monthly_supplies_by_location,
    get_location_summary,
)

app = Flask(__name__)


def parse_date_str(s):
    """Ожидаемый формат dd.mm.YYYY. Вернёт datetime.date."""
    if not s:
        return None
    for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except Exception:
            continue
    raise ValueError(f"Unknown date format: {s}")


@app.route('/')
def dashboard():
    db = SessionLocal()
    try:
        # Параметры фильтрации из URL
        start_param = request.args.get("start", "")
        end_param = request.args.get("end", "")

        try:
            if start_param:
                start_date = parse_date_str(start_param)
            else:
                start_date = (datetime.now() - timedelta(days=30)).date()
            if end_param:
                end_date = parse_date_str(end_param)
            else:
                end_date = datetime.now().date()
        except ValueError as e:
            return f"Неверный формат даты: {e}", 400

        # Переводим даты в диапазон datetime для фильтрации по created_at
        start_dt = datetime.combine(start_date, datetime.min.time())
        end_dt = datetime.combine(end_date, datetime.max.time())

        locations = get_all_locations()

        # Отчёты за выбранный период
        recentreports = (
            db.query(CleaningReport)
            .options(joinedload(CleaningReport.location))
            .filter(CleaningReport.created_at >= start_dt)
            .filter(CleaningReport.created_at <= end_dt)
            .order_by(CleaningReport.created_at.desc())
            .limit(1000)
            .all()
        )

        # Общие метрики за период
        period_totalcost = db.query(func.coalesce(func.sum(CleaningReport.total_cost), 0)).filter(
            CleaningReport.created_at >= start_dt, CleaningReport.created_at <= end_dt
        ).scalar() or 0
        period_count = db.query(func.count(CleaningReport.id)).filter(
            CleaningReport.created_at >= start_dt, CleaningReport.created_at <= end_dt
        ).scalar() or 0

        # All-time метрики
        all_totalcost = db.query(func.coalesce(func.sum(CleaningReport.total_cost), 0)).scalar() or 0
        all_count = db.query(func.count(CleaningReport.id)).scalar() or 0

        # Статистика по точкам
        locationstats = []
        for loc in locations:
            stats = get_location_summary(loc.name)
            if stats:
                locationstats.append(stats)

        currentyear = datetime.now().year

        # Месячная статистика по точкам
        monthlybylocation = {}
        for loc in locations:
            monthlybylocation[loc.name] = get_monthly_supplies_by_location(loc.name, currentyear)

        # Выводим данные для отладки
        print(f"Locations: {locations}")
        print(f"Recent Reports: {recentreports}")
        print(f"Total Cost: {period_totalcost}")
        print(f"Report Count: {period_count}")
        print(f"All Total Cost: {all_totalcost}")
        print(f"All Report Count: {all_count}")

        # Передаем данные в шаблон
        return render_template(
            "dashboard.html",
            locations=locations,
            recentreports=recentreports,
            totalcost=round(period_totalcost, 2),
            reportcount=int(period_count),
            all_totalcost=round(all_totalcost, 2),
            all_reportcount=int(all_count),
            locationstats=locationstats,
            monthlybylocation=monthlybylocation,
            currentyear=currentyear,
            currentdate=datetime.now().strftime("%d.%m.%Y"),
            start_date=start_date.strftime("%d.%m.%Y"),
            end_date=end_date.strftime("%d.%m.%Y"),
        )

    except Exception as e:
        return f"{str(e)}", 500
    finally:
        db.close()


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


@app.route("/api/monthly/<locationname>")
def api_monthly_data(locationname):
    data = get_monthly_supplies_by_location(locationname, datetime.now().year)
    return jsonify(data)

@app.route("/health")
def health():
    return "ok", 200

@app.route("/export")
def export_csv():
    """
    Экспорт CSV. Параметры:
      start, end в формате dd.mm.YYYY (опционально)
      if absent — экспорт за последние 30 дней
    """
    db = SessionLocal()
    try:
        start_param = request.args.get("start", "")
        end_param = request.args.get("end", "")

        try:
            if start_param:
                start_date = parse_date_str(start_param)
            else:
                start_date = (datetime.now() - timedelta(days=30)).date()
            if end_param:
                end_date = parse_date_str(end_param)
            else:
                end_date = datetime.now().date()
        except ValueError as e:
            return f"Неверный формат даты: {e}", 400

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

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["id", "location", "created_at", "total_cost", "supplies_count", "notes"])
        for r in reports:
            writer.writerow(
                [
                    r.id,
                    r.location.name if r.location else "",
                    r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
                    r.total_cost or 0,
                    len(r.supplies) if r.supplies else 0,
                    getattr(r, "notes", "") or "",
                ]
            )
        csv_data = output.getvalue()
        output.close()

        filename = f"reports_{start_date.strftime('%Y%m%d')}_{end_date.strftime('%Y%m%d')}.csv"
        headers = {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Type": "text/csv; charset=utf-8",
        }
        return Response(csv_data, headers=headers)
    finally:
        db.close()


if __name__ == "__main__":
    init_db()  # создаст таблицы и добавит локации при необходимости

    # Надёжно получить порт из окружения — учёт 'null', '' и некорректных значений
    port_raw = os.getenv("PORT", "")
    try:
        if isinstance(port_raw, str) and port_raw.strip().lower() in ("", "null", "none"):
            PORT = 80
        else:
            PORT = int(port_raw)
    except Exception:
        # Попытка взять альтернативный переменный контейнера, иначе fallback 80
        try:
            PORT = int(os.getenv("CONTAINER_PORT", "80"))
        except Exception:
            PORT = 80

    HOST = os.getenv("HOST", "0.0.0.0")
    DEBUG = os.getenv("DEBUG", "0").strip().lower() in ("1", "true", "yes")

    print(f"Запуск Flask: host={HOST} port={PORT} debug={DEBUG}")
    app.run(debug=DEBUG, host=HOST, port=PORT)


    