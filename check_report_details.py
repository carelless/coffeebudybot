from models import SessionLocal, CleaningReport
from sqlalchemy.orm import joinedload

db = SessionLocal()

# Получить последний отчет
report = db.query(CleaningReport).options(
    joinedload(CleaningReport.location)
).order_by(CleaningReport.id.desc()).first()

if report:
    print(f"📋 ОТЧЕТ #{report.id}")
    print(f"📍 Локация: {report.location.name}")
    print(f"👤 User ID: {report.user_id}")
    print(f"⏰ Начало: {report.start_time}")
    print(f"⏰ Конец: {report.end_time}")
    print(f"\n📦 РАСХОДНИКИ (supplies):")
    print(report.supplies)
    print(f"\n💰 ЗАТРАТЫ ПО КАТЕГОРИЯМ (supply_costs):")
    print(report.supply_costs)
    print(f"\n💰 ОБЩАЯ СЕБЕСТОИМОСТЬ: {report.total_cost} ₽")
    print(f"\n⭐ ОЦЕНКА: {report.cleanliness_rating}")
else:
    print("❌ Отчетов нет в БД")

db.close()
