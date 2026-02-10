import os
import json
import logging
import socket
from datetime import datetime
from typing import List, Dict, Optional, Tuple
from collections import defaultdict
from urllib.parse import urlencode
from urllib.request import urlopen, Request
from urllib.error import HTTPError, URLError

from sqlalchemy.orm import joinedload
from sqlalchemy import func

from models import (
    SessionLocal,
    CleaningReport,
    Location,
    InventoryItem,
    LocationStock,
    DailySales,
    MonthlyFixedCosts,
    InventoryPurchase,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None:
        return float(default)
    raw = raw.strip().replace(",", ".")
    try:
        return float(raw)
    except ValueError:
        return float(default)


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return int(default)
    raw = raw.strip()
    try:
        return int(raw)
    except ValueError:
        return int(default)


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return bool(default)
    raw = raw.strip().lower()
    return raw in ("1", "true", "yes", "y", "on")


# ==================== VENDISTA (SYNC -> DailySales) ====================

VENDISTA_TERMINALS_BY_LOCATION_ID: Dict[int, List[int]] = {
    1: [174292],
    2: [178429],
    3: [219210],
    4: [157591],
    5: [147451],
    6: [147456],
}

_LAST_VENDISTA_SYNC: Dict[Tuple[int, int, int], datetime] = {}


def _vendista_base_url() -> str:
    return (os.getenv("VENDISTA_BASE_URL") or "https://api.vendista.ru:99").rstrip("/")


def _vendista_token() -> str:
    token = (os.getenv("VENDISTA_TOKEN") or "").strip()
    if not token:
        raise RuntimeError("VENDISTA_TOKEN is not set in environment")
    return token


def _vendista_parse_time(time_str: str) -> Optional[datetime]:
    if not time_str:
        return None
    s = str(time_str).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _http_get_json(url: str, timeout: int = 50) -> Dict:
    req = Request(url, headers={"User-Agent": "coffee-bot/1.0"})
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return json.loads(raw.decode("utf-8"))
    except HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")
        except Exception:
            body = ""
        logging.error("Vendista HTTPError %s url=%s body=%s", e.code, url, body[:800])
        raise
    except URLError as e:
        logging.error("Vendista URLError url=%s err=%s", url, e)
        raise
    except socket.timeout:
        logging.error("Vendista timeout url=%s", url)
        raise


def vendista_fetch_transactions(term_id: int, dt_from: datetime, dt_to: datetime) -> List[Dict]:
    base_url = _vendista_base_url()
    token = _vendista_token()
    requested_per_page = _env_int("VENDISTA_ITEMS_PER_PAGE", 50)
    if requested_per_page < 10:
        requested_per_page = 50
    max_pages = _env_int("VENDISTA_MAX_PAGES", 500)
    timeout = _env_int("VENDISTA_TIMEOUT_SEC", 50)

    all_items: List[Dict] = []
    seen_ids = set()
    page = 1
    total_expected: Optional[int] = None

    while True:
        params = {
            "token": token,
            "TermId": int(term_id),
            "OrderDesc": "true",
            "DateFrom": dt_from.strftime("%Y-%m-%d %H:%M:%S"),
            "DateTo": dt_to.strftime("%Y-%m-%d %H:%M:%S"),
            "ItemsPerPage": int(requested_per_page),
            "PageNumber": int(page),
        }
        url = f"{base_url}/transactions?{urlencode(params)}"
        data = _http_get_json(url, timeout=timeout)
        if not isinstance(data, dict):
            break

        if total_expected is None:
            try:
                total_expected = int(data.get("items_count") or 0)
            except (TypeError, ValueError):
                total_expected = 0

        items = data.get("items") or []
        if not items:
            break

        for it in items:
            tx_id = it.get("id")
            if tx_id is None:
                all_items.append(it)
                continue
            if tx_id in seen_ids:
                continue
            seen_ids.add(tx_id)
            all_items.append(it)

        if total_expected and len(all_items) >= total_expected:
            break

        page += 1
        if page > max_pages:
            logging.warning("Vendista pagination exceeded max_pages=%s, stop.", max_pages)
            break

    return all_items


def vendista_sync_month_to_dailysales(location_id: int, year: int, month: int, force: bool = False) -> Dict:
    if not _env_bool("VENDISTA_SYNC_ON_READ", True) and not force:
        return {"synced": False, "reason": "VENDISTA_SYNC_ON_READ=0", "updated_days": 0, "tx_total": 0, "tx_used": 0}

    ttl_min = _env_int("VENDISTA_SYNC_TTL_MINUTES", 15)
    if ttl_min < 0:
        ttl_min = 0

    key = (int(location_id), int(year), int(month))
    now = datetime.now()
    last = _LAST_VENDISTA_SYNC.get(key)
    if not force and last and ttl_min > 0:
        if (now - last).total_seconds() < ttl_min * 60:
            return {"synced": False, "reason": "ttl", "updated_days": 0, "tx_total": 0, "tx_used": 0}

    term_ids = VENDISTA_TERMINALS_BY_LOCATION_ID.get(int(location_id), [])
    if not term_ids:
        raise RuntimeError(f"No Vendista term_id mapping for location_id={location_id}")

    month_start = datetime(year, month, 1)
    month_end = datetime(year + 1, 1, 1) if month == 12 else datetime(year, month + 1, 1)

    logging.info("Vendista sync start: loc=%s year=%s month=%s terms=%s", location_id, year, month, term_ids)

    by_day = defaultdict(lambda: {"total": 0.0, "checks": 0})
    tx_total = 0
    tx_used = 0

    for term_id in term_ids:
        items = vendista_fetch_transactions(term_id, month_start, month_end)
        tx_total += len(items)
        logging.info("Vendista term=%s got items=%s", term_id, len(items))

        for it in items:
            try:
                result = int(it.get("result") or 0)
            except (TypeError, ValueError):
                result = 0
            try:
                status = int(it.get("status") or 0)
            except (TypeError, ValueError):
                status = 0
            raw_response_code = it.get("response_code")
            try:
                response_code = int(raw_response_code) if raw_response_code is not None else None
            except (TypeError, ValueError):
                response_code = None

            if result != 1:
                continue
            if status != 1:
                continue
            # Vendista success uses response_code=0 (ISO "00"). If it's present and non-zero, skip it.
            if response_code is not None and response_code != 0:
                continue

            dt = _vendista_parse_time(it.get("time"))
            if not dt:
                continue

            try:
                amount_rub = float(int(it.get("sum") or 0)) / 100.0
            except (TypeError, ValueError):
                amount_rub = 0.0
            if amount_rub <= 0:
                continue

            d = dt.date()
            by_day[d]["total"] += amount_rub
            by_day[d]["checks"] += 1
            tx_used += 1

    updated_days = 0
    for d, agg in by_day.items():
        ok = create_or_update_daily_sales(
            location_id=location_id,
            date=datetime(d.year, d.month, d.day),
            revenue_total=agg["total"],
            revenue_cash=0.0,
            revenue_card=agg["total"],
            checks_count=agg["checks"],
        )
        if ok:
            updated_days += 1

    _LAST_VENDISTA_SYNC[key] = now
    logging.info(
        "Vendista sync done: loc=%s year=%s month=%s tx_total=%s tx_used=%s updated_days=%s",
        location_id, year, month, tx_total, tx_used, updated_days
    )

    return {"synced": True, "reason": "ok", "updated_days": updated_days, "tx_total": tx_total, "tx_used": tx_used}


# ==================== CLEANING REPORTS / LOCATIONS ====================

def save_cleaning_report(data: Dict) -> Optional[int]:
    db = SessionLocal()
    try:
        location = db.query(Location).filter(Location.name == data.get("location")).first()
        if not location:
            logging.error("Локация '%s' не найдена!", data.get("location"))
            return None

        try:
            starttime = datetime.strptime(data["start_time"], "%d.%m.%Y %H:%M:%S")
            endtime = datetime.strptime(data["end_time"], "%d.%m.%Y %H:%M:%S")
        except (ValueError, KeyError) as e:
            logging.error("Ошибка парсинга времени: %s", e)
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
            photo_file_id=data.get("photo_file_id"),
            photo_unique_id=data.get("photo_unique_id"),
        )

        db.add(report)
        db.commit()
        db.refresh(report)
        report_id = report.id

        supplies = data.get("supplies") or []
        if supplies:
            for supply in supplies:
                raw_name = supply.get("item")
                qty = float(supply.get("qty") or 0)
                if not raw_name or qty == 0:
                    continue

                item_name_norm = norm_item(raw_name)
                if not item_name_norm:
                    continue

                item = db.query(InventoryItem).filter(InventoryItem.name == item_name_norm).first()
                if not item:
                    item = InventoryItem(
                        name=item_name_norm,
                        unit=supply.get("unit") or "",
                        global_stock=0.0,
                        min_global_stock=0.0,
                    )
                    db.add(item)
                    db.flush()

                stock = (
                    db.query(LocationStock)
                    .filter(LocationStock.location_id == location.id, LocationStock.item_id == item.id)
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

        db.commit()
        return report_id
    except Exception as e:
        db.rollback()
        logging.error("Ошибка при сохранении отчета: %s", e)
        return None
    finally:
        db.close()


def norm_item(s: Optional[str]) -> str:
    return " ".join((s or "").strip().lower().split())


def get_reports_by_location(location_name: Optional[str] = None, limit: int = 100) -> List[CleaningReport]:
    db = SessionLocal()
    try:
        query = db.query(CleaningReport).options(joinedload(CleaningReport.location))
        if location_name:
            query = query.join(Location).filter(Location.name == location_name)
        return query.order_by(CleaningReport.created_at.desc()).limit(limit).all()
    except Exception as e:
        print(f"❌ Ошибка получения отчетов: {e}")
        return []
    finally:
        db.close()


def get_location_summary(location_name: str) -> Dict:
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
        print(f"❌ Ошибка получения статистики: {e}")
        return {}


def get_all_locations() -> List[Location]:
    db = SessionLocal()
    try:
        return db.query(Location).order_by(Location.name).all()
    except Exception as e:
        print(f"❌ Ошибка получения локаций: {e}")
        return []
    finally:
        db.close()


def set_cleanliness_rating(report_id: int, rating: str) -> bool:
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
    db = SessionLocal()
    try:
        if year is None:
            year = datetime.now().year

        location = db.query(Location).filter(Location.name == location_name).first()
        if not location:
            return {}

        reports = (
            db.query(CleaningReport)
            .filter(CleaningReport.location_id == location.id)
            .filter(CleaningReport.created_at >= datetime(year, 1, 1))
            .filter(CleaningReport.created_at < datetime(year + 1, 1, 1))
            .all()
        )

        monthly_quantities = defaultdict(lambda: defaultdict(float))
        monthly_costs = defaultdict(lambda: defaultdict(float))

        for report in reports:
            if not report.supplies:
                continue
            m = report.created_at.month if report.created_at else None
            if not m:
                continue

            for supply in report.supplies:
                item_name = norm_item(supply.get("item"))
                if not item_name:
                    continue
                qty = float(supply.get("qty") or 0)
                monthly_quantities[m][item_name] += qty

            if report.supply_costs:
                for item_name_raw, cost in report.supply_costs.items():
                    item_name = norm_item(item_name_raw)
                    if not item_name:
                        continue
                    if item_name in ("всего", "итого", "total", "total_cost"):
                        continue
                    monthly_costs[m][item_name] += float(cost or 0)

        return {
            "location": location_name,
            "year": year,
            "monthly_quantities": {m: dict(items) for m, items in monthly_quantities.items()},
            "monthly_costs": {m: dict(items) for m, items in monthly_costs.items()},
        }
    except Exception as e:
        print(f"❌ Ошибка получения месячных данных: {e}")
        return {}
    finally:
        db.close()


# ==================== ФИНАНСЫ ====================

def create_or_update_daily_sales(
    location_id: int,
    date: datetime,
    revenue_total: float,
    revenue_cash: float = 0.0,
    revenue_card: float = 0.0,
    checks_count: int = 0,
) -> bool:
    db = SessionLocal()
    try:
        day_start = datetime(date.year, date.month, date.day)
        sales = (
            db.query(DailySales)
            .filter(DailySales.location_id == location_id, DailySales.date == day_start)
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


def create_or_update_monthly_fixed_costs(
    location_id: int,
    year: int,
    month: int,
    rent: Optional[float] = None,
    payroll: Optional[float] = None,
    logistics: Optional[float] = None,
    sbp_commission_manual: Optional[float] = None,
    terminal_commission_manual: Optional[float] = None,
    vendista_service_manual: Optional[float] = None,
    taxes: Optional[float] = None,
    other: Optional[float] = None,
) -> bool:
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
            costs = MonthlyFixedCosts(location_id=location_id, year=year, month=month)
            db.add(costs)

        if rent is not None:
            costs.rent_manual = float(rent)
        if payroll is not None:
            costs.payroll_manual = float(payroll)
        if logistics is not None:
            costs.logistics_manual = float(logistics)
        if taxes is not None:
            costs.taxes_manual = float(taxes)
        if other is not None:
            costs.other_manual = float(other)
        if sbp_commission_manual is not None:
            costs.sbp_commission_manual = float(sbp_commission_manual)
        if terminal_commission_manual is not None:
            costs.terminal_commission_manual = float(terminal_commission_manual)
        if vendista_service_manual is not None:
            costs.vendista_service_manual = float(vendista_service_manual)

        db.commit()
        return True
    except Exception as e:
        db.rollback()
        print(f"❌ Ошибка create_or_update_monthly_fixed_costs: {e}")
        return False
    finally:
        db.close()


def _get_fixed_value(base: Optional[float], manual: Optional[float]) -> float:
    if manual is not None:
        return float(manual)
    return float(base or 0.0)


def get_monthly_fixed_costs(location_id: int, year: int, month: int) -> Dict[str, float]:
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
                "vendista_service": 0.0,
                "taxes": 0.0,
                "other": 0.0,
            }

        rent_eff = _get_fixed_value(getattr(costs, "rent", 0.0), getattr(costs, "rent_manual", None))
        payroll_eff = _get_fixed_value(getattr(costs, "payroll", 0.0), getattr(costs, "payroll_manual", None))
        logistics_eff = _get_fixed_value(getattr(costs, "logistics", 0.0), getattr(costs, "logistics_manual", None))
        sbp_eff = _get_fixed_value(getattr(costs, "sbp_commission", 0.0), getattr(costs, "sbp_commission_manual", None))
        terminal_eff = _get_fixed_value(
            getattr(costs, "terminal_commission", 0.0),
            getattr(costs, "terminal_commission_manual", None),
        )
        vendista_service_eff = _get_fixed_value(
            getattr(costs, "vendista_service", 0.0),
            getattr(costs, "vendista_service_manual", None),
        )
        taxes_eff = _get_fixed_value(getattr(costs, "taxes", 0.0), getattr(costs, "taxes_manual", None))
        other_eff = _get_fixed_value(getattr(costs, "other", 0.0), getattr(costs, "other_manual", None))

        return {
            "rent": float(rent_eff),
            "payroll": float(payroll_eff),
            "logistics": float(logistics_eff),
            "sbp_commission": float(sbp_eff),
            "terminal_commission": float(terminal_eff),
            "vendista_service": float(vendista_service_eff),
            "taxes": float(taxes_eff),
            "other": float(other_eff),
        }
    except Exception as e:
        print(f"❌ Ошибка get_monthly_fixed_costs: {e}")
        return {
            "rent": 0.0,
            "payroll": 0.0,
            "logistics": 0.0,
            "sbp_commission": 0.0,
            "terminal_commission": 0.0,
            "vendista_service": 0.0,
            "taxes": 0.0,
            "other": 0.0,
        }
    finally:
        db.close()


def get_monthly_cogs(location_id: int, year: int, month: int) -> float:
    db = SessionLocal()
    try:
        month_start = datetime(year, month, 1)
        month_end = datetime(year + 1, 1, 1) if month == 12 else datetime(year, month + 1, 1)
        rows = (
            db.query(CleaningReport.total_cost)
            .filter(CleaningReport.location_id == location_id)
            .filter(CleaningReport.created_at >= month_start)
            .filter(CleaningReport.created_at < month_end)
            .all()
        )
        return float(sum(r[0] or 0.0 for r in rows))
    except Exception as e:
        print(f"❌ Ошибка get_monthly_cogs: {e}")
        return 0.0
    finally:
        db.close()


def get_monthly_finance_summary(location_id: int, year: int, month: int) -> Dict:
    try:
        vendista_sync_month_to_dailysales(location_id, year, month, force=False)
    except Exception as e:
        logging.error("Vendista sync failed: %s", e)

    month_start = datetime(year, month, 1)
    month_end = datetime(year + 1, 1, 1) if month == 12 else datetime(year, month + 1, 1)

    db = SessionLocal()
    try:
        totals = (
            db.query(
                func.coalesce(func.sum(DailySales.revenue_total), 0).label("total"),
                func.coalesce(func.sum(DailySales.revenue_card), 0).label("card"),
                func.coalesce(func.sum(DailySales.revenue_cash), 0).label("cash"),
                func.coalesce(func.sum(DailySales.checks_count), 0).label("checks"),
            )
            .filter(DailySales.location_id == location_id)
            .filter(DailySales.date >= month_start)
            .filter(DailySales.date < month_end)
            .one()
        )

        revenue_total = float(totals.total or 0.0)
        revenue_card = float(totals.card or 0.0)
        revenue_cash = float(totals.cash or 0.0)
        checks_count = int(totals.checks or 0)
    finally:
        db.close()

    cogs = float(get_monthly_cogs(location_id, year, month) or 0.0)
    gross_profit = revenue_total - cogs

    fixed = get_monthly_fixed_costs(location_id, year, month)

    vendista_service_eff = float(fixed.get("vendista_service", 0.0) or 0.0)
    if vendista_service_eff <= 0:
        per_terminal = _env_float("VENDISTA_SERVICE_PER_TERMINAL_RUB", 70.0)
        terminals_count = _env_int("VENDISTA_TERMINALS_COUNT", 1)
        if terminals_count < 1:
            terminals_count = 1
        vendista_service_eff = per_terminal * terminals_count

    fixed_total = (
        float(fixed.get("rent", 0.0) or 0.0)
        + float(fixed.get("payroll", 0.0) or 0.0)
        + float(fixed.get("logistics", 0.0) or 0.0)
        + float(fixed.get("other", 0.0) or 0.0)
        + float(vendista_service_eff or 0.0)
    )

    sbp_override = float(fixed.get("sbp_commission", 0.0) or 0.0)
    terminal_override = float(fixed.get("terminal_commission", 0.0) or 0.0)
    taxes_override = float(fixed.get("taxes", 0.0) or 0.0)

    sbp_commission = sbp_override if sbp_override > 0 else (0.024 * revenue_card)
    terminal_commission = terminal_override if terminal_override > 0 else (0.001 * revenue_card)
    taxes = taxes_override if taxes_override > 0 else (0.10 * revenue_total)

    net_profit = gross_profit - fixed_total
    net_profit_full = revenue_total - (cogs + fixed_total + sbp_commission + terminal_commission + taxes)

    return {
        "location_id": location_id,
        "year": year,
        "month": month,
        "revenue_total": round(revenue_total, 2),
        "revenue_cash": round(revenue_cash, 2),
        "revenue_card": round(revenue_card, 2),
        "checks_count": checks_count,
        "cogs": round(cogs, 2),
        "gross_profit": round(gross_profit, 2),
        "fixed_total": round(fixed_total, 2),
        "sbp_commission": round(sbp_commission, 2),
        "terminal_commission": round(terminal_commission, 2),
        "vendista_service": round(float(vendista_service_eff or 0.0), 2),
        "taxes": round(taxes, 2),
        "net_profit": round(net_profit, 2),
        "net_profit_full": round(net_profit_full, 2),
    }


# ==================== INVENTORY / STOCK ====================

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
    db = SessionLocal()
    try:
        return db.query(InventoryItem).filter(InventoryItem.name == name).first()
    except Exception as e:
        print(f"❌ Ошибка получения InventoryItem по имени: {e}")
        return None
    finally:
        db.close()


def list_inventory_items() -> List[InventoryItem]:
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


def get_location_stock(location_id: int, item_id: int) -> Optional[LocationStock]:
    db = SessionLocal()
    try:
        return (
            db.query(LocationStock)
            .filter(LocationStock.location_id == location_id, LocationStock.item_id == item_id)
            .first()
        )
    except Exception as e:
        print(f"❌ Ошибка получения LocationStock: {e}")
        return None
    finally:
        db.close()


def list_location_stocks_by_location(location_id: int) -> List[LocationStock]:
    db = SessionLocal()
    try:
        return (
            db.query(LocationStock)
            .options(joinedload(LocationStock.item))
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
    db = SessionLocal()
    try:
        stock = (
            db.query(LocationStock)
            .filter(LocationStock.location_id == location_id, LocationStock.item_id == item_id)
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


def adjust_location_stock(location_id: int, item_id: int, delta: float) -> bool:
    db = SessionLocal()
    try:
        stock = (
            db.query(LocationStock)
            .filter(LocationStock.location_id == location_id, LocationStock.item_id == item_id)
            .first()
        )
        if not stock:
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


def create_inventory_purchase(item_id: int, quantity: float, unit_cost: float) -> bool:
    db = SessionLocal()
    try:
        print("DEBUG create_inventory_purchase called:", item_id, quantity, unit_cost)
        item = db.query(InventoryItem).filter(InventoryItem.id == item_id).first()
        if not item:
            print("DEBUG create_inventory_purchase: no InventoryItem with id", item_id)
            return False

        quantity = float(quantity)
        unit_cost = float(unit_cost)

        if quantity <= 0 or unit_cost <= 0:
            print("DEBUG create_inventory_purchase: invalid qty/cost", quantity, unit_cost)
            return False

        if (item.unit or "").strip().lower() == "г":
            total_cost = (quantity / 1000.0) * unit_cost
        else:
            total_cost = quantity * unit_cost

        purchase = InventoryPurchase(
            item_id=item_id,
            quantity=quantity,
            unit_cost=unit_cost,
            total_cost=total_cost,
            date=datetime.now(),
        )

        db.add(purchase)

        item.purchase_price = unit_cost
        item.last_purchase_date = purchase.date

        db.commit()
        print("DEBUG create_inventory_purchase committed, id:", purchase.id)
        return True
    except Exception as e:
        db.rollback()
        print(f"❌ Ошибка create_inventory_purchase:", e)
        return False
    finally:
        db.close()


def update_inventory_purchase(purchase_id: int, quantity: float, unit_cost: float) -> bool:
    db = SessionLocal()
    try:
        purchase = db.query(InventoryPurchase).filter(InventoryPurchase.id == purchase_id).first()
        if not purchase:
            print("DEBUG update_inventory_purchase: no purchase", purchase_id)
            return False

        item = db.query(InventoryItem).filter(InventoryItem.id == purchase.item_id).first()
        if not item:
            print("DEBUG update_inventory_purchase: no item for purchase", purchase_id)
            return False

        quantity = float(quantity)
        unit_cost = float(unit_cost)

        if quantity <= 0 or unit_cost <= 0:
            print("DEBUG update_inventory_purchase: bad qty/cost", quantity, unit_cost)
            return False

        purchase.quantity = quantity
        purchase.unit_cost = unit_cost

        if (item.unit or "").strip().lower() == "г":
            purchase.total_cost = (quantity / 1000.0) * unit_cost
        else:
            purchase.total_cost = quantity * unit_cost

        item.purchase_price = unit_cost
        item.last_purchase_date = purchase.date or datetime.now()

        db.commit()
        print("DEBUG update_inventory_purchase OK:", purchase_id, quantity, unit_cost)
        return True
    except Exception as e:
        db.rollback()
        print("❌ Ошибка update_inventory_purchase:", e)
        return False
    finally:
        db.close()


def delete_inventory_purchase(purchase_id: int) -> bool:
    db = SessionLocal()
    try:
        purchase = db.query(InventoryPurchase).filter(InventoryPurchase.id == purchase_id).first()
        if not purchase:
            return False
        db.delete(purchase)
        db.commit()
        return True
    except Exception as e:
        db.rollback()
        print(f"❌ Ошибка delete_inventory_purchase: {e}")
        return False
    finally:
        db.close()


def get_item_purchases(item_id: int, limit: int = 10) -> list:
    db = SessionLocal()
    try:
        q = (
            db.query(InventoryPurchase)
            .filter(InventoryPurchase.item_id == item_id)
            .order_by(InventoryPurchase.date.desc())
            .limit(limit)
        )

        result = []
        for p in q:
            result.append(
                {
                    "date": p.date,
                    "quantity": float(p.quantity or 0),
                    "unit_cost": float(p.unit_cost or 0),
                    "total_cost": float(p.total_cost or 0),
                }
            )

        return result
    except Exception as e:
        print(f"❌ Ошибка get_item_purchases: {e}")
        return []
    finally:
        db.close()


def list_recent_purchases(limit: int = 50) -> List[Dict]:
    db = SessionLocal()
    try:
        q = (
            db.query(InventoryPurchase, InventoryItem)
            .join(InventoryItem, InventoryItem.id == InventoryPurchase.item_id)
            .order_by(InventoryPurchase.date.desc())
            .limit(limit)
        )

        result: List[Dict] = []
        for p, item in q:
            result.append(
                {
                    "id": p.id,
                    "item_id": p.item_id,
                    "item_name": item.name,
                    "quantity": float(p.quantity or 0),
                    "unit_cost": float(p.unit_cost or 0),
                    "total_cost": float(p.total_cost or 0),
                    "created_at": p.date,
                }
            )

        print("DEBUG list_recent_purchases count:", len(result))
        return result
    except Exception as e:
        print(f"❌ Ошибка list_recent_purchases:", e)
        return []
    finally:
        db.close()


def get_inventory_dashboard_data() -> Dict[str, Dict]:
    db = SessionLocal()
    try:
        items = db.query(InventoryItem).order_by(InventoryItem.id).all()
        stocks = (
            db.query(LocationStock)
            .options(
                joinedload(LocationStock.location),
                joinedload(LocationStock.item),
            )
            .all()
        )

        stocks_by_item: Dict[int, List[LocationStock]] = defaultdict(list)
        for s in stocks:
            stocks_by_item[s.item_id].append(s)

        result: Dict[str, Dict] = {}
        for item in items:
            item_stocks = stocks_by_item.get(item.id, [])
            total_by_locations = sum(float(s.current_stock or 0) for s in item_stocks)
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

            below_global_min = float(item.min_global_stock or 0) > 0 and total_global <= float(item.min_global_stock or 0)

            result[item.id] = {
                "item_id": item.id,
                "name": item.name,
                "unit": item.unit,
                "global_stock": total_global,
                "min_global_stock": float(item.min_global_stock or 0),
                "below_global_min": below_global_min,
                "locations": locations_data,
                "total_on_locations": total_by_locations,
                "purchase_price": float(item.purchase_price or 0.0),
                "last_purchase_date": item.last_purchase_date,
            }

        return result
    except Exception as e:
        print(f"❌ Ошибка get_inventory_dashboard_data: {e}")
        return {}
    finally:
        db.close()


def get_low_stock_alerts() -> List[Dict]:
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
    return PRESET_CATEGORIES
