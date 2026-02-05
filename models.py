from __future__ import annotations

import os
from datetime import datetime

from sqlalchemy import (
    create_engine,
    Column,
    Integer,
    String,
    Float,
    DateTime,
    JSON,
    ForeignKey,
    UniqueConstraint,
)
from sqlalchemy.orm import sessionmaker, relationship, declarative_base


# ============ НАСТРОЙКА БД (SQLite) ============
Base = declarative_base()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

default_sqlite_local = f"sqlite:///{os.path.join(BASE_DIR, 'coffee_db.sqlite')}"
default_sqlite_amvera = "sqlite:////data/coffee_db.sqlite"

DATABASE_URL = os.getenv("DATABASE_URL") or os.getenv("DB_URL") or os.getenv("DB_PATH")
if not DATABASE_URL:
    if os.getenv("AMVERA", "0") == "1":
        DATABASE_URL = default_sqlite_amvera
    else:
        DATABASE_URL = default_sqlite_local

_engine_kwargs = {"echo": False, "future": True}
if DATABASE_URL.startswith("sqlite"):
    _engine_kwargs["connect_args"] = {"check_same_thread": False}

engine = create_engine(DATABASE_URL, **_engine_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


# ============ МОДЕЛИ ============


class User(Base):
    """Пользователь (веб/телеграм)"""
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True)
    password = Column(String)  # хешированный пароль (может быть пустым для Telegram-логина)
    role = Column(String(20), default="worker")  # 'admin' или 'worker'
    telegram_id = Column(String(50), unique=True, nullable=True)  # опционально

    def __repr__(self):
        return f"<User {self.username} ({self.role})>"


class Location(Base):
    """Локация кофейни"""
    __tablename__ = "locations"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, index=True)
    address = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.now)

    reports = relationship(
        "CleaningReport",
        back_populates="location",
        cascade="all, delete-orphan",
    )

    location_stocks = relationship(
        "LocationStock",
        back_populates="location",
        cascade="all, delete-orphan",
    )

    def __repr__(self):
        return f"<Location: {self.name}>"


class DailySales(Base):
    """
    Ежедневная выручка по локации (данные с Vendista, пока ввод вручную).
    """
    __tablename__ = "daily_sales"
    __table_args__ = (
        UniqueConstraint("location_id", "date", name="uq_daily_sales_location_date"),
    )

    id = Column(Integer, primary_key=True, index=True)
    location_id = Column(Integer, ForeignKey("locations.id"), index=True, nullable=False)

    date = Column(DateTime, nullable=False)  # дата смены/дня (храним day-start)

    revenue_total = Column(Float, default=0.0)      # общая выручка
    revenue_cash = Column(Float, default=0.0)       # наличные
    revenue_card = Column(Float, default=0.0)       # безнал/эквайринг
    checks_count = Column(Integer, default=0)       # количество чеков (опционально)

    created_at = Column(DateTime, default=datetime.now)

    location = relationship("Location", backref="daily_sales")

    def __repr__(self):
        return f"<DailySales loc={self.location_id} date={self.date.date()} total={self.revenue_total}>"


class MonthlyFixedCosts(Base):
    """
    Ежемесячные постоянные расходы по локации.
    Все суммы за месяц в рублях.

    Идея:
    - базовые поля (rent, payroll, logistics, sbp_commission, terminal_commission, taxes, other)
      могут заполняться бэкендом автоматически по формулам;
    - *_manual поля используются как ручной оверрайд: если не None, то в расчётах берём именно их.
    """
    __tablename__ = "monthly_fixed_costs"
    __table_args__ = (
        UniqueConstraint("location_id", "year", "month", name="uq_fixed_costs_location_year_month"),
    )

    id = Column(Integer, primary_key=True, index=True)
    location_id = Column(Integer, ForeignKey("locations.id"), index=True, nullable=False)

    year = Column(Integer, nullable=False)
    month = Column(Integer, nullable=False)  # 1-12

    # Базовые постоянные расходы (авторасчёт)
    rent = Column(Float, default=0.0)                 # Аренда
    payroll = Column(Float, default=0.0)              # ФОТ
    logistics = Column(Float, default=0.0)            # Логистика
    sbp_commission = Column(Float, default=0.0)       # Комиссия Сбер (авто)
    terminal_commission = Column(Float, default=0.0)  # Комиссия терминал (авто)
    taxes = Column(Float, default=0.0)                # Налоги (авто)
    other = Column(Float, default=0.0)                # Прочие (ручной ввод)

    # Ручные оверрайды (если не None — перекрывают авторасчёт)
    rent_manual = Column(Float, nullable=True)                 # Аренда вручную
    payroll_manual = Column(Float, nullable=True)              # ФОТ вручную
    logistics_manual = Column(Float, nullable=True)            # Логистика вручную
    sbp_commission_manual = Column(Float, nullable=True)       # Комиссия Сбер вручную
    terminal_commission_manual = Column(Float, nullable=True)  # Комиссия терминал вручную
    vendista_service_manual = Column(Float, nullable=True)     # Обслуживание Vendista за локацию (ручное)
    taxes_manual = Column(Float, nullable=True)                # Налоги вручную
    other_manual = Column(Float, nullable=True)                # Прочие вручную

    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    location = relationship("Location", backref="monthly_fixed_costs")

    def __repr__(self):
        return f"<MonthlyFixedCosts loc={self.location_id} {self.year}-{self.month}>"


class CleaningReport(Base):
    """Отчет об уборке"""
    __tablename__ = "cleaning_reports"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, index=True)
    location_id = Column(Integer, ForeignKey("locations.id"), index=True)

    # Время
    start_time = Column(DateTime, nullable=True)
    end_time = Column(DateTime, nullable=True)

    # Фотографии (сюда будем писать пути к файлам или идентификаторы)
    point_photo_before = Column(String(255), nullable=True)
    point_photo_after = Column(String(255), nullable=True)
    machine_inside_before = Column(String(255), nullable=True)
    machine_inside_after = Column(String(255), nullable=True)

    # Основное фото отчёта из Telegram (file_id / unique_id)
    photo_file_id = Column(String(255), nullable=True)
    photo_unique_id = Column(String(255), nullable=True)

    # Расходы
    supplies = Column(JSON, nullable=True)
    supply_costs = Column(JSON, nullable=True)
    total_cost = Column(Float, default=0.0)

    # Оценка
    cleanliness_rating = Column(String(50), nullable=True)

    # Служебные
    created_at = Column(DateTime, default=datetime.now, index=True)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    location = relationship("Location", back_populates="reports")

    def __repr__(self):
        return f"<Report #{self.id}>"


# ============ СКЛАД ============


class InventoryItem(Base):
    """
    Номенклатура склада (ингредиенты / расходники).
    """
    __tablename__ = "inventory_items"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, index=True, nullable=False)
    unit = Column(String(50), nullable=False)  # граммы, упаковки, бутылки и т.п.

    # Минимальный общий остаток на складе
    min_global_stock = Column(Float, default=0.0)

    # Текущий общий остаток на складе
    global_stock = Column(Float, default=0.0)

    location_stocks = relationship(
        "LocationStock",
        back_populates="item",
        cascade="all, delete-orphan",
    )

    def __repr__(self):
        return f"<InventoryItem: {self.name} ({self.unit})>"


class LocationStock(Base):
    """
    Остатки конкретного ингредиента на конкретной локации.
    """
    __tablename__ = "location_stocks"
    __table_args__ = (
        UniqueConstraint("location_id", "item_id", name="uq_location_stock_location_item"),
    )

    id = Column(Integer, primary_key=True, index=True)

    location_id = Column(Integer, ForeignKey("locations.id"), index=True, nullable=False)
    item_id = Column(Integer, ForeignKey("inventory_items.id"), index=True, nullable=False)

    current_stock = Column(Float, default=0.0)
    min_location_stock = Column(Float, default=0.0)

    location = relationship("Location", back_populates="location_stocks")
    item = relationship("InventoryItem", back_populates="location_stocks")

    def __repr__(self):
        return f"<LocationStock: loc={self.location_id}, item={self.item_id}, stock={self.current_stock}>"


# ============ ИНИЦИАЛИЗАЦИЯ ============


def init_db():
    """Создать таблицы и добавить локации"""
    print("🔧 Создание таблиц в SQLite...")

    Base.metadata.create_all(bind=engine)
    print("✅ Таблицы созданы!")

    db = SessionLocal()
    try:
        locations_count = db.query(Location).count()
        if locations_count == 0:
            print("📍 Добавление локаций...")
            locations = [
                Location(name="Восстания 104", address="ул. Восстания, 104"),
                Location(name="Достоевского 63", address="ул. Достоевского, 63"),
                Location(name="Фучика 68", address="ул. Фучика, 68"),
                Location(name="П. Лумумбы 47/1", address="П. Лумумбы 47/1"),
                Location(name="КСК", address=""),
                Location(name="Халтурина 8А", address="ул. Халтурина, 8А"),
            ]
            db.add_all(locations)
            db.commit()
            print(f"✅ Добавлено {len(locations)} локаций!")
        else:
            print(f"ℹ️ Уже есть {locations_count} локаций")
    except Exception as e:
        print(f"❌ Ошибка: {e}")
        db.rollback()
    finally:
        db.close()


if __name__ == "__main__":
    init_db()
