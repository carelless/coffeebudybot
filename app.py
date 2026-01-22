from flask import Flask, render_template, jsonify
from datetime import datetime, timedelta
from sqlalchemy.orm import joinedload
<<<<<<< HEAD
from database import SessionLocal  # Импортируем SessionLocal
from models import SessionLocal, CleaningReport
from database import get_all_reports, get_location_stats, get_all_locations, get_monthly_supplies_by_location
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash, check_password_hash

from models import User

thirty_days_ago = datetime.now() - timedelta(days=30)
db = SessionLocal()
app = Flask(__name__)

def register_user(username: str, password: str):
    hashed_password = generate_password_hash(password)  # Хешируем пароль
    new_user = User(username=username, password=hashed_password)  # Сохраняем пользователя
    db.session.add(new_user)
    db.session.commit()

def check_user_password(user: User, password: str) -> bool:
    return check_password_hash(user.password, password)  # Проверяем пароль

def get_reports(page: int = 1, page_size: int = 50):
    offset = (page - 1) * page_size
    return (
        db.query(CleaningReport)
        .options(joinedload(CleaningReport.location))
        .filter(CleaningReport.created_at >= thirty_days_ago)
        .order_by(CleaningReport.created_at.desc())
        .limit(page_size)
        .offset(offset)
        .all()
    )

=======

from models import SessionLocal, CleaningReport
from database import get_all_reports, get_location_stats, get_all_locations, get_monthly_supplies_by_location

app = Flask(__name__)

>>>>>>> aab8b918f0b4cbcaf9ddddcb775281e92faa7ce8

@app.route("/")
def dashboard():
    db = SessionLocal()
    try:
        locations = get_all_locations()

<<<<<<< HEAD
        thirty_days_ago = datetime.now() - timedelta(days=30)

        page_number = 1  # Укажите номер страницы, которую хотите загрузить
        recentreports = get_reports(page=page_number, page_size=50)  # Загружаем только 50 записей за раз

        recentreports_by_location = {}
        for r in recentreports:
            loc_id = r.location_id if hasattr(r, "location_id") else (r.location.id if r.location else None)
            if not loc_id:
                continue
            recentreports_by_location.setdefault(loc_id, []).append(r)

        totalcost = sum((r.total_cost or 0) for r in recentreports)

=======
        thirtydaysago = datetime.now() - timedelta(days=30)
        recentreports = (
            db.query(CleaningReport)
            .options(joinedload(CleaningReport.location))
            .filter(CleaningReport.created_at >= thirtydaysago)
            .order_by(CleaningReport.created_at.desc())
            .limit(50)
            .all()
        )

        totalcost = sum((r.total_cost or 0) for r in recentreports)
>>>>>>> aab8b918f0b4cbcaf9ddddcb775281e92faa7ce8
        locationstats = []
        for loc in locations:
            stats = get_location_stats(loc.name)
            if stats:
                locationstats.append(stats)

<<<<<<< HEAD
        currentyear = datetime.now().year

        monthlybylocation = {}
        for loc in locations:
           monthlybylocation[loc.name] = get_monthly_supplies_by_location(loc.name, currentyear)
=======
        currentyear = 2026
        monthlybylocation = {}
        for loc in locations:
            monthlybylocation[loc.name] = get_monthly_supplies_by_location(loc.name, currentyear)
>>>>>>> aab8b918f0b4cbcaf9ddddcb775281e92faa7ce8

        return render_template(
            "dashboard.html",
            locations=locations,
            recentreports=recentreports,
<<<<<<< HEAD
            recentreports_by_location=recentreports_by_location,
=======
>>>>>>> aab8b918f0b4cbcaf9ddddcb775281e92faa7ce8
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


<<<<<<< HEAD

=======
>>>>>>> aab8b918f0b4cbcaf9ddddcb775281e92faa7ce8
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
<<<<<<< HEAD
    data = get_monthly_supplies_by_location(locationname, datetime.now().year)
    return jsonify(data)


from models import init_db

if __name__ == "__main__":
    init_db()  # создаст таблицы и добавит локации в /data/coffee_db.sqlite
    app.run(host="0.0.0.0", port=80)

=======
    data = get_monthly_supplies_by_location(locationname, 2026)
    return jsonify(data)


if __name__ == "__main__":
    print("🌐 Flask запускается...")
    print("🔗 http://localhost:5000")
    app.run(debug=True, host="0.0.0.0", port=5000)
>>>>>>> aab8b918f0b4cbcaf9ddddcb775281e92faa7ce8
