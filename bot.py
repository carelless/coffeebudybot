import asyncio
import logging
from typing import Dict, List, Any
import os
from pathlib import Path


import pandas as pd
from datetime import datetime

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    Message,
    ReplyKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardRemove,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    CallbackQuery,
)

from dotenv import load_dotenv
import os

import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, Optional

from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery, TelegramObject


@dataclass
class BucketState:
    tokens: float
    last_ts: float


class RateLimitMiddleware(BaseMiddleware):
    """
    Ограничивает частоту апдейтов на пользователя.
    Работает для Message и CallbackQuery.

    Token bucket:
      - rate_per_sec: средний лимит (токенов/сек)
      - burst: максимальный запас токенов (разрешенный всплеск)
    """

    def __init__(
        self,
        rate_per_sec: float = 2.0,   # 2 события/сек средним
        burst: int = 8,              # до 8 подряд в "залпе"
        warn_cooldown_sec: float = 2.0,  # как часто можно предупреждать
        exempt_user_ids: Optional[set[int]] = None,
    ):
        self.rate_per_sec = rate_per_sec
        self.burst = float(burst)
        self.warn_cooldown_sec = warn_cooldown_sec
        self.exempt_user_ids = exempt_user_ids or set()

        self._buckets: Dict[int, BucketState] = {}
        self._last_warn: Dict[int, float] = {}

    def _get_user_id(self, event: TelegramObject) -> Optional[int]:
        if isinstance(event, Message) and event.from_user:
            return event.from_user.id
        if isinstance(event, CallbackQuery) and event.from_user:
            return event.from_user.id
        return None

    def _allow(self, user_id: int) -> bool:
        now = time.monotonic()
        st = self._buckets.get(user_id)

        if st is None:
            # новый пользователь: полный бак
            self._buckets[user_id] = BucketState(tokens=self.burst - 1.0, last_ts=now)
            return True

        dt = max(0.0, now - st.last_ts)
        st.last_ts = now

        # пополнение токенов
        st.tokens = min(self.burst, st.tokens + dt * self.rate_per_sec)

        if st.tokens >= 1.0:
            st.tokens -= 1.0
            return True

        return False

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        user_id = self._get_user_id(event)
        if user_id is None:
            return await handler(event, data)

        if user_id in self.exempt_user_ids:
            return await handler(event, data)

        if self._allow(user_id):
            return await handler(event, data)

        # Заблокировано: ответим "мягко", но не спамим предупреждениями
        now = time.monotonic()
        last = self._last_warn.get(user_id, 0.0)
        if now - last >= self.warn_cooldown_sec:
            self._last_warn[user_id] = now

            if isinstance(event, CallbackQuery):
                # чтобы кнопка не "крутилась"
                try:
                    await event.answer("Слишком часто. Подожди пару секунд 🙂", show_alert=False)
                except Exception:
                    pass
            elif isinstance(event, Message):
                # лучше не отвечать на КАЖДОЕ сообщение, но раз в cooldown можно
                try:
                    await event.answer("Слишком часто. Подожди пару секунд 🙂")
                except Exception:
                    pass

        # ВАЖНО: не вызываем handler → событие "съедено"
        return None


print("BOT BUILD 2026-01-16 13:49")

logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)

# Локально берем токены из .env, на сервере Amvera переменные окружения перекрывают .env
load_dotenv()

API_TOKEN = os.getenv("API_TOKEN")          # имя переменной, не реальный токен
_admin_raw = os.getenv("ADMIN_CHAT_IDS", "")
ADMIN_CHAT_IDS = [int(x.strip()) for x in _admin_raw.split(",") if x.strip().isdigit()]

if not ADMIN_CHAT_IDS:
    raise RuntimeError("ADMIN_CHAT_IDS is not set")

_allowed_raw = os.getenv("ALLOWED_USER_IDS", "").strip()
ALLOWED_USER_IDS = {
    int(x.strip())
    for x in _allowed_raw.split(",")
    if x.strip().isdigit()
}

def is_allowed_user(user_id: int) -> bool:
    # Если список пуст — доступ разрешён всем (удобно для разработки)
    return (not ALLOWED_USER_IDS) or (user_id in ALLOWED_USER_IDS)

def norm_item(s: str) -> str:
    return " ".join((s or "").strip().lower().split())


# ===== ЕДИНЫЙ КАТАЛОГ РАСХОДНИКОВ =====
# key — нормализованное имя (как будет храниться/считаться)
# label — как показывать пользователю
# unit — смысловая единица (для подсказок)
# price — цена за unit
SUPPLIES_CATALOG = {
    "кофе":              {"label": "Кофе",              "unit": "g",      "price": 1.49},
    "сухое молоко":      {"label": "Сухое молоко",      "unit": "g",      "price": 0.68},
    "шоколад":           {"label": "Шоколад",           "unit": "g",      "price": 0.56},
    "раф смесь":         {"label": "Раф смесь",         "unit": "g",      "price": 0.61},
    "сахар":             {"label": "Сахар",             "unit": "g",      "price": 0.17},

    "вода":              {"label": "Вода",              "unit": "bottle", "price": 330.0},

    "стаканы":           {"label": "Стаканы",           "unit": "pack",   "price": 165.0},
    "крышки":            {"label": "Крышки",            "unit": "pack",   "price": 80.0},
    "размешиватели":     {"label": "Размешиватели",     "unit": "pack",   "price": 190.0},

    "салфетки":          {"label": "Салфетки",          "unit": "pack",   "price": 30.0},
    "влажные салфетки":  {"label": "Влажные салфетки",  "unit": "pack",   "price": 200.0},

    "держатели двойные": {"label": "Держатели двойные", "unit": "pack",   "price": 750.0},
    "сиропы":            {"label": "Сиропы",            "unit": "bottle", "price": 300.0},
}

SUPPLIES_LABELS = [v["label"] for v in SUPPLIES_CATALOG.values()]
LABEL_TO_KEY = {v["label"]: k for k, v in SUPPLIES_CATALOG.items()}




BASE_DIR = Path(__file__).resolve().parent
PHOTOS_DIR = BASE_DIR / "photos"
PHOTOS_DIR.mkdir(exist_ok=True)
PHOTO_IO_LIMIT = int(os.getenv("PHOTO_IO_LIMIT", "3"))
PHOTO_IO_SEMAPHORE = asyncio.Semaphore(PHOTO_IO_LIMIT)


PHOTO_IO_SEMAPHORE = asyncio.Semaphore(int(os.getenv("PHOTO_IO_LIMIT", "3")))
async def save_photo_locally(bot: Bot, file_id: str, prefix: str, location: str) -> str:
    async with PHOTO_IO_SEMAPHORE:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_location = location.replace(" ", "_").replace("/", "_")
        filename = f"{prefix}_{safe_location}_{ts}.jpg"
        file_path = PHOTOS_DIR / filename

        tg_file = await bot.get_file(file_id)
        await bot.download(tg_file, destination=file_path)

        return str(file_path)



def format_supplies_text(supplies: List[Dict[str, Any]]) -> str:
    if not supplies:
        return " (не указаны)"

    lines = []
    for s in supplies:
        key = norm_item(s.get("item", ""))
        label = SUPPLIES_CATALOG.get(key, {}).get("label", s.get("item"))
        qty = s.get("qty")
        lines.append(f" • {label}: {qty}")

    return "\n".join(lines)


def calc_supply_costs(supplies_dict: Dict[str, Any]) -> Dict[str, float]:
    costs: Dict[str, float] = {}
    total = 0.0

    for key, meta in SUPPLIES_CATALOG.items():
        qty = float(supplies_dict.get(key, 0) or 0)
        cost = qty * float(meta.get("price") or 0)
        costs[key] = cost
        total += cost

    costs["всего"] = total
    return costs



async def save_photo_locally(bot: Bot, file_id: str, prefix: str, location: str) -> str:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_location = location.replace(" ", "_").replace("/", "_")
    filename = f"{prefix}_{safe_location}_{ts}.jpg"
    file_path = PHOTOS_DIR / filename

    tg_file = await bot.get_file(file_id)
    await bot.download(tg_file, destination=file_path)

    return str(file_path)

if os.getenv("ENABLE_FILE_LOG", "0") == "1":
    from logging.handlers import RotatingFileHandler
    handler = RotatingFileHandler("bot.log", maxBytes=1_000_000, backupCount=5)
    logging.getLogger().addHandler(handler)


dp = Dispatcher()
 
# Троттлинг (настройки можно вынести в env)
RATE_PER_SEC = float(os.getenv("RATE_PER_SEC", "2.0"))
RATE_BURST = int(os.getenv("RATE_BURST", "8"))
RATE_WARN_COOLDOWN = float(os.getenv("RATE_WARN_COOLDOWN", "2.0"))

exempt = set(ADMIN_CHAT_IDS)  # админам не режем
# при желании можно exempt |= set(ALLOWED_USER_IDS) — но я бы НЕ делал так, иначе "свои" смогут заддосить

rate_mw = RateLimitMiddleware(
    rate_per_sec=RATE_PER_SEC,
    burst=RATE_BURST,
    warn_cooldown_sec=RATE_WARN_COOLDOWN,
    exempt_user_ids=exempt,
)

# Вешаем на message и callback_query (самое важное)
dp.message.middleware(rate_mw)
dp.callback_query.middleware(rate_mw)


from aiogram.types.error_event import ErrorEvent
from aiogram.exceptions import TelegramRetryAfter

@dp.error()
async def global_error_handler(event: ErrorEvent):
    exc = event.exception

    # лимит Telegram (слишком часто шлём сообщения/фото)
    if isinstance(exc, TelegramRetryAfter):
        logging.warning(f"TelegramRetryAfter: {exc.retry_after} sec")
        return

    logging.exception("Unhandled error in handler", exc_info=exc)

    # если есть message, можно уведомить пользователя
    if event.update.message:
        await event.update.message.answer(
            "❌ Произошла непредвиденная ошибка, попробуй ещё раз или /start"
        )
 
@dp.update()
async def debug_all_updates(update):
    if hasattr(update, "callback_query") and update.callback_query:
        print(f"🔵 CALLBACK ПОЛУЧЕН: {update.callback_query.data}")
    if hasattr(update, "message") and update.message:
        if update.message.text:
            print(f"🔵 MESSAGE: {update.message.text}")


bot: Bot | None = None


# Память: какую локацию выбрал пользователь
user_location: Dict[int, str] = {}


# --- СОСТОЯНИЯ ---


class BeforePhotos(StatesGroup):
    point = State()  # общий вид локации ДО
    machine_inside = State()  # кофемашина внутри ДО


class AfterPhotos(StatesGroup):
    point = State()  # общий вид локации ПОСЛЕ
    machine_inside = State()  # кофемашина внутри ПОСЛЕ
    cleanliness = State()


class FinalReport(StatesGroup):
    confirmation = State()


class ServiceProcess(StatesGroup):
    waiting_start = State()  # ждём "Начать обслуживание"
    washing = State()  # ждём "Запущено"
    cleaning = State()  # уборка


class SuppliesFill(StatesGroup):
    waiting_button = State()
    choosing_item = State()
    entering_quantity = State()
    confirm_quantity = State()  # ← новое состояние для подтверждения
    after_item = State()

def get_locations_keyboard() -> ReplyKeyboardMarkup:
    buttons = [
        [KeyboardButton(text="Фучика 68")],
        [KeyboardButton(text="Достоевского 63")],
        [KeyboardButton(text="Восстания 104")],
        [KeyboardButton(text="П. Лумумбы 47/1")],
        [KeyboardButton(text="Халтурина 8А")],
        [KeyboardButton(text="КСК")],
    ]
    keyboard = ReplyKeyboardMarkup(
        keyboard=buttons,
        resize_keyboard=True,
        one_time_keyboard=False,
    )
    return keyboard


def get_supplies_keyboard() -> ReplyKeyboardMarkup:
    rows: List[List[KeyboardButton]] = []
    row: List[KeyboardButton] = []

    for label in SUPPLIES_LABELS:
        row.append(KeyboardButton(text=label))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)

    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)



def get_supplies_after_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Заполнить ещё")],
            [KeyboardButton(text="Завершить заполнение")],
            [KeyboardButton(text="⬅ Назад")],
        ],
        resize_keyboard=True,
    )


def get_cleanliness_inline_keyboard(report_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="⭐⭐⭐⭐⭐ Отлично", callback_data=f"rate:{report_id}:5"),
            ],
            [
                InlineKeyboardButton(text="⭐⭐⭐⭐ Хорошо", callback_data=f"rate:{report_id}:4"),
            ],
            [
                InlineKeyboardButton(text="⭐⭐⭐ Удовлетворительно", callback_data=f"rate:{report_id}:3"),
            ],
            [
                InlineKeyboardButton(text="❌ Отмена", callback_data=f"rate:{report_id}:cancel"),
            ],
        ]
    )



# --- СТАРТ ---


@dp.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    if not is_allowed_user(message.from_user.id):
        await message.answer("⛔ Доступ запрещён.")
        return

    await state.clear()

    kb = get_locations_keyboard()
    await message.answer(
        "Привет! Выбери локацию, на которой ты сейчас обслуживаешься:",
        reply_markup=kb,
    )


# --- ВЫБОР ЛОКАЦИИ ---


@dp.message(
    F.text.in_(
        {
            "Фучика 68",
            "Достоевского 63",
            "Восстания 104",
            "П. Лумумбы 47/1",
            "Халтурина 8А",
            "КСК",
        }
    )
)
async def handle_location_choice(message: Message, state: FSMContext):
    if not is_allowed_user(message.from_user.id):
        await message.answer("⛔ Доступ запрещён.")
        return

    user_id = message.from_user.id
    location_name = message.text

    user_location[user_id] = location_name

    # сохраняем в state
    await state.update_data(user_id=user_id, location=location_name)

    await message.answer(
        f"Локация выбрана: {location_name}\n"
        f"Сейчас сделаем фото-отчёт ДО обслуживания.",
        reply_markup=ReplyKeyboardRemove(),
    )

    await message.answer("Шаг 1/2. Загрузите фото точки ДО обслуживания.")
    await state.set_state(BeforePhotos.point)


# --- ФОТО ДО: ОБЩИЙ ВИД ---
@dp.message(BeforePhotos.point, F.photo)
async def before_point_photo(message: Message, state: FSMContext):
    photo_id = message.photo[-1].file_id
    data = await state.get_data()
    location = data.get("location") or user_location.get(
        message.from_user.id, "unknown"
    )

    await state.update_data(point_photo=photo_id)

    
    file_path = await save_photo_locally(bot, photo_id, "before_point", location)
    await state.update_data(point_photo_path=file_path)

    await message.answer(
        "✅ Принял общий вид локации ДО.\n"
        "Шаг 2/2. Загрузите фото ВНУТРИ кофемашины ДО обслуживания."
    )
    await state.set_state(BeforePhotos.machine_inside)


@dp.message(BeforePhotos.point)
async def before_point_photo_wrong(message: Message):
    await message.answer(
        "Пожалуйста, отправьте фото общего вида локации ДО обслуживания."
    )

@dp.message(BeforePhotos.machine_inside)
async def before_machine_inside_photo_wrong(message: Message):
    await message.answer(
        "Пожалуйста, отправьте фото ВНУТРИ кофемашины ДО обслуживания."
    )


# ========== ФОТО ПОСЛЕ ОБСЛУЖИВАНИЯ ==========


# --- ФОТО ПОСЛЕ: ОБЩИЙ ВИД ---
@dp.message(AfterPhotos.point, F.photo)
async def after_point_photo(message: Message, state: FSMContext):
    photo_id = message.photo[-1].file_id
    data = await state.get_data()
    location = data.get("location") or user_location.get(
        message.from_user.id, "unknown"
    )

    await state.update_data(point_photo_after=photo_id)

    
    file_path = await save_photo_locally(bot, photo_id, "after_point", location)
    await state.update_data(point_photo_after_path=file_path)

    await message.answer(
        "✅ Принял общий вид локации ПОСЛЕ.\n"
        "Шаг 2/2. Загрузите фото ВНУТРИ кофемашины ПОСЛЕ обслуживания."
    )
    await state.set_state(AfterPhotos.machine_inside)

# --- ФОТО ПОСЛЕ: ВНУТРИ КОФЕМАШИНЫ ---
@dp.message(AfterPhotos.machine_inside, F.photo)
async def after_machine_inside_photo(message: Message, state: FSMContext):
    photo_id = message.photo[-1].file_id
    data = await state.get_data()
    location = data.get("location") or user_location.get(
        message.from_user.id, "unknown"
    )

    await state.update_data(machine_inside_photo_after=photo_id)

    
    file_path = await save_photo_locally(bot, photo_id, "after_inside", location)
    await state.update_data(machine_inside_photo_after_path=file_path)

    # формируем превью расходников и кнопку подтверждения отчёта
    data = await state.get_data()
    supplies = data.get("supplies", [])
    location_text = data.get("location") or user_location.get(
        message.from_user.id, "неизвестно"
    )

    supplies_text = format_supplies_text(supplies)


    keyboard = get_fill_finish_keyboard()

    await message.answer(
        "✅ Принял фото ВНУТРИ кофемашины ПОСЛЕ.\n"
        "✅ Фото-отчёт ПОСЛЕ завершён!\n\n"
        f"📍 Локация: {location_text}\n"
        f"📦 Расходники:\n{supplies_text}\n\n"
        "⬇️ Проверь данные и нажми кнопку, чтобы отправить отчёт.",
        reply_markup=keyboard,
    )

    await state.set_state(FinalReport.confirmation)


@dp.message(AfterPhotos.machine_inside)
async def after_machine_inside_photo_wrong(message: Message):
    await message.answer(
        "Пожалуйста, отправьте фото ВНУТРИ кофемашины ПОСЛЕ обслуживания."
    )



# --- ОБСЛУЖИВАНИЕ: КНОПКА "НАЧАТЬ ОБСЛУЖИВАНИЕ" ---


@dp.message(ServiceProcess.waiting_start, F.text == "Начать обслуживание")
async def start_service(message: Message, state: FSMContext):
    # фиксируем время начала уборки
    await state.update_data(
        start_clean_time=datetime.now().strftime("%d.%m.%Y %H:%M:%S")
    )
    started_kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Запущено")]],
        resize_keyboard=True,
    )

    await message.answer(
        "Запустите автоматическую промывку кофемашины.\n"
        "Когда запустите промывку, нажми кнопку «Запущено».",
        reply_markup=started_kb,
    )

    await state.set_state(ServiceProcess.washing)


@dp.message(ServiceProcess.waiting_start)
async def start_service_wrong(message: Message):
    await message.answer("Нажми, пожалуйста, на кнопку «Начать обслуживание».")


# --- ОБСЛУЖИВАНИЕ: ПРОМЫВКА ("ЗАПУЩЕНО") ---


@dp.message(ServiceProcess.washing, F.text == "Запущено")
async def washing_started(message: Message, state: FSMContext):
    cleaning_text = (
        "Начните уборку на локации по чек-листу:\n"
        "- уберите жмых из контейнера\n"
        "- очистите внутренности кофемашины\n"
        "- очистите поверхность столешницы\n"
        "- очистите поверхность сиропницы\n"
        "- очистите отсеки для размешивателей, крышек, сахара\n"
        "- протрите кофемашину\n"
        "- протрите отсек для выдачи стаканов\n"
        "- протрите терминал\n"
        "- протрите верхнюю часть стойки\n"
        "- протрите внутренности стойки\n"
        "- замените мусорный мешок"
    )

    finish_clean_kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Завершить уборку на локации")]],
        resize_keyboard=True,
    )

    await message.answer(cleaning_text, reply_markup=finish_clean_kb)

    await state.set_state(ServiceProcess.cleaning)


@dp.message(ServiceProcess.washing)
async def washing_wrong(message: Message):
    await message.answer("Когда запустишь промывку, нажми кнопку «Запущено».")


# --- ОБСЛУЖИВАНИЕ: ЗАВЕРШЕНИЕ УБОРКИ И ПЕРЕХОД К РАСХОДНИКАМ ---


@dp.message(ServiceProcess.cleaning, F.text == "Завершить уборку на локации")
async def cleaning_finished(message: Message, state: FSMContext):
    # Кнопка для перехода к расходникам
    supplies_button_kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Заполнить расходники и ингредиенты")]],
        resize_keyboard=True,
    )

    await message.answer(
        "Уборка на локации завершена.\n"
        "Дальше заполним расходные материалы и ингредиенты.",
        reply_markup=supplies_button_kb,
    )

    await state.set_state(SuppliesFill.waiting_button)


@dp.message(ServiceProcess.cleaning)
async def cleaning_wrong(message: Message):
    await message.answer(
        "Нажми кнопку «Завершить уборку на локации» только после фактического завершения уборки."
    )


# --- РАСХОДНИКИ: НАЖАТИЕ КНОПКИ "ЗАПОЛНИТЬ..." ---


@dp.message(SuppliesFill.waiting_button, F.text == "Заполнить расходники и ингредиенты")
async def supplies_start(message: Message, state: FSMContext):
    await message.answer(
        "Сначала используй расходные материалы и ингредиенты из остатков на локации.\n"
        "Затем выбери, что ты заполняешь:",
        reply_markup=get_supplies_keyboard(),
    )

    # Инициализируем список введённых расходников в состоянии
    await state.update_data(supplies=[])
    await state.set_state(SuppliesFill.choosing_item)


@dp.message(SuppliesFill.waiting_button)
async def supplies_start_wrong(message: Message):
    await message.answer(
        "Нажми, пожалуйста, кнопку «Заполнить расходники и ингредиенты»."
    )


# --- РАСХОДНИКИ: ВЫБОР ПОЗИЦИИ ---


@dp.message(SuppliesFill.choosing_item, F.text.in_(SUPPLIES_LABELS))
async def supplies_choose_item(message: Message, state: FSMContext):
    label = message.text
    key = LABEL_TO_KEY.get(label)  # "Кофе" -> "кофе"
    if not key:
        await message.answer("Пожалуйста, выбери расходник из списка кнопок.")
        return

    await state.update_data(current_item=key)

    await message.answer(
        f"Укажи количество для «{label}» (число).",
        reply_markup=ReplyKeyboardRemove(),
    )
    await state.set_state(SuppliesFill.entering_quantity)



@dp.message(SuppliesFill.choosing_item)
async def supplies_choose_item_wrong(message: Message):
    await message.answer("Пожалуйста, выбери расходник из списка кнопок.")


# --- РАСХОДНИКИ: ВВОД КОЛИЧЕСТВА ---


@dp.message(SuppliesFill.entering_quantity)
async def supplies_enter_quantity(message: Message, state: FSMContext):
    try:
        qty = float(message.text)
        data = await state.get_data()
        item_name = data.get("current_item")  # это ключ, например "кофе"

        await state.update_data(
            pending_item=item_name,
            pending_qty=qty,
        )

        label = SUPPLIES_CATALOG.get(item_name, {}).get("label", item_name)

        await message.answer(
            f"📝 Вы ввели:\n"
            f"**{label}**: {qty}\n\n"
            f"Подтвердить или изменить?",
            reply_markup=get_confirm_cancel_keyboard(),
        )
        await state.set_state(SuppliesFill.confirm_quantity)

    except ValueError:
        await message.answer(
            "❌ Неверный формат. Введи число (например: 1000 или 500.5)"
        )



def get_confirm_cancel_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="✅ Подтвердить"),
                KeyboardButton(text="❌ Отмена"),
            ]
        ],
        resize_keyboard=True,
    )


@dp.message(SuppliesFill.confirm_quantity, F.text == "✅ Подтвердить")
async def confirm_quantity(message: Message, state: FSMContext):
    data = await state.get_data()
    item_name = data.get("pending_item")
    qty = data.get("pending_qty")
    supplies = data.get("supplies", [])

    supplies.append({"item": item_name, "qty": qty})

    await state.update_data(
        supplies=supplies,
        current_item=None,
        pending_item=None,
        pending_qty=None,
    )

    label = SUPPLIES_CATALOG.get(item_name, {}).get("label", item_name)

    await message.answer(
        f"✅ Сохранил: {label} — {qty}.\n"
        f"Выбери, что делать дальше:",
        reply_markup=get_supplies_after_keyboard(),
    )
    await state.set_state(SuppliesFill.after_item)



@dp.message(SuppliesFill.confirm_quantity, F.text == "❌ Отмена")
async def cancel_quantity(message: Message, state: FSMContext):
    await state.update_data(pending_item=None, pending_qty=None)

    await message.answer(
        "🔄 Отмено́. Выбери ингредиент заново или заверши заполнение:",
        reply_markup=get_supplies_keyboard(),
    )
    await state.set_state(SuppliesFill.choosing_item)


# --- РАСХОДНИКИ: РЕШЕНИЕ — ЕЩЁ ИЛИ ЗАВЕРШИТЬ ---


@dp.message(SuppliesFill.after_item, F.text == "Заполнить ещё")
async def supplies_fill_more(message: Message, state: FSMContext):
    await message.answer(
        "Выбери следующий расходник:",
        reply_markup=get_supplies_keyboard(),
    )
    await state.set_state(SuppliesFill.choosing_item)


@dp.message(SuppliesFill.after_item, F.text == "Завершить заполнение")
async def supplies_finish(message: Message, state: FSMContext):
    data = await state.get_data()
    supplies: List[Dict[str, Any]] = data.get("supplies", [])
    location_text = user_location.get(message.from_user.id, "неизвестная локация")

    if supplies:
        lines = [f"Локация: {location_text}", "Введённые расходники:"]
        for s in supplies:
            lines.append(f"- {s['item']}: {s['qty']}")
        text = "\n".join(lines)
    else:
        text = "Расходники не были введены."

    await message.answer(
        text
        + "\n\n✅ Заполнение завершено!\nТеперь сделаем фото-отчёт ПОСЛЕ обслуживания.",
        reply_markup=ReplyKeyboardRemove(),
    )
    # ← КЛЮЧЕВОЕ: сохраняем данные для финала
    await state.update_data(location=location_text, supplies=supplies)

    await message.answer("📸 Шаг 1/2 ПОСЛЕ. Загрузите фото точки ПОСЛЕ обслуживания.")
    await state.set_state(AfterPhotos.point)  # ← Переход к новым фото

# Фото кофемашины внутри ПОСЛЕ
@dp.message(AfterPhotos.machine_inside, F.photo)
async def after_machine_inside_photo(message: Message, state: FSMContext):
    photo_id = message.photo[-1].file_id
    data = await state.get_data()
    location = data.get("location") or user_location.get(
        message.from_user.id, "unknown"
    )

    await state.update_data(machine_inside_photo_after=photo_id)

    
    file_path = await save_photo_locally(bot, photo_id, "after_inside", location)
    await state.update_data(machine_inside_photo_after_path=file_path)

    # здесь уже формируем превью расходников и кнопку подтверждения отчёта
    data = await state.get_data()
    supplies = data.get("supplies", [])
    location_text = data.get("location") or user_location.get(
        message.from_user.id, "неизвестно"
    )

    supplies_text = (
        "\n".join([f" • {s['item']}: {s['qty']}" for s in supplies])
        if supplies
        else " (не указаны)"
    )

    keyboard = get_fill_finish_keyboard()

    await message.answer(
        "✅ Принял фото ВНУТРИ кофемашины ПОСЛЕ.\n"
        "✅ Фото-отчёт ПОСЛЕ завершён!\n\n"
        f"📍 Локация: {location_text}\n"
        f"📦 Расходники:\n{supplies_text}\n\n"
        "⬇️ Проверь данные и нажми кнопку, чтобы отправить отчёт.",
        reply_markup=keyboard,
    )

    await state.set_state(FinalReport.confirmation)


def get_fill_finish_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Подтвердить отчёт",
                    callback_data="confirmreport",  # ← ДОЛЖНО БЫТЬ РОВНО "confirmreport"
                )
            ]
        ]
    )

@dp.callback_query(F.data.startswith("rate:"))
async def admin_rate_cleanliness(callback: CallbackQuery):
    # Разбираем callback_data: rate:<report_id>:<score>
    parts = callback.data.split(":")
    if len(parts) != 3:
        await callback.answer("❌ Некорректные данные", show_alert=True)
        return

    _, report_id_raw, score_raw = parts

    # Проверяем, что это админ
    if callback.from_user.id not in ADMIN_CHAT_IDS:
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    
    # Отмена
    if score_raw == "cancel":
        await callback.message.edit_text("🚫 Оценка отменена администратором.")
        await callback.answer("Отменено")
        return

    try:
        report_id = int(report_id_raw)
        score = int(score_raw)
        if score not in (3, 4, 5):
            raise ValueError("score out of range")
    except ValueError:
        await callback.answer("❌ Некорректная оценка", show_alert=True)
        return

    # Пишем в БД
    from database import set_cleanliness_rating

    mapping = {5: "⭐⭐⭐⭐⭐ Отлично", 4: "⭐⭐⭐⭐ Хорошо", 3: "⭐⭐⭐ Удовлетворительно"}
    rating_text = mapping[score]

    ok = set_cleanliness_rating(report_id, rating_text)
    if not ok:
        await callback.answer("❌ Не смог сохранить оценку", show_alert=True)
        return

    # Обновляем сообщение админу (чтобы было видно, что оценка применена)
    await callback.message.edit_text(
        f"✅ Оценка сохранена для отчёта #{report_id}\n"
        f"⭐ {rating_text}"
    )
    await callback.answer("Сохранено ✅")


@dp.callback_query(F.data == "confirmreport")
async def save_report(callback: CallbackQuery, state: FSMContext):
    print("🟢 SAVE_REPORT ВЫЗВАНА!")
    print(f"🟡 callback.data = {callback.data}")
    current_state = await state.get_state()
    print(f"🟡 ТЕКУЩЕЕ СОСТОЯНИЕ = {current_state}")
    data = await state.get_data()
    print(f"🟡 user_id из data = {data.get('user_id')}")
    print(f"🟡 location = {data.get('location')}")
    print(f"🟡 supplies count = {len(data.get('supplies', []))}")

    try:
        # фиксируем время окончания уборки
        end_clean_time = datetime.now().strftime("%d.%m.%Y %H:%M:%S")
        data["end_clean_time"] = end_clean_time

        location_text = data.get("location", "неизвестно")
        timestamp = datetime.now().strftime("%d.%m.%Y %H:%M")
        print("🟡 НАЧИНАЮ СОХРАНЕНИЕ В БД...")

        user_id = callback.from_user.id
        report_id = await save_to_database(data, callback.bot, ADMIN_CHAT_IDS, user_id)

        print("🟢 СОХРАНЕНИЕ ЗАВЕРШЕНО!")

        # Формируем список расходников для превью
        supplies_list = data.get("supplies", [])
        supplies_text = format_supplies_text(supplies_list)


        if report_id:
            message_text = (
                f"📋 **Новый отчёт #{report_id} для оценки чистоты:**\n\n"
                f"📍 **Локация:** {location_text}\n"
                f"🕐 **Время:** {timestamp}\n\n"
                f"📦 **Расходники:**\n{supplies_text}\n\n"
                f"⭐ **Оцени чистоту после обслуживания:**"
            )

            for admin_id in ADMIN_CHAT_IDS:
               await callback.bot.send_message(
               admin_id,
               message_text,
               reply_markup=get_cleanliness_inline_keyboard(report_id),
            )


            await callback.message.edit_text(
                f"✅ Отчёт успешно сохранен!\n"
                f"📍 {location_text}\n"
                f"⏳ Ожидаем оценку чистоты от администратора..."
            )
        else:
            await callback.bot.send_message(
                ADMIN_CHAT_IDS,
                "❌ Не удалось сохранить отчёт, оценка невозможна.",
            )
            await callback.message.edit_text(
                f"❌ Не удалось сохранить отчёт по локации: {location_text}"
            )

        await state.clear()
        await callback.answer("✅ Готово!")

    except Exception as e:
        print(f"🔴 ОШИБКА В save_report: {e}")
        import traceback
        traceback.print_exc()
        await callback.answer(f"❌ Ошибка: {e}", show_alert=True)

@dp.message(F.text == "/cancel")
async def cancel_command(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "Сессия отменена. Чтобы начать заново — отправь /start",
        reply_markup=ReplyKeyboardRemove(),
    )


@dp.message(F.text.in_({"🚫 Сброс", "/cancel"}))
async def global_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Сессия отменена. /start", reply_markup=ReplyKeyboardRemove())


@dp.message()
async def fallback(message: Message):
    await message.answer("Если хочешь начать заново — отправь /start.")


# ===== НОВАЯ ФУНКЦИЯ - СОХРАНЕНИЕ В SQLite БД =====
async def save_to_database(data: Dict[str, Any], bot: Bot, user_id: int):
    """Сохранить отчет в SQLite БД"""
    from database import save_cleaning_report

    locationtext = data.get("location") or ""
    startcleantime = data.get("start_clean_time")
    endcleantime = data.get("end_clean_time")
    supplies = data.get("supplies") or []

    # Собираем количества по нормализованным ключам
    raw: Dict[str, float] = {}
    for item in supplies:
        key = norm_item(item.get("item") or "")
        if not key:
            continue
        raw[key] = float(item.get("qty") or 0)

    # Считаем только то, что есть в каталоге
    suppliesdict = {key: float(raw.get(key, 0) or 0) for key in SUPPLIES_CATALOG.keys()}

    costs = calc_supply_costs(suppliesdict)
    totalcost = float(costs.get("всего", 0) or 0)

    logging.info(f"DEBUG suppliesdict = {suppliesdict}")
    logging.info(f"DEBUG costs = {costs}")
    logging.info(f"DEBUG totalcost = {totalcost}")

    savedata = {
        "user_id": user_id,
        "location": locationtext,
        "start_time": startcleantime,
        "end_time": endcleantime,
        "supplies": supplies,
        "supply_costs": costs,
        "total_cost": totalcost,
        "point_photo_before": data.get("point_photo"),
        "point_photo_after": data.get("point_photo_after"),
        "machine_inside_before": data.get("machine_inside_photo"),
        "machine_inside_after": data.get("machine_inside_photo_after"),
        "cleanliness_rating": data.get("cleanliness_rating"),
    }

    report_id = save_cleaning_report(savedata)

    if report_id:
        message_text = (
            f"✅ <b>Новый отчет #{report_id} сохранен!</b>\n"
            f"📍 Локация: {locationtext}\n"
            f"⏱ Время: {startcleantime} - {endcleantime}\n"
            f"💰 Затраты: {totalcost:.2f} ₽"
        )
        await notify_admins(bot, message_text)
        return report_id
    
    await notify_admins(bot, "❌ Ошибка сохранения отчета в БД")
    return None
from aiogram.exceptions import TelegramRetryAfter

async def safe_send_message(bot: Bot, chat_id: int, text: str, **kwargs):
    for attempt in range(3):
        try:
            return await bot.send_message(chat_id, text, **kwargs)
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after + 0.5)
        except Exception:
            logging.exception("send_message failed chat_id=%s", chat_id)
            break
    return None

async def notify_admins(bot: Bot, text: str, **kwargs):
    for admin_id in ADMIN_CHAT_IDS:
        await safe_send_message(bot, admin_id, text, **kwargs)


    await bot.send_message(ADMIN_CHAT_IDS, "❌ Ошибка сохранения отчета в БД")
    print("❌ Ошибка сохранения отчета")
    return None



 
async def main():
    global bot
    bot = Bot(
        token=API_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
