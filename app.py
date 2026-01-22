from flask import Flask, render_template, jsonify, request, Response
from datetime import datetime, timedelta
from sqlalchemy.orm import joinedload
from sqlalchemy import func
import os
import csv
import io
import logging
from models import SessionLocal, CleaningReport, init_db
from database import (
    get_all_locations,
    get_monthly_supplies_by_location,
    get_location_summary,
)

app = Flask(__name__)

# Инициализация логирования
logging.basicConfig(level=logging.DEBUG, format='%(asctime)s - %(levelname)s - %(message)s')

# Установка значений переменных окружения или значений по умолчанию
HOST = os.getenv("HOST", "0.0.0.0")  # Значение по умолчанию "0.0.0.0"
PORT = int(os.getenv("PORT", 80))  # Значение по умолчанию 80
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

        # Логирование
        logging.info(f"Получение отчетов за период: {start_date} - {end_date}")
        logging.info(f"Получено {len(recentreports)} отчетов за период {start_date} - {end_date}")
        logging.info(f"Общий расход за период: {period_totalcost} ₽")

        # Передаем данные в шаблон
        return render_template(
            "dashboard.html",
            locations=locations,
            recentreports=recentreports,
            totalcost=round(period_totalcost, 2),
            reportcount=len(recentreports),
            currentdate=datetime.now().strftime("%d.%m.%Y"),
            start_date=start_date.strftime("%d.%m.%Y"),
            end_date=end_date.strftime("%d.%m.%Y"),
        )

    except Exception as e:
        logging.error(f"Ошибка при получении данных для дашборда: {e}")
        return f"{str(e)}", 500
    finally:
        db.close()





if __name__ == "__main__":
    # Инициализация базы данных
    init_db()  # Создает таблицы и добавляет локации при необходимости

    try:
        # Печатаем сообщение о запуске сервера
        print(f"Запуск Flask: host={HOST} port={PORT} debug={DEBUG}")
        
        # Запуск Flask приложения
        app.run(debug=DEBUG, host=HOST, port=PORT)  # Убедитесь, что сервер запущен

    except Exception as e:
        print(f"Ошибка при запуске приложения: {str(e)}")
