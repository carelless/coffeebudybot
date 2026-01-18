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

print("BOT BUILD 2026-01-16 13:49")

logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)

# Локально берем токены из .env, на сервере Amvera переменные окружения перекрывают .env
load_dotenv()

API_TOKEN = os.getenv("API_TOKEN")          # имя переменной, не реальный токен
ADMIN_CHAT_ID = int(os.getenv("ADMIN_CHAT_ID", "0"))

if not API_TOKEN:
    raise RuntimeError("API_TOKEN is not set")

if not ADMIN_CHAT_ID:
    raise RuntimeError("ADMIN_CHAT_ID is not set")

# --- СЕБЕСТОИМОСТЬ ЗА ЕДИНИЦУ ---

COFFEE_PRICE_PER_G = 1.49          # руб за 1 г
DRY_MILK_PRICE_PER_G = 0.68        # руб за 1 г
CHOCOLATE_PRICE_PER_G = 0.56       # руб за 1 г
RAF_MIX_PRICE_PER_G = 0.61         # руб за 1 г

WATER_PRICE_PER_BOTTLE = 330.0     # вода, баллон

CUP_PRICE_PER_PACK = 165.0         # стаканы, упаковка
LID_PRICE_PER_PACK = 80.0          # крышки, упаковка
SUGAR_PRICE_PER_G = 0.17           # руб за 1 г
STIR_PRICE_PER_PACK = 190.0        # размешиватели, упаковка
SYRUP_PRICE_PER_BOTTLE = 300.0     # сиропы, бутылка

NAPKINS_PRICE_PER_PACK = 30.0      # салфетки (сухие), упаковка
WET_WIPES_PRICE_PER_PACK = 200.0   # салфетки (влажные), упаковка
HOLDER_DBL_PRICE_PER_PACK = 750.0  # держатели двойные, упаковка



BASE_DIR = Path(__file__).resolve().parent
PHOTOS_DIR = BASE_DIR / "photos"
PHOTOS_DIR.mkdir(exist_ok=True)


def calc_supply_costs(supplies_dict: Dict[str, Any]) -> Dict[str, float]:
    # ожидания по единицам ввода:
    # кофе, сухое молоко, шоколад, раф смесь, сахар — граммы
    # вода — баллоны
    # стаканы, крышки, размешиватели, салфетки (сухие/влажные), держатели двойные — упаковки
    # сиропы — бутылки

    coffee_g = float(supplies_dict.get("кофе", 0) or 0)
    dry_g = float(supplies_dict.get("сухое молоко", 0) or 0)
    choc_g = float(supplies_dict.get("шоколад", 0) or 0)
    raf_g = float(supplies_dict.get("раф смесь", 0) or 0)

    lids_packs = float(supplies_dict.get("крышки", 0) or 0)
    cups_packs = float(supplies_dict.get("стаканы", 0) or 0)
    stirs_packs = float(supplies_dict.get("размешиватели", 0) or 0)

    sugar_g = float(supplies_dict.get("сахар", 0) or 0)
    water_bottles = float(supplies_dict.get("вода", 0) or 0)

    napkins_packs = float(supplies_dict.get("салфетки", 0) or 0)
    wet_wipes_packs = float(supplies_dict.get("влажные салфетки", 0) or 0)

    holder_dbl_packs = float(supplies_dict.get("держатели двойные", 0) or 0)
    syrup_bottles = float(supplies_dict.get("сиропы", 0) or 0)

    coffee_cost = coffee_g * COFFEE_PRICE_PER_G
    dry_cost = dry_g * DRY_MILK_PRICE_PER_G
    choc_cost = choc_g * CHOCOLATE_PRICE_PER_G
    raf_cost = raf_g * RAF_MIX_PRICE_PER_G

    lids_cost = lids_packs * LID_PRICE_PER_PACK
    cups_cost = cups_packs * CUP_PRICE_PER_PACK
    stirs_cost = stirs_packs * STIR_PRICE_PER_PACK

    sugar_cost = sugar_g * SUGAR_PRICE_PER_G
    water_cost = water_bottles * WATER_PRICE_PER_BOTTLE

    napkins_cost = napkins_packs * NAPKINS_PRICE_PER_PACK
    wet_wipes_cost = wet_wipes_packs * WET_WIPES_PRICE_PER_PACK

    holder_dbl_cost = holder_dbl_packs * HOLDER_DBL_PRICE_PER_PACK
    syrup_cost = syrup_bottles * SYRUP_PRICE_PER_BOTTLE

    total_cost = (
        coffee_cost
        + dry_cost
        + choc_cost
        + raf_cost
        + lids_cost
        + cups_cost
        + stirs_cost
        + sugar_cost
        + water_cost
        + napkins_cost
        + wet_wipes_cost
        + holder_dbl_cost
        + syrup_cost
    )

    return {
        "кофе": coffee_cost,
        "сухое молоко": dry_cost,
        "шоколад": choc_cost,
        "раф смесь": raf_cost,
        "крышки": lids_cost,
        "стаканы": cups_cost,
        "размешиватели": stirs_cost,
        "сахар": sugar_cost,
        "вода": water_cost,
        "салфетки": napkins_cost,
        "влажные салфетки": wet_wipes_cost,
        "держатели двойные": holder_dbl_cost,
        "сиропы": syrup_cost,
        "всего": total_cost,
    }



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


# --- СПРАВОЧНИК РАСХОДНИКОВ ---

SUPPLIES_ITEMS: List[str] = [
    "Кофе",  # ✅ есть
    "Сухое молоко",  # ✅ есть
    "Шоколад",  # ✅ есть
    "Раф смесь",  # ✅ есть
    "Крышки",  # ✅ есть
    "Стаканы",  # ✅ есть
    "Размешиватели",  # ✅ есть
    "Сахар",  # ✅ есть
    "Вода",  # ✅ есть
    "Салфетки",  # ✅ есть
    "Влажные салфетки",  # ✅ есть
    "Трубочки",  # ✅ есть
    "Держатели двойные",  # ✅ есть
    "Держатели одинарные",  # ✅ есть
    "Сиропы",  # ✅ есть
]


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
    # Делаем клавиатуру с расходниками по 2-3 в ряд
    rows: List[List[KeyboardButton]] = []
    row: List[KeyboardButton] = []
    for name in SUPPLIES_ITEMS:
        row.append(KeyboardButton(text=name))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)

    kb = ReplyKeyboardMarkup(
        keyboard=rows,
        resize_keyboard=True,
    )
    return kb


def get_supplies_after_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Заполнить ещё")],
            [KeyboardButton(text="Завершить заполнение")],
            [KeyboardButton(text="⬅ Назад")],
        ],
        resize_keyboard=True,
    )


def get_cleanliness_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="⭐⭐⭐⭐⭐ Отлично")],
            [KeyboardButton(text="⭐⭐⭐⭐ Хорошо")],
            [KeyboardButton(text="⭐⭐⭐ Удовлетворительно")],
            [KeyboardButton(text="❌ Отмена")],
        ],
        resize_keyboard=True,
    )


# --- СТАРТ ---


@dp.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()

    kb = get_locations_keyboard()
    await message.answer(
        "Привет! Выбери локацию, на которой ты сейчас обслуживаешься:",
        reply_markup=kb,
    )


# --- ВЫБОР ЛОКАЦИИ ---


@dp.message(
    F.text.in_(
        [
            "Фучика 68",
            "Достоевского 63",
            "Восстания 104",
            "П. Лумумбы 47/1",
            "Халтурина 8А",
            "КСК",
        ]
    )
)
async def handle_location_choice(message: Message, state: FSMContext):
    user_id = message.from_user.id
    location_name = message.text

    user_location[user_id] = location_name

    # ← ДОБАВЬ ЭТО: сохраняем user_id в state
    await state.update_data(user_id=user_id)
    print(f"🟡 user_id сохранён в state: {user_id}")

    await message.answer(
        f"Локация выбрана: {location_name}\n"
        f"Сейчас сделаем фото-отчёт ДО обслуживания.",
        reply_markup=ReplyKeyboardRemove(),
    )

    await message.answer("Шаг 1/2. Загрузите фото точки ДО обслуживания.")
    await state.set_state(BeforePhotos.point)

# --- ФОТО ДО: ВНУТРИ КОФЕМАШИНЫ ---
@dp.message(BeforePhotos.machine_inside, F.photo)
async def before_machine_inside_photo(message: Message, state: FSMContext):
    photo_id = message.photo[-1].file_id
    data = await state.get_data()
    location = data.get("location") or user_location.get(
        message.from_user.id, "unknown"
    )

    await state.update_data(machine_inside_photo=photo_id)

    if bot is not None:
        file_path = await save_photo_locally(bot, photo_id, "before_inside", location)
        await state.update_data(machine_inside_photo_path=file_path)

    start_service_kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Начать обслуживание")]],
        resize_keyboard=True,
    )

    await message.answer(
        "✅ Принял фото внутри кофемашины ДО.\n"
        "Фото-отчёт ДО завершён.",
    )
    await message.answer(
        "Когда будешь готов, нажми кнопку, чтобы начать обслуживание.",
        reply_markup=start_service_kb,
    )
    await state.set_state(ServiceProcess.waiting_start)

# --- ФОТО ДО: ИНГРЕДИЕНТЫ ---


# ========== ФОТО ДО ОБСЛУЖИВАНИЯ ==========


# --- ФОТО ДО: ОБЩИЙ ВИД ---
@dp.message(BeforePhotos.point, F.photo)
async def before_point_photo(message: Message, state: FSMContext):
    photo_id = message.photo[-1].file_id
    data = await state.get_data()
    location = data.get("location") or user_location.get(
        message.from_user.id, "unknown"
    )

    await state.update_data(point_photo=photo_id)

    if bot is not None:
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


# --- ФОТО ДО: ВНУТРИ КОФЕМАШИНЫ ---
@dp.message(BeforePhotos.machine_inside, F.photo)
async def before_machine_inside_photo(message: Message, state: FSMContext):
    photo_id = message.photo[-1].file_id
    data = await state.get_data()
    location = data.get("location") or user_location.get(
        message.from_user.id, "unknown"
    )

    await state.update_data(machine_inside_photo=photo_id)

    if bot is not None:
        file_path = await save_photo_locally(bot, photo_id, "before_inside", location)
        await state.update_data(machine_inside_photo_path=file_path)

    start_service_kb = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="Начать обслуживание")]],
        resize_keyboard=True,
    )

    await message.answer(
        "✅ Принял фото внутри кофемашины ДО.\n" "Фото-отчёт ДО завершён.",
    )
    await message.answer(
        "Когда будешь готов, нажми кнопку, чтобы начать обслуживание.",
        reply_markup=start_service_kb,
    )
    await state.set_state(ServiceProcess.waiting_start)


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

    if bot is not None:
        file_path = await save_photo_locally(bot, photo_id, "after_point", location)
        await state.update_data(point_photo_after_path=file_path)

    await message.answer(
        "✅ Принял общий вид локации ПОСЛЕ.\n"
        "Шаг 2/2. Загрузите фото ВНУТРИ кофемашины ПОСЛЕ обслуживания."
    )
    await state.set_state(AfterPhotos.machine_inside)


@dp.message(AfterPhotos.point)
async def after_point_photo_wrong(message: Message):
    await message.answer("Отправьте общий вид локации ПОСЛЕ обслуживания.")


# --- ФОТО ПОСЛЕ: ВНУТРИ КОФЕМАШИНЫ ---
@dp.message(AfterPhotos.machine_inside, F.photo)
async def after_machine_inside_photo(message: Message, state: FSMContext):
    photo_id = message.photo[-1].file_id
    data = await state.get_data()
    location = data.get("location") or user_location.get(
        message.from_user.id, "unknown"
    )

    await state.update_data(machine_inside_photo_after=photo_id)

    if bot is not None:
        file_path = await save_photo_locally(bot, photo_id, "after_inside", location)
        await state.update_data(machine_inside_photo_after_path=file_path)

    # формируем превью расходников и кнопку подтверждения отчёта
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


@dp.message(SuppliesFill.choosing_item, F.text.in_(SUPPLIES_ITEMS))
async def supplies_choose_item(message: Message, state: FSMContext):
    item_name = message.text

    # Запоминаем, какой расходник выбран, чтобы потом спросить количество
    await state.update_data(current_item=item_name)

    await message.answer(
        f"Укажи количество для «{item_name}» (число).",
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
        item_name = data.get("current_item")

        await state.update_data(
            pending_item=item_name,
            pending_qty=qty,
        )

        # Показываем введённое значение и кнопки подтверждения/отмены
        await message.answer(
            f"📝 Вы ввели:\n"
            f"**{item_name}**: {qty}\n\n"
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
        supplies=supplies, current_item=None, pending_item=None, pending_qty=None
    )

    await message.answer(
        f"✅ Сохранил: {item_name} — {qty}.\nВыбери, что делать дальше:",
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


@dp.message(AfterPhotos.point)
async def after_point_photo_wrong(message: Message):
    await message.answer("Отправьте общий вид локации ПОСЛЕ.")


# Фото кофемашины внутри ПОСЛЕ
@dp.message(AfterPhotos.machine_inside, F.photo)
async def after_machine_inside_photo(message: Message, state: FSMContext):
    photo_id = message.photo[-1].file_id
    data = await state.get_data()
    location = data.get("location") or user_location.get(
        message.from_user.id, "unknown"
    )

    await state.update_data(machine_inside_photo_after=photo_id)

    if bot is not None:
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
        print(f"🟡 НАЧИНАЮ СОХРАНЕНИЕ В GOOGLE SHEETS...")

        user_id = callback.from_user.id
        await save_to_database(data, callback.bot, ADMIN_CHAT_ID, user_id)


        print(f"🟢 СОХРАНЕНИЕ ЗАВЕРШЕНО!")

        # Формируем список расходников для превью
        supplies_list = data.get("supplies", [])
        supplies_text = "\n".join(
            [f"  • {item['item']}: {item['qty']}" for item in supplies_list]
        )

        # Отправляем админу превью для оценки
        message_text = (
            f"📋 **Новый отчёт для оценки чистоты:**\n\n"
            f"📍 **Локация:** {location_text}\n"
            f"🕐 **Время:** {timestamp}\n\n"
            f"📦 **Расходники:**\n{supplies_text}\n\n"
            f"⭐ **Оцени чистоту после обслуживания:**"
        )

        print(f"🟡 ОТПРАВЛЯЮ СООБЩЕНИЕ АДМИНУ...")
        await callback.bot.send_message(
            ADMIN_CHAT_ID,
            message_text,
            reply_markup=get_cleanliness_keyboard(),
        )
        print(f"🟢 СООБЩЕНИЕ АДМИНУ ОТПРАВЛЕНО!")

        print(f"🟡 ОБНОВЛЯЮ СООБЩЕНИЕ ПОЛЬЗОВАТЕЛЮ...")
        await callback.message.edit_text(
            f"✅ Отчёт успешно сохранен!\n"
            f"📍 {location_text}\n"
            f"⏳ Ожидаем оценку чистоты от администратора..."
        )
        print(f"🟢 СООБЩЕНИЕ ПОЛЬЗОВАТЕЛЮ ОБНОВЛЕНО!")

        print(f"🟡 ОЧИЩАЮ СОСТОЯНИЕ...")
        await state.clear()
        print(f"🟢 СОСТОЯНИЕ ОЧИЩЕНО!")

        print(f"🟡 ОТПРАВЛЯЮ ОТВЕТ НА CALLBACK...")
        await callback.answer("✅ Отчёт отправлен!")
        print(f"🟢 CALLBACK ЗАВЕРШЕН УСПЕШНО!")

    except Exception as e:
        print(f"🔴 ОШИБКА В save_report: {e}")
        import traceback

        traceback.print_exc()
        await callback.answer(f"❌ Ошибка: {e}", show_alert=True)


@dp.message(F.text == "❌ Отмена")
async def global_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Сессия отменена. /start", reply_markup=ReplyKeyboardRemove())


@dp.message()
async def fallback(message: Message):
    await message.answer("Если хочешь начать заново — отправь /start.")


# ===== НОВАЯ ФУНКЦИЯ - СОХРАНЕНИЕ В SQLite БД =====
async def save_to_database(data: Dict[str, Any], bot: Bot, admin_chat_id: int, user_id: int):
    """Сохранить отчет в SQLite БД"""
    from database import save_cleaning_report

    locationtext = data.get("location") or ""
    startcleantime = data.get("start_clean_time")
    endcleantime = data.get("end_clean_time")
    supplies = data.get("supplies") or []

    raw = {item["item"].lower(): item["qty"] for item in supplies}

    all_items = [
        "кофе",
        "сухое молоко",
        "шоколад",
        "раф смесь",
        "крышки",
        "стаканы",
        "размешиватели",
        "сахар",
        "вода",
        "салфетки",
        "влажные салфетки",
        "держатели двойные",
        "сиропы",
    ]

    suppliesdict = {name: float(raw.get(name, 0) or 0) for name in all_items}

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
        # Отправить уведомление админу
        message_text = f"""
✅ <b>Новый отчет #{report_id} сохранен!</b>
📍 Локация: {locationtext}
⏱ Время: {startcleantime} - {endcleantime}
💰 Затраты: {totalcost:.2f} ₽
"""
        await bot.send_message(admin_chat_id, message_text)
        print(f"✅ Отчет #{report_id} успешно сохранен в БД!")
        return True
    else:
        await bot.send_message(admin_chat_id, "❌ Ошибка сохранения отчета в БД")
        print("❌ Ошибка сохранения отчета")
        return False


 
async def main():
    global bot
    bot = Bot(
        token=API_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
