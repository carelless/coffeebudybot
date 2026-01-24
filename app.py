from flask import Flask, render_template, jsonify, request, Response
from datetime import datetime, timedelta
from sqlalchemy.orm import joinedload
from sqlalchemy import func
import os
import logging
from models import SessionLocal, CleaningReport, init_db
from database import get_all_locations, get_location_summary, get_monthly_supplies_by_location

# Ищем шаблоны в корне проекта, так как dashboard.html находится в той же папке, что и app.py
app = Flask(__name__, template_folder=".")

# Настройка логирования
logging.basicConfig(level=logging.DEBUG, format='%(asctime)s - %(levelname)s - %(message)s')

# Установка значений переменных окружения или значений по умолчанию
HOST = os.getenv("HOST", "0.0.0.0")  # Если переменная не указана, используем 0.0.0.0 по умолчанию
PORT = int(os.getenv("PORT", 5000))  # Значение по умолчанию 5000
DEBUG = os.getenv("DEBUG", "0").strip().lower() in ("1", "true", "yes")  # Значение по умолчанию False

@app.route('/api/reports')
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
        logging.info(f"Получено {len(reports)} отчетов для API")
        return jsonify(data)
    except Exception as e:
        logging.error(f"Ошибка при получении отчетов для API: {e}")
        return jsonify({"error": "Ошибка при получении данных"}), 500
    finally:
        db.close()

def parse_date_str(s):
    """Ожидаемый формат dd.mm.YYYY. Вернёт datetime.date в формате yyyy-mm-dd."""
    if not s:
        return None
    logging.info(f"Попытка преобразовать строку даты: {s}")
    for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%d/%m/%Y"):  # Добавляем поддержку формата dd.mm.YYYY
        try:
            logging.info(f"Используем формат {fmt} для преобразования даты.")
            return datetime.strptime(s, fmt).date()
        except ValueError:
            logging.error(f"Ошибка при преобразовании даты с форматом {fmt}.")
            continue
    raise ValueError(f"Unknown date format: {s}")


@app.route('/')
def dashboard():
    db = SessionLocal()
    try:
        # Параметры фильтрации из URL
        start_param = request.args.get("start", "")
        end_param = request.args.get("end", "")

        # Логирование параметров
        logging.info(f"Полученные параметры: start={start_param}, end={end_param}")

        # Инициализация переменных для логирования
        start_date = None
        end_date = None
        recentreports = []
        period_totalcost = 0

        try:
            # Проверка и обработка значений параметров
            if start_param:
                logging.info(f"Попытка преобразовать start_param: {start_param}")
                start_date = parse_date_str(start_param)
            else:
                start_date = (datetime.now() - timedelta(days=30)).date()  # По умолчанию последние 30 дней

            if end_param:
                logging.info(f"Попытка преобразовать end_param: {end_param}")
                end_date = parse_date_str(end_param)
            else:
                end_date = datetime.now().date()  # По умолчанию сегодняшняя дата
        except ValueError as e:
            logging.error(f"Ошибка при парсинге дат: {e}")
            return f"Неверный формат даты: {e}", 400

        # Переводим даты в диапазон datetime для фильтрации по created_at
        start_dt = datetime.combine(start_date, datetime.min.time())
        end_dt = datetime.combine(end_date, datetime.max.time())

        # Логирование запроса
        logging.info(f"Фильтрация отчетов за период: {start_dt} - {end_dt}")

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

        # Группировка отчётов по локациям для вкладок
        recentreports_by_location = {}
        for r in recentreports:
            loc_id = r.location.id if r.location else None
            if loc_id is None:
                continue
            recentreports_by_location.setdefault(loc_id, []).append(r)

        # Общие метрики за период
        period_totalcost = db.query(func.coalesce(func.sum(CleaningReport.total_cost), 0)).filter(
            CleaningReport.created_at >= start_dt, CleaningReport.created_at <= end_dt
        ).scalar() or 0

        # Глобальные (all-time) метрики
        all_totalcost = db.query(func.coalesce(func.sum(CleaningReport.total_cost), 0)).scalar() or 0
        all_reportcount = db.query(func.count(CleaningReport.id)).scalar() or 0
        currentyear = datetime.now().year

        # Сводная статистика по каждой локации
        locationstats = []
        for loc in locations:
            try:
                summary = get_location_summary(loc.name)
            except Exception:
                summary = {}
            locationstats.append(summary)

        # Помесячные данные по каждой локации (для графиков)
        monthlybylocation = {}
        for loc in locations:
            try:
                monthlybylocation[loc.name] = get_monthly_supplies_by_location(loc.name)
            except Exception:
                monthlybylocation[loc.name] = {}

        # Логирование
        logging.info(f"Получение отчетов за период: {start_date} - {end_date}")
        logging.info(f"Получено {len(recentreports)} отчетов за период {start_date} - {end_date}")
        logging.info(f"Общий расход за период: {period_totalcost} ₽")
        logging.info(f"Общий расход за всё время: {all_totalcost} ₽, отчётов всего: {all_reportcount}")

        # Передаем данные в шаблон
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


    except Exception as e:
        logging.error(f"Ошибка при получении данных для дашборда: {e}")
        return f"{str(e)}", 500
    finally:
        db.close()

if __name__ == "__main__":
    try:
        print(f"Запуск Flask: host={HOST} port={PORT}")
        app.run(debug=True, host=HOST, port=PORT)
    except Exception as e:
        print(f"Ошибка при запуске приложения: {str(e)}")
