from datetime import datetime
from typing import List, Dict, Optional
from collections import defaultdict
import logging
from sqlalchemy.orm import joinedload

from models import (
    SessionLocal,
    CleaningReport,
    Location,
    InventoryItem,
    LocationStock,
    DailySales,
    MonthlyFixedCosts,
)

logging.basicConfig(level=logging.DEBUG, format="%(asctime)s - %(levelname)s - %(message)s")


# ==================== СТАРЫЕ ФУНКЦИИ (ОТЧЁТЫ / ЛОКАЦИИ) ====================


def save_cleaning_report(data: Dict) -> Optional[int]:
    """Сохранить отчет об уборке в БД и списать расходники со склада"""
    db = SessionLocal()
    try:
        # --- локация ---
        location = db.query(Location).filter(Location.name == data.get("location")).first()
        if not location:
            logging.error(f"Локация '{data.get('location')}' не найдена!")
            return None

        # --- времена ---
        try:
            starttime = datetime.strptime(data["start_time"], "%d.%m.%Y %H:%M:%S")
            endtime = datetime.strptime(data["end_time"], "%d.%m.%Y %H:%M:%S")
        except (ValueError, KeyError) as e:
            logging.error(f"Ошибка парсинга времени: {e}")
            starttime = datetime.now()
            endtime = datetime.now()

        # --- создаём отчёт ---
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
            # новые поля для главного фото отчёта (ПОСЛЕ, общий вид)
            photo_file_id=data.get("photo_file_id"),
            photo_unique_id=data.get("photo_unique_id"),
        )

        db.add(report)
        db.commit()
        db.refresh(report)
        report_id = report.id

        logging.info(f"Отчет #{report_id} сохранен в БД (Локация: {location.name})")

        # --- списание расходников из склада ---
        supplies = data.get("supplies") or []
        if supplies:
            logging.info(f"Списание расходников для отчёта #{report_id}: {len(supplies)} позиций")
            for supply in supplies:
                raw_name = supply.get("item")
                qty = float(supply.get("qty") or 0)
                if not raw_name or qty == 0:
                    continue

                item_name_norm = norm_item(raw_name)
                if not item_name_norm:
                    continue

                # ищем/создаем InventoryItem
                item = (
                    db.query(InventoryItem)
                    .filter(InventoryItem.name == item_name_norm)
                    .first()
                )
                if not item:
                    item = InventoryItem(
                        name=item_name_norm,
                        unit=supply.get("unit") or "",
                        global_stock=0.0,
                        min_global_stock=0.0,
                    )
                    db.add(item)
                    db.flush()  # получаем item.id без отдельного коммита
                    logging.info(f"Создан новый InventoryItem: {item_name_norm} (id={item.id})")

                # списываем со склада по локации: current_stock -= qty
                stock = (
                    db.query(LocationStock)
                    .filter(
                        LocationStock.location_id == location.id,
                        LocationStock.item_id == item.id,
                    )
                    .first()
                )
                if not stock:
                    stock = LocationStock(
                        location_id=location.id,
                        item_id=item.id,
                        current_stock=-qty,
                        min_location_stock=0.0,
                    )
                    db.add(stock)
                else:
                    stock.current_stock = float(stock.current_stock or 0) - qty

                logging.info(
                    f"Списано {qty} единиц '{item_name_norm}' для локации '{location.name}' "
                    f"(item_id={item.id})"
                )

            db.commit()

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
    """
    Нормализует строку: обрезает пробелы, приводит к нижнему регистру и убирает лишние пробелы внутри.
    Используется для унификации ключей расходников.
    """
    return " ".join((s or "").strip().lower().split())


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


# ==================== НОВЫЕ ФУНКЦИИ (ФИНАНСЫ) ====================


def create_or_update_daily_sales(
    location_id: int,
    date: datetime,
    revenue_total: float,
    revenue_cash: float = 0.0,
    revenue_card: float = 0.0,
    checks_count: int = 0,
) -> bool:
    """
    Создать или обновить запись дневной выручки для локации и даты.
    Удобно для ручного ввода из ЛК Vendista.
    """
    db = SessionLocal()
    try:
        # нормализуем дату до начала дня
        day_start = datetime(date.year, date.month, date.day)

        sales = (
            db.query(DailySales)
            .filter(
                DailySales.location_id == location_id,
                DailySales.date == day_start,
            )
            .first()
        )

        if not sales:
            sales = DailySales(
                location_id=location_id,
                date=day_start,
                revenue_total=float(revenue_total),
                revenue_cash=float(revenue_cash),
                revenue_card=float(revenue_card),
                checks_count=int(checks_count),
            )
            db.add(sales)
        else:
            sales.revenue_total = float(revenue_total)
            sales.revenue_cash = float(revenue_cash)
            sales.revenue_card = float(revenue_card)
            sales.checks_count = int(checks_count)

        db.commit()
        return True
    except Exception as e:
        db.rollback()
        print(f"❌ Ошибка create_or_update_daily_sales: {e}")
        return False
    finally:
        db.close()


def get_monthly_revenue(location_id: int, year: int, month: int) -> float:
    """
    Суммарная выручка за месяц по локации.
    """
    db = SessionLocal()
    try:
        month_start = datetime(year, month, 1)
        if month == 12:
            month_end = datetime(year + 1, 1, 1)
        else:
            month_end = datetime(year, month + 1, 1)

        total = (
            db.query(DailySales)
            .filter(
                DailySales.location_id == location_id,
                DailySales.date >= month_start,
                DailySales.date < month_end,
            )
            .with_entities(DailySales.revenue_total)
            .all()
        )

        return float(sum(row[0] or 0 for row in total))
    except Exception as e:
        print(f"❌ Ошибка get_monthly_revenue: {e}")
        return 0.0
    finally:
        db.close()


def create_or_update_monthly_fixed_costs(
    location_id: int,
    year: int,
    month: int,
    rent: float = 0.0,
    payroll: float = 0.0,
    logistics: float = 0.0,
    sbp_commission: float = 0.0,
    terminal_commission: float = 0.0,
    taxes: float = 0.0,
    other: float = 0.0,
) -> bool:
    """
    Создать или обновить постоянные расходы за месяц по локации.
    """
    db = SessionLocal()
    try:
        costs = (
            db.query(MonthlyFixedCosts)
            .filter(
                MonthlyFixedCosts.location_id == location_id,
                MonthlyFixedCosts.year == year,
                MonthlyFixedCosts.month == month,
            )
            .first()
        )

        if not costs:
            costs = MonthlyFixedCosts(
                location_id=location_id,
                year=year,
                month=month,
            )
            db.add(costs)

        costs.rent = float(rent)
        costs.payroll = float(payroll)
        costs.logistics = float(logistics)
        costs.sbp_commission = float(sbp_commission)
        costs.terminal_commission = float(terminal_commission)
        costs.taxes = float(taxes)
        costs.other = float(other)

        db.commit()
        return True
    except Exception as e:
        db.rollback()
        print(f"❌ Ошибка create_or_update_monthly_fixed_costs: {e}")
        return False
    finally:
        db.close()


def get_monthly_fixed_costs(location_id: int, year: int, month: int) -> Dict[str, float]:
    """
    Получить словарь с постоянными расходами за месяц по локации.
    """
    db = SessionLocal()
    try:
        costs = (
            db.query(MonthlyFixedCosts)
            .filter(
                MonthlyFixedCosts.location_id == location_id,
                MonthlyFixedCosts.year == year,
                MonthlyFixedCosts.month == month,
            )
            .first()
        )
        if not costs:
            return {
                "rent": 0.0,
                "payroll": 0.0,
                "logistics": 0.0,
                "sbp_commission": 0.0,
                "terminal_commission": 0.0,
                "taxes": 0.0,
                "other": 0.0,
            }

        return {
            "rent": float(costs.rent or 0.0),
            "payroll": float(costs.payroll or 0.0),
            "logistics": float(costs.logistics or 0.0),
            "sbp_commission": float(costs.sbp_commission or 0.0),
            "terminal_commission": float(costs.terminal_commission or 0.0),
            "taxes": float(costs.taxes or 0.0),
            "other": float(costs.other or 0.0),
        }
    except Exception as e:
        print(f"❌ Ошибка get_monthly_fixed_costs: {e}")
        return {
            "rent": 0.0,
            "payroll": 0.0,
            "logistics": 0.0,
            "sbp_commission": 0.0,
            "terminal_commission": 0.0,
            "taxes": 0.0,
            "other": 0.0,
        }
    finally:
        db.close()


def get_monthly_cogs(location_id: int, year: int, month: int) -> float:
    """
    Посчитать суммарную себестоимость (COGS) по отчетам CleaningReport за месяц по локации.
    Использует поле total_cost.
    """
    db = SessionLocal()
    try:
        month_start = datetime(year, month, 1)
        if month == 12:
            month_end = datetime(year + 1, 1, 1)
        else:
            month_end = datetime(year, month + 1, 1)

        reports = (
            db.query(CleaningReport)
            .filter(
                CleaningReport.location_id == location_id,
                CleaningReport.created_at >= month_start,
                CleaningReport.created_at < month_end,
            )
            .with_entities(CleaningReport.total_cost)
            .all()
        )

        return float(sum(r[0] or 0.0 for r in reports))
    except Exception as e:
        print(f"❌ Ошибка get_monthly_cogs: {e}")
        return 0.0
    finally:
        db.close()


def get_monthly_finance_summary(location_id: int, year: int, month: int) -> Dict:
    """
    Комплексная сводка по локации за месяц:
    - выручка
    - себестоимость (COGS)
    - валовая прибыль
    - постоянные расходы (по категориям и суммарно)
    - чистая прибыль
    """
    revenue = get_monthly_revenue(location_id, year, month)
    cogs = get_monthly_cogs(location_id, year, month)
    gross_profit = revenue - cogs

    fixed = get_monthly_fixed_costs(location_id, year, month)
    fixed_total = sum(fixed.values())

    net_profit = gross_profit - fixed_total

    return {
        "location_id": location_id,
        "year": year,
        "month": month,
        "revenue": round(revenue, 2),
        "cogs": round(cogs, 2),
        "gross_profit": round(gross_profit, 2),
        "fixed_costs": {k: round(v, 2) for k, v in fixed.items()},
        "fixed_total": round(fixed_total, 2),
        "net_profit": round(net_profit, 2),
    }


# ==================== НОВЫЕ ФУНКЦИИ (СКЛАД) ====================


# ---- InventoryItem (общий склад) ----


def get_inventory_item_by_id(item_id: int) -> Optional[InventoryItem]:
    db = SessionLocal()
    try:
        return db.query(InventoryItem).filter(InventoryItem.id == item_id).first()
    except Exception as e:
        print(f"❌ Ошибка получения InventoryItem по id: {e}")
        return None
    finally:
        db.close()


def get_inventory_item_by_name(name: str) -> Optional[InventoryItem]:
    """Поиск номенклатуры по имени (без нормализации, т.к. в БД хранится уже нормализованное имя/чистое имя)"""
    db = SessionLocal()
    try:
        return db.query(InventoryItem).filter(InventoryItem.name == name).first()
    except Exception as e:
        print(f"❌ Ошибка получения InventoryItem по имени: {e}")
        return None
    finally:
        db.close()


def list_inventory_items() -> List[InventoryItem]:
    """Все позиции склада (для страницы /inventory)"""
    db = SessionLocal()
    try:
        return db.query(InventoryItem).order_by(InventoryItem.name).all()
    except Exception as e:
        print(f"❌ Ошибка получения списка InventoryItem: {e}")
        return []
    finally:
        db.close()


def create_inventory_item(
    name: str,
    unit: str,
    global_stock: float = 0.0,
    min_global_stock: float = 0.0,
) -> Optional[InventoryItem]:
    """Создать новую номенклатуру на складе"""
    db = SessionLocal()
    try:
        item = InventoryItem(
            name=name,
            unit=unit,
            global_stock=global_stock,
            min_global_stock=min_global_stock,
        )
        db.add(item)
        db.commit()
        db.refresh(item)
        return item
    except Exception as e:
        db.rollback()
        print(f"❌ Ошибка создания InventoryItem: {e}")
        return None
    finally:
        db.close()


def update_inventory_item(
    item_id: int,
    name: Optional[str] = None,
    unit: Optional[str] = None,
    global_stock: Optional[float] = None,
    min_global_stock: Optional[float] = None,
) -> bool:
    """Обновить поля номенклатуры (для редактирования из дашборда)"""
    db = SessionLocal()
    try:
        item = db.query(InventoryItem).filter(InventoryItem.id == item_id).first()
        if not item:
            return False

        if name is not None:
            item.name = name
        if unit is not None:
            item.unit = unit
        if global_stock is not None:
            item.global_stock = float(global_stock)
        if min_global_stock is not None:
            item.min_global_stock = float(min_global_stock)

        db.commit()
        return True
    except Exception as e:
        db.rollback()
        print(f"❌ Ошибка обновления InventoryItem: {e}")
        return False
    finally:
        db.close()


def delete_inventory_item(item_id: int) -> bool:
    """Удалить номенклатуру (осторожно: может быть связана с LocationStock)"""
    db = SessionLocal()
    try:
        item = db.query(InventoryItem).filter(InventoryItem.id == item_id).first()
        if not item:
            return False
        db.delete(item)
        db.commit()
        return True
    except Exception as e:
        db.rollback()
        print(f"❌ Ошибка удаления InventoryItem: {e}")
        return False
    finally:
        db.close()


# ---- LocationStock (остатки по точкам) ----


def get_location_stock(location_id: int, item_id: int) -> Optional[LocationStock]:
    """Получить остаток конкретного товара на конкретной локации"""
    db = SessionLocal()
    try:
        return (
            db.query(LocationStock)
            .filter(
                LocationStock.location_id == location_id,
                LocationStock.item_id == item_id,
            )
            .first()
        )
    except Exception as e:
        print(f"❌ Ошибка получения LocationStock: {e}")
        return None
    finally:
        db.close()


def list_location_stocks_by_location(location_id: int) -> List[LocationStock]:
    """Все остатки по конкретной локации (для карточки точки)"""
    db = SessionLocal()
    try:
        return (
            db.query(LocationStock)
            .options(joinedload(LocationStock.item))  # чтобы в шаблоне сразу был item.name
            .filter(LocationStock.location_id == location_id)
            .order_by(LocationStock.item_id)
            .all()
        )
    except Exception as e:
        print(f"❌ Ошибка получения остатков по локации: {e}")
        return []
    finally:
        db.close()


def list_location_stocks_by_item(item_id: int) -> List[LocationStock]:
    """Остатки конкретного товара по всем локациям"""
    db = SessionLocal()
    try:
        return (
            db.query(LocationStock)
            .options(joinedload(LocationStock.location))
            .filter(LocationStock.item_id == item_id)
            .order_by(LocationStock.location_id)
            .all()
        )
    except Exception as e:
        print(f"❌ Ошибка получения остатков по товару: {e}")
        return []
    finally:
        db.close()


def set_location_stock(
    location_id: int,
    item_id: int,
    current_stock: float,
    min_location_stock: Optional[float] = None,
) -> bool:
    """
    Установить или обновить остаток на локации.
    Используется для ручного ввода/правки остатков на странице /inventory.
    """
    db = SessionLocal()
    try:
        stock = (
            db.query(LocationStock)
            .filter(
                LocationStock.location_id == location_id,
                LocationStock.item_id == item_id,
            )
            .first()
        )

        if not stock:
            stock = LocationStock(
                location_id=location_id,
                item_id=item_id,
                current_stock=float(current_stock),
                min_location_stock=float(min_location_stock) if min_location_stock is not None else 0.0,
            )
            db.add(stock)
        else:
            stock.current_stock = float(current_stock)
            if min_location_stock is not None:
                stock.min_location_stock = float(min_location_stock)

        db.commit()
        return True
    except Exception as e:
        db.rollback()
        print(f"❌ Ошибка установки LocationStock: {e}")
        return False
    finally:
        db.close()


def adjust_location_stock(
    location_id: int,
    item_id: int,
    delta: float,
) -> bool:
    """
    Изменить остаток на локации на delta (может быть отрицательной).
    Этим потом удобно будет списывать расходники из отчётов бота.
    """
    db = SessionLocal()
    try:
        stock = (
            db.query(LocationStock)
            .filter(
                LocationStock.location_id == location_id,
                LocationStock.item_id == item_id,
            )
            .first()
        )

        if not stock:
            # если записи нет — создаём с текущим остатком = delta
            stock = LocationStock(
                location_id=location_id,
                item_id=item_id,
                current_stock=float(delta),
            )
            db.add(stock)
        else:
            stock.current_stock = float(stock.current_stock or 0) + float(delta)

        db.commit()
        return True
    except Exception as e:
        db.rollback()
        print(f"❌ Ошибка изменения LocationStock (delta): {e}")
        return False
    finally:
        db.close()


# ---- Агрегированные выборки для дашборда / алертов ----


def get_inventory_dashboard_data() -> Dict[str, Dict]:
    """
    Агрегированные данные для страницы /inventory:
    - список всех items с общим остатком и флагом, что ниже глобального минимума;
    - по каждому item — остатки по локациям и флаги ниже локальных минимумов.
    """
    db = SessionLocal()
    try:
        items = db.query(InventoryItem).order_by(InventoryItem.name).all()
        stocks = (
            db.query(LocationStock)
            .options(
                joinedload(LocationStock.location),
                joinedload(LocationStock.item),
            )
            .all()
        )

        # индексируем остатки по item_id
        stocks_by_item: Dict[int, List[LocationStock]] = defaultdict(list)
        for s in stocks:
            stocks_by_item[s.item_id].append(s)

        result: Dict[str, Dict] = {}

        for item in items:
            item_stocks = stocks_by_item.get(item.id, [])
            total_by_locations = sum(float(s.current_stock or 0) for s in item_stocks)

            # total_global трактуем как "центральный склад"
            total_global = float(item.global_stock or 0)

            locations_data = []
            for s in item_stocks:
                current = float(s.current_stock or 0)
                min_loc = float(s.min_location_stock or 0)
                below_min = min_loc > 0 and current <= min_loc
                locations_data.append(
                    {
                        "location_id": s.location_id,
                        "location_name": s.location.name if s.location else None,
                        "current_stock": current,
                        "min_location_stock": min_loc,
                        "below_min": below_min,
                    }
                )

            below_global_min = float(item.min_global_stock or 0) > 0 and total_global <= float(
                item.min_global_stock or 0
            )

            result[item.id] = {
                "item_id": item.id,
                "name": item.name,
                "unit": item.unit,
                "global_stock": total_global,
                "min_global_stock": float(item.min_global_stock or 0),
                "below_global_min": below_global_min,
                "locations": locations_data,
                "total_on_locations": total_by_locations,
            }

        return result

    except Exception as e:
        print(f"❌ Ошибка получения данных для inventory dashboard: {e}")
        return {}
    finally:
        db.close()


def get_low_stock_alerts() -> List[Dict]:
    """
    Вернуть список алертов по складу для API/бота.
    Каждый элемент:
    {
      "item_name": ...,
      "unit": ...,
      "global_stock": ...,
      "min_global_stock": ...,
      "below_global": True/False,
      "locations": [ {location_name, current_stock, min_location_stock}, ... ]
    }
    """
    data = get_inventory_dashboard_data()
    alerts: List[Dict] = []
    for _id, item in data.items():
        below_global = item["below_global_min"]
        bad_locations = [s for s in item["locations"] if s["below_min"]]
        if not below_global and not bad_locations:
            continue

        alerts.append(
            {
                "item_name": item["name"],
                "unit": item["unit"],
                "global_stock": item["global_stock"],
                "min_global_stock": item["min_global_stock"],
                "below_global": below_global,
                "locations": bad_locations,
            }
        )
    return alerts


# ---- Пресеты категорий и позиций для склада ----


PRESET_CATEGORIES: List[Dict] = [
    {
        "code": "ingredients",
        "name": "Ингредиенты",
        "items": [
            {"name": "Кофе", "unit": "г"},
            {"name": "Сухое молоко", "unit": "г"},
            {"name": "Шоколад", "unit": "г"},
            {"name": "Раф смесь", "unit": "г"},
            {"name": "Сахар", "unit": "г"},
            {"name": "Сиропы", "unit": "уп"},
        ],
    },
    {
        "code": "equipment",
        "name": "Оборудование и упаковки",
        "items": [
            {"name": "Крышки", "unit": "уп"},
            {"name": "Стаканы", "unit": "уп"},
            {"name": "Размешиватели", "unit": "уп"},
            {"name": "Держатели двойные", "unit": "шт"},
            {"name": "Салфетки сухие", "unit": "уп"},
            {"name": "Влажные салфетки", "unit": "уп"},
        ],
    },
    {
        "code": "other",
        "name": "Прочие расходники",
        "items": [
            {"name": "Вода", "unit": "балл."},
        ],
    },
]


def get_preset_categories() -> List[Dict]:
    """
    Вернуть список категорий и позиций для выпадающих списков на складе.
    Структура PRESET_CATEGORIES.
    """
    return PRESET_CATEGORIES
