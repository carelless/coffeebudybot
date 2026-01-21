from flask import Flask, render_template, jsonify
from datetime import datetime, timedelta
from sqlalchemy.orm import joinedload

from models import SessionLocal, CleaningReport
from database import get_all_reports, get_location_stats, get_all_locations, get_monthly_supplies_by_location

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

        recentreports_by_location = {}
        for r in recentreports:
            loc_id = r.location_id if hasattr(r, "location_id") else (r.location.id if r.location else None)
            if not loc_id:
                continue
            recentreports_by_location.setdefault(loc_id, []).append(r)

        totalcost = sum((r.total_cost or 0) for r in recentreports)

        locationstats = []
        for loc in locations:
            stats = get_location_stats(loc.name)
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
            recentreports_by_location=recentreports_by_location,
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
    reports = get_all_reports(limit=100)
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


@app.route("/api/monthly/<locationname>")
def api_monthly_data(locationname):
    data = get_monthly_supplies_by_location(locationname, datetime.now().year)
    return jsonify(data)


from models import init_db

if __name__ == "__main__":
    init_db()  # создаст таблицы и добавит локации в /data/coffee_db.sqlite
    app.run(host="0.0.0.0", port=80)

