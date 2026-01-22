from flask import Flask, render_template, jsonify
from datetime import datetime, timedelta
from sqlalchemy.orm import joinedload
import os

from models import SessionLocal, CleaningReport, init_db
from database import (
    get_all_locations,
    get_monthly_supplies_by_location,
    get_location_summary,
)

app = Flask(__name__)


@app.route("/")
def dashboard():
    db = SessionLocal()
    try:
        locations = get_all_locations()

        thirty_days_ago = datetime.now() - timedelta(days=30)
        recentreports = (
            db.query(CleaningReport)
            .options(joinedload(CleaningReport.location))
            .filter(CleaningReport.created_at >= thirty_days_ago)
            .order_by(CleaningReport.created_at.desc())
            .limit(50)
            .all()
        )

        totalcost = sum((r.total_cost or 0) for r in recentreports)

        locationstats = []
        for loc in locations:
            stats = get_location_summary(loc.name)
            if stats:
                locationstats.append(stats)

        currentyear = datetime.now().year
        monthlybylocation = {}
        for loc in locations:
            monthlybylocation[loc.name] = get_monthly_supplies_by_location(loc.name, currentyear)

        return render_template(
            "dashboard.html",
            locations=locations,
            recentreports=recentreports,
            totalcost=round(totalcost, 2),
            reportcount=len(recentreports),
            locationstats=locationstats,
            monthlybylocation=monthlybylocation,
            currentyear=currentyear,
            currentdate=datetime.now().strftime("%d.%m.%Y"),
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


if __name__ == "__main__":
    init_db()  # создаст таблицы и добавит локации при необходимости
    PORT = int(os.getenv("PORT", "5000"))
    HOST = os.getenv("HOST", "0.0.0.0")
    app.run(debug=True, host=HOST, port=PORT)
