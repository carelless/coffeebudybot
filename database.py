from datetime import datetime
from typing import List, Dict, Optional
from collections import defaultdict
import logging 
from sqlalchemy.orm import joinedload

from models import SessionLocal, CleaningReport, Location

logging.basicConfig(level=logging.DEBUG, format='%(asctime)s - %(levelname)s - %(message)s')

def save_cleaning_report(data: Dict) -> Optional[int]:
    """Сохранить отчет об уборке в БД"""
    db = SessionLocal()
    try:
        location = db.query(Location).filter(Location.name == data.get("location")).first()
        if not location:
            logging.error(f"Локация '{data.get('location')}' не найдена!")
            return None

        try:
            starttime = datetime.strptime(data["start_time"], "%d.%m.%Y %H:%M:%S")
            endtime = datetime.strptime(data["end_time"], "%d.%m.%Y %H:%M:%S")
        except (ValueError, KeyError) as e:
            logging.error(f"Ошибка парсинга времени: {e}")
            starttime = datetime.now()
            endtime = datetime.now()

        report = CleaningReport(
            user_id=data.get("user_id"),
            location_id=location.id,
            start_time=starttime,
            end_time=endtime,
            point_photo_before=data.get("point_photo_before"),
            point_photo_after=data.get("point_photo_after"),
            machine_inside_before=data.get("machine_inside_before"),
            machine_inside_after=data.get("machine_inside_after"),
            supplies=data.get("supplies"),
            supply_costs=data.get("supply_costs"),
            total_cost=float(data.get("total_cost") or 0.0),
            cleanliness_rating=data.get("cleanliness_rating"),
        )

        db.add(report)
        db.commit()
        report_id = report.id

        logging.info(f"Отчет #{report_id} сохранен в БД (Локация: {location.name})")
        return report_id

    except Exception as e:
        db.rollback()
        logging.error(f"Ошибка при сохранении отчета: {str(e)}")
        import traceback
        traceback.print_exc()
        return None
    finally:
        db.close()

def norm_item(s: Optional[str]) -> str:
    return " ".join((s or "").strip().lower().split())


def save_cleaning_report(data: Dict) -> Optional[int]:
    """Сохранить отчет об уборке в БД"""
    db = SessionLocal()
    try:
        location = db.query(Location).filter(Location.name == data.get("location")).first()
        if not location:
            print(f"❌ Локация '{data.get('location')}' не найдена!")
            return None

        try:
            starttime = datetime.strptime(data["start_time"], "%d.%m.%Y %H:%M:%S")
            endtime = datetime.strptime(data["end_time"], "%d.%m.%Y %H:%M:%S")
        except (ValueError, KeyError) as e:
            print(f"❌ Ошибка парсинга времени: {e}")
            starttime = datetime.now()
            endtime = datetime.now()

        report = CleaningReport(
            user_id=data.get("user_id"),
            location_id=location.id,
            start_time=starttime,
            end_time=endtime,
            point_photo_before=data.get("point_photo_before"),
            point_photo_after=data.get("point_photo_after"),
            machine_inside_before=data.get("machine_inside_before"),
            machine_inside_after=data.get("machine_inside_after"),
            supplies=data.get("supplies"),
            supply_costs=data.get("supply_costs"),
            total_cost=float(data.get("total_cost") or 0.0),
            cleanliness_rating=data.get("cleanliness_rating"),
        )

        db.add(report)
        db.commit()
        report_id = report.id

        print(f"✅ Отчет #{report_id} сохранен в БД (Локация: {location.name})")
        return report_id

    except Exception as e:
        db.rollback()
        print(f"❌ Ошибка при сохранении отчета: {str(e)}")
        import traceback

        traceback.print_exc()
        return None
    finally:
        db.close()


def get_reports_by_location(location_name: Optional[str] = None, limit: int = 100) -> List[CleaningReport]:
    """Получить отчеты с загруженными локациями или статистику по локации"""
    db = SessionLocal()
    try:
        query = db.query(CleaningReport).options(joinedload(CleaningReport.location))

        if location_name:
            query = query.join(Location).filter(Location.name == location_name)

        reports = query.order_by(CleaningReport.created_at.desc()).limit(limit).all()

        return reports
    except Exception as e:
        print(f"❌ Ошибка получения отчетов: {str(e)}")
        return []
    finally:
        db.close()


def get_location_summary(location_name: str) -> Dict:
    """Получить общую статистику по локации (общие отчеты, затраты, среднее и т.д.)"""
    try:
        reports = get_reports_by_location(location_name)

        if not reports:
            return {
                "location": location_name,
                "total_reports": 0,
                "total_cost": 0.0,
                "avg_cost": 0.0,
                "min_cost": 0.0,
                "max_cost": 0.0,
            }

        total_cost = sum((r.total_cost or 0) for r in reports)
        avg_cost = total_cost / len(reports) if len(reports) else 0.0

        return {
            "location": location_name,
            "total_reports": len(reports),
            "total_cost": round(total_cost, 2),
            "avg_cost": round(avg_cost, 2),
            "min_cost": round(min((r.total_cost or 0) for r in reports), 2),
            "max_cost": round(max((r.total_cost or 0) for r in reports), 2),
        }

    except Exception as e:
        print(f"❌ Ошибка получения статистики: {str(e)}")
        return {}


def get_all_locations() -> List[Location]:
    """Получить все локации"""
    db = SessionLocal()
    try:
        return db.query(Location).order_by(Location.name).all()
    except Exception as e:
        print(f"❌ Ошибка получения локаций: {str(e)}")
        return []
    finally:
        db.close()

def set_cleanliness_rating(report_id: int, rating: str) -> bool:
    """Обновить оценку чистоты для отчёта"""
    db = SessionLocal()
    try:
        report = db.query(CleaningReport).filter(CleaningReport.id == report_id).first()
        if not report:
            return False
        report.cleanliness_rating = rating
        db.commit()
        return True
    except Exception as e:
        db.rollback()
        print(f"❌ Ошибка обновления cleanliness_rating: {e}")
        return False
    finally:
        db.close()


def get_monthly_supplies_by_location(location_name: str, year: Optional[int] = None) -> Dict:
    """Получить помесячный учет расходников по локации"""
    db = SessionLocal()
    try:
        if year is None:
            year = datetime.now().year

        location = db.query(Location).filter(Location.name == location_name).first()
        if not location:
            return {}

        reports = (
            db.query(CleaningReport)
            .filter(
                CleaningReport.location_id == location.id,
                CleaningReport.created_at >= datetime(year, 1, 1),
                CleaningReport.created_at < datetime(year + 1, 1, 1),
            )
            .all()
        )

        monthly_quantities = defaultdict(lambda: defaultdict(float))
        monthly_costs = defaultdict(lambda: defaultdict(float))

        for report in reports:
            if not report.supplies:
                continue

            month = report.created_at.month if report.created_at else None
            if not month:
                continue

            # количества
            for supply in report.supplies:
                item_name = norm_item(supply.get("item"))
                if not item_name:
                    continue
                qty = float(supply.get("qty") or 0)
                monthly_quantities[month][item_name] += qty

            # стоимости
            if report.supply_costs:
                for item_name_raw, cost in report.supply_costs.items():
                    item_name = norm_item(item_name_raw)
                    if not item_name:
                        continue
                    if item_name in ("всего", "итого", "total", "total_cost"):
                        continue
                    monthly_costs[month][item_name] += float(cost or 0)

        # конвертируем вложенные defaultdict в обычные dict
        monthly_quantities = {m: dict(items) for m, items in monthly_quantities.items()}
        monthly_costs = {m: dict(items) for m, items in monthly_costs.items()}

        return {
            "location": location_name,
            "year": year,
            "monthly_quantities": monthly_quantities,
            "monthly_costs": monthly_costs,
        }

    except Exception as e:
        print(f"❌ Ошибка получения месячных данных: {e}")
        return {}
    finally:
        db.close()
