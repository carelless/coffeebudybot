import asyncio
import logging
from typing import Dict, List, Any
import os
from pathlib import Path
from datetime import datetime
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import CommandStart, Command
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

print("BOT BUILD 2026-01-16 13:49")

logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

load_dotenv()

# Получаем токен и ID админа из окружения. При отсутствии ADMIN_CHAT_ID пробуем ADMIN_CHAT_IDS.
API_TOKEN = os.getenv("API_TOKEN")
admin_chat_id_env = os.getenv("ADMIN_CHAT_ID") or os.getenv("ADMIN_CHAT_IDS")
try:
    # Если указано несколько ID через запятую, берём первый
    ADMIN_CHAT_ID = int((admin_chat_id_env or "0").split(',')[0])
except ValueError:
    ADMIN_CHAT_ID = 0

if not API_TOKEN:
    raise RuntimeError("API_TOKEN is not set")
if not ADMIN_CHAT_ID:
    raise RuntimeError("ADMIN_CHAT_ID is not set")

bot: Bot | None = None
dp = Dispatcher()
router = Router()
dp.include_router(router)

# --- СЕБЕСТОИМОСТЬ ЗА ЕДИНИЦУ ---
COFFEE_PRICE_PER_G = 1.49
DRY_MILK_PRICE_PER_G = 0.68
CHOCOLATE_PRICE_PER_G = 0.56
RAF_MIX_PRICE_PER_G = 0.61
WATER_PRICE_PER_BOTTLE = 330.0
CUP_PRICE_PER_PACK = 165.0
LID_PRICE_PER_PACK = 80.0
SUGAR_PRICE_PER_G = 0.17
STIR_PRICE_PER_PACK = 190.0
SYRUP_PRICE_PER_BOTTLE = 300.0
NAPKINS_PRICE_PER_PACK = 30.0
WET_WIPES_PRICE_PER_PACK = 200.0
HOLDER_DBL_PRICE_PER_PACK = 750.0

BASE_DIR = Path(__file__).resolve().parent
PHOTOS_DIR = BASE_DIR / "photos"
PHOTOS_DIR.mkdir(parents=True, exist_ok=True)


def calc_supply_costs(supplies_dict: Dict[str, Any]) -> Dict[str, float]:
    # ожидания по единицам ввода:
    # кофе, сухое молоко, шоколад, раф смесь, сахар — граммы
    # вода — баллоны
    # стаканы, крышки, размешиватели, салфетки (сухие/влажные), держатели двойные — упаковка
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


from aiogram.types.error_event import ErrorEvent
from aiogram.exceptions import TelegramRetryAfter


@router.error()
async def global_error_handler(event: ErrorEvent):
    exc = event.exception
    # лимит Telegram (слишком часто шлём сообщения/фото)
    if isinstance(exc, TelegramRetryAfter):
        logging.warning(f"TelegramRetryAfter: {exc.retry_after} sec")
        return

    logging.exception("Unhandled error in handler", exc_info=exc)

    # если есть message, можно уведомить пользователя
    if event.update and getattr(event.update, "message", None):
        await event.update.message.answer(
            "❌ Произошла непредвиденная ошибка, попробуй ещё раз или /start"
        )


# Переменная bot используется только для отправки файлов и сохраняется из
# верхнего уровня. Не обнуляем её, иначе handlers будут получать None.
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
    "Кофе",
    "Сухое молоко",
    "Шоколад",
    "Раф смесь",
    "Крышки",
    "Стаканы",
    "Размешиватели",
    "Сахар",
    "Вода",
    "Салфетки",
    "Влажные салфетки",
    "Держатели двойные",
    "Сиропы",
]

SUPPLIES_UNITS: Dict[str, str] = {
    "Кофе": "граммы",
    "Сухое молоко": "граммы",
    "Шоколад": "граммы",
    "Раф смесь": "граммы",
    "Сахар": "граммы",
    "Вода": "баллоны",
    "Стаканы": "упаковки",
    "Крышки": "упаковки",
    "Размешиватели": "упаковки",
    "Салфетки": "упаковки",
    "Влажные салфетки": "упаковки",
    "Держатели двойные": "упаковки",
    "Сиропы": "бутылки",
}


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


def get_cleanliness_keyboard(report_id: int) -> InlineKeyboardMarkup:
    # Inline-кнопки с привязкой к report_id
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="⭐⭐⭐⭐⭐ Отлично", callback_data=f"rate:{report_id}:5"),
                InlineKeyboardButton(text="⭐⭐⭐⭐ Хорошо", callback_data=f"rate:{report_id}:4"),
                InlineKeyboardButton(text="⭐⭐⭐ Удовлетворительно", callback_data=f"rate:{report_id}:3"),
            ],
            [
                InlineKeyboardButton(text="Отмена", callback_data=f"rate:{report_id}:0"),
            ],
        ]
    )


# --- СТАРТ ---


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    print(f"CMD_START from {message.from_user.id}")
    await state.clear()

    kb = get_locations_keyboard()
    await message.answer(
        "Привет! Выбери локацию, на которой ты сейчас обслуживаешься:",
        reply_markup=kb,
    )


# --- ВЫБОР ЛОКАЦИИ ---


@router.message(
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

    # сохраняем location в state (важно для последовательности)
    await state.update_data(user_id=user_id, location=location_name)
    print(f"🟡 user_id сохранён в state: {user_id}, location: {location_name}")

    await message.answer(
        f"Локация выбрана: {location_name}\nСейчас сделаем фото-отчёт ДО обслуживания.",
        reply_markup=ReplyKeyboardRemove(),
    )

    await message.answer("Шаг 1/2. Загрузите фото точки ДО обслуживания.")
    await state.set_state(BeforePhotos.point)


# --- ФОТО ДО: ОБЩИЙ ВИД ---
@router.message(BeforePhotos.point, F.photo)
async def before_point_photo(message: Message, state: FSMContext):
    photo_id = message.photo[-1].file_id
    data = await state.get_data()
    location = data.get("location") or user_location.get(
        message.from_user.id, "unknown"
    )

    await state.update_data(
        point_photo=photo_id,
        point_photo_path=(
            await save_photo_locally(bot, photo_id, "before_point", location)
        ) if bot else None,
    )

    await message.answer(
        "✅ Принял общий вид локации ДО.\nШаг 2/2. Загрузите фото ВНУТРИ кофемашины ДО обслуживания."
    )
    await state.set_state(BeforePhotos.machine_inside)


@router.message(BeforePhotos.point)
async def before_point_photo_wrong(message: Message):
    await message.answer(
        "Пожалуйста, отправьте фото общего вида локации ДО обслуживания."
    )


# --- ФОТО ДО: ВНУТРИ КОФЕМАШИНЫ ---
@router.message(BeforePhotos.machine_inside, F.photo)
async def before_machine_inside_photo(message: Message, state: FSMContext):
    photo_id = message.photo[-1].file_id
    data = await state.get_data()
    location = data.get("location") or user_location.get(
        message.from_user.id, "unknown"
    )

    await state.update_data(
        machine_inside_photo=photo_id,
        machine_inside_photo_path=(
            await save_photo_locally(bot, photo_id, "before_inside", location)
        ) if bot else None,
    )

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


@router.message(BeforePhotos.machine_inside)
async def before_machine_inside_photo_wrong(message: Message):
    await message.answer(
        "Пожалуйста, отправьте фото ВНУТРИ кофемашины ДО обслуживания."
    )


# ========== ФОТО ПОСЛЕ ОБСЛУЖИВАНИЯ ==========


# --- ФОТО ПОСЛЕ: ОБЩИЙ ВИД ---
@router.message(AfterPhotos.point, F.photo)
async def after_point_photo(message: Message, state: FSMContext):
    # Берём это фото как основное фото отчёта (file_id / unique_id)
    tg_photo = message.photo[-1]
    photo_id = tg_photo.file_id
    photo_unique_id = tg_photo.file_unique_id

    data = await state.get_data()
    location = data.get("location") or user_location.get(
        message.from_user.id, "unknown"
    )

    await state.update_data(
        point_photo_after=photo_id,
        point_photo_after_path=(
            await save_photo_locally(bot, photo_id, "after_point", location)
        ) if bot else None,
        main_photo_file_id=photo_id,
        main_photo_unique_id=photo_unique_id,
    )

    await message.answer(
        "✅ Принял общий вид локации ПОСЛЕ.\n"
        "Шаг 2/2. Загрузите фото ВНУТРИ кофемашины ПОСЛЕ обслуживания."
    )
    await state.set_state(AfterPhotos.machine_inside)


@router.message(AfterPhotos.point)
async def after_point_photo_wrong(message: Message):
    await message.answer("Отправьте общий вид локации ПОСЛЕ обслуживания.")


# --- ФОТО ПОСЛЕ: ВНУТРИ КОФЕМАШИНЫ ---
@router.message(AfterPhotos.machine_inside, F.photo)
async def after_machine_inside_photo(message: Message, state: FSMContext):
    photo_id = message.photo[-1].file_id
    data = await state.get_data()
    location = data.get("location") or user_location.get(
        message.from_user.id, "unknown"
    )

    await state.update_data(
        machine_inside_photo_after=photo_id,
        machine_inside_photo_after_path=(
            await save_photo_locally(bot, photo_id, "after_inside", location)
        ) if bot else None,
    )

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

    # время и длительность
    start_time = data.get("start_clean_time")
    if start_time:
        start_dt = datetime.strptime(start_time, "%d.%m.%Y %H:%M:%S")
        duration_min = int((datetime.now() - start_dt).total_seconds() // 60)
        duration_text = f"{duration_min} мин" if duration_min >= 0 else "—"
    else:
        duration_text = "—"

    # прикидка затрат
    raw = {item["item"].lower(): item["qty"] for item in supplies}
    all_items = [
        "кофе", "сухое молоко", "шоколад", "раф смесь", "крышки", "стаканы",
        "размешиватели", "сахар", "вода", "салфетки", "влажные салфетки",
        "держатели двойные", "сиропы",
    ]
    suppliesdict = {name: float(raw.get(name, 0) or 0) for name in all_items}
    costs = calc_supply_costs(suppliesdict)
    total_cost = float(costs.get("всего", 0) or 0)

    keyboard = get_fill_finish_keyboard()

    await message.answer(
        "✅ Принял фото ВНУТРИ кофемашины ПОСЛЕ.\n"
        "✅ Фото-отчёт ПОСЛЕ завершён!\n\n"
        f"📍 Локация: {location_text}\n"
        f"🕐 Время начала: {start_time or '—'}\n"
        f"⏳ Длительность: {duration_text}\n"
        f"💰 Затраты: {total_cost:.2f} ₽\n\n"
        f"📦 Расходники:\n{supplies_text}\n\n"
        "⬇️ Проверь данные и нажми кнопку, чтобы отправить отчёт.",
        reply_markup=keyboard,
    )

    await state.set_state(FinalReport.confirmation)


@router.message(AfterPhotos.machine_inside)
async def after_machine_inside_photo_wrong(message: Message):
    await message.answer(
        "Пожалуйста, отправьте фото ВНУТРИ кофемашины ПОСЛЕ обслуживания."
    )


# --- ОБСЛУЖИВАНИЕ: КНОПКА "НАЧАТЬ ОБСЛУЖИВАНИЕ" ---


@router.message(ServiceProcess.waiting_start, F.text == "Начать обслуживание")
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


@router.message(ServiceProcess.waiting_start)
async def start_service_wrong(message: Message):
    await message.answer("Нажми, пожалуйста, на кнопку «Начать обслуживание».")


# --- ОБСЛУЖИВАНИЕ: ПРОМЫВКА ("ЗАПУЩЕНО") ---


@router.message(ServiceProcess.washing, F.text == "Запущено")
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


@router.message(ServiceProcess.washing)
async def washing_wrong(message: Message):
    await message.answer("Когда запустишь промывку, нажми кнопку «Запущено».")


# --- ОБСЛУЖИВАНИЕ: ЗАВЕРШЕНИЕ УБОРКИ И ПЕРЕХОД К РАСХОДНИКАМ ---


@router.message(ServiceProcess.cleaning, F.text == "Завершить уборку на локации")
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


@router.message(ServiceProcess.cleaning)
async def cleaning_wrong(message: Message):
    await message.answer(
        "Нажми кнопку «Завершить уборку на локации» только после фактического завершения уборки."
    )


# --- РАСХОДНИКИ: НАЖАТИЕ КНОПКИ "ЗАПОЛНИТЬ..." ---


@router.message(SuppliesFill.waiting_button, F.text == "Заполнить расходники и ингредиенты")
async def supplies_start(message: Message, state: FSMContext):
    await message.answer(
        "Сначала используй расходные материалы и ингредиенты из остатков на локации.\n"
        "Затем выбери, что ты заполняешь:",
        reply_markup=get_supplies_keyboard(),
    )

    # Инициализируем список введённых расходников в состоянии
    await state.update_data(supplies=[])
    await state.set_state(SuppliesFill.choosing_item)


@router.message(SuppliesFill.waiting_button)
async def supplies_start_wrong(message: Message):
    await message.answer(
        "Нажми, пожалуйста, кнопку «Заполнить расходники и ингредиенты»."
    )


# --- РАСХОДНИКИ: ВЫБОР ПОЗИЦИИ ---


@router.message(SuppliesFill.choosing_item, F.text.in_(SUPPLIES_ITEMS))
async def supplies_choose_item(message: Message, state: FSMContext):
    item_name = message.text
    await state.update_data(current_item=item_name)

    unit = SUPPLIES_UNITS.get(item_name, "шт.")
    await message.answer(
        f"Укажи количество для «{item_name}» в {unit} (число).",
        reply_markup=ReplyKeyboardRemove(),
    )

    await state.set_state(SuppliesFill.entering_quantity)


@router.message(SuppliesFill.choosing_item)
async def supplies_choose_item_wrong(message: Message):
    await message.answer("Пожалуйста, выбери расходник из списка кнопок.")


# --- РАСХОДНИКИ: ВВОД КОЛИЧЕСТВА ---


@router.message(SuppliesFill.entering_quantity)
async def supplies_enter_quantity(message: Message, state: FSMContext):
    text = message.text.replace(",", ".").strip()
    try:
        qty = float(text)
    except ValueError:
        await message.answer(
            "❌ Неверный формат. Введи число (например: 1000 или 500.5)"
        )
        return

    if qty < 0:
        await message.answer("❌ Количество не может быть отрицательным. Введи число ≥ 0.")
        return

    data = await state.get_data()
    item_name = data.get("current_item")

    await state.update_data(
        pending_item=item_name,
        pending_qty=qty,
    )

    await message.answer(
        f"📝 Вы ввели:\n"
        f"{item_name}: {qty}\n\n"
        f"Подтвердить или изменить?",
        reply_markup=get_confirm_cancel_keyboard(),
    )
    await state.set_state(SuppliesFill.confirm_quantity)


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


@router.message(SuppliesFill.confirm_quantity, F.text == "✅ Подтвердить")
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


@router.message(SuppliesFill.confirm_quantity, F.text == "❌ Отмена")
async def cancel_quantity(message: Message, state: FSMContext):
    await state.update_data(pending_item=None, pending_qty=None)

    await message.answer(
        "🔄 Отмено́. Выбери ингредиент заново или заверши заполнение:",
        reply_markup=get_supplies_keyboard(),
    )
    await state.set_state(SuppliesFill.choosing_item)


# --- РАСХОДНИКИ: РЕШЕНИЕ — ЕЩЁ ИЛИ ЗАВЕРШИТЬ ---


@router.message(SuppliesFill.after_item, F.text == "Заполнить ещё")
async def supplies_fill_more(message: Message, state: FSMContext):
    await message.answer(
        "Выбери следующий расходник:",
        reply_markup=get_supplies_keyboard(),
    )
    await state.set_state(SuppliesFill.choosing_item)


@router.message(SuppliesFill.after_item, F.text == "⬅ Назад")
async def supplies_back(message: Message, state: FSMContext):
    await message.answer(
        "Возврат к списку расходников. Выбери позицию для корректировки или добавь новую:",
        reply_markup=get_supplies_keyboard(),
    )
    await state.set_state(SuppliesFill.choosing_item)


@router.message(SuppliesFill.after_item, F.text == "Завершить заполнение")
async def supplies_finish(message: Message, state: FSMContext):
    data = await state.get_data()
    supplies: List[Dict[str, Any]] = data.get("supplies", [])
    location_text = user_location.get(message.from_user.id, "неизвестная локация")

    if not supplies:
        await message.answer(
            "Расходники не были введены.\n"
            "Добавь хотя бы одну позицию или нажми «❌ Отмена» для выхода.",
            reply_markup=get_supplies_keyboard(),
        )
        await state.set_state(SuppliesFill.choosing_item)
        return

    lines = [f"Локация: {location_text}", "Введённые расходники:"]
    for s in supplies:
        lines.append(f"- {s['item']}: {s['qty']}")
    text = "\n".join(lines)

    await message.answer(
        text
        + "\n\n✅ Заполнение завершено!\nТеперь сделаем фото-отчёт ПОСЛЕ обслуживания.",
        reply_markup=ReplyKeyboardRemove(),
    )
    await state.update_data(location=location_text, supplies=supplies)

    await message.answer("📸 Шаг 1/2 ПОСЛЕ. Загрузите фото точки ПОСЛЕ обслуживания.")
    await state.set_state(AfterPhotos.point)


@router.message(AfterPhotos.point)
async def after_point_photo_wrong(message: Message):
    await message.answer("Отправьте общий вид локации ПОСЛЕ.")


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


@router.callback_query(F.data == "confirmreport")
async def save_report(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    required_photos = [
        "point_photo",
        "point_photo_after",
        "machine_inside_photo",
        "machine_inside_photo_after",
    ]
    missing = [k for k in required_photos if not data.get(k)]
    if missing:
        await callback.answer(
            "❌ Не все фото сохранены. Попробуй пройти сценарий заново (/start).",
            show_alert=True,
        )
        logging.error(f"Missing photos in report: {missing}")
        return
    try:
        end_clean_time = datetime.now().strftime("%d.%m.%Y %H:%M:%S")
        data["end_clean_time"] = end_clean_time
        user_id = callback.from_user.id

        # Сохраняем и получаем report_id
        report_id = await save_to_database(data, callback.bot, ADMIN_CHAT_ID, user_id)
        if not report_id:
            await callback.answer("❌ Ошибка при сохранении отчёта", show_alert=True)
            return

        # Отправляем админу сообщение с inline-кнопками оценки
        supplies_list = data.get("supplies", [])
        supplies_text = "\n".join([f"  • {item['item']}: {item['qty']}" for item in supplies_list])
        message_text = (
            f"📋 <b>Новый отчёт для оценки чистоты:</b>\n\n"
            f"📍 <b>Локация:</b> {data.get('location','')}\n"
            f"🕐 <b>Время:</b> {datetime.now().strftime('%d.%m.%Y %H:%M')}\n\n"
            f"📦 <b>Расходники:</b>\n{supplies_text}\n\n"
            f"⭐ Оцени чистоту после обслуживания (отправь оценку нажатием кнопки):"
        )
        await callback.bot.send_message(ADMIN_CHAT_ID, message_text, reply_markup=get_cleanliness_keyboard(report_id))

        await callback.message.edit_text(f"✅ Отчёт успешно сохранен!\n📍 {data.get('location','')}\n⏳ Ожидаем оценку чистоты от администратора...")
        await state.clear()
        await callback.answer("✅ Отчёт отправлен!")
    except Exception as e:
        logging.exception("Ошибка в save_report", exc_info=e)
        await callback.answer(f"❌ Ошибка: {e}", show_alert=True)


@router.message(Command("last_report"))
async def cmd_last_report(message: Message):
    from database import SessionLocal, CleaningReport

    user_id = message.from_user.id
    db = SessionLocal()
    try:
        # последний отчёт этого пользователя по id
        report = (
            db.query(CleaningReport)
            .filter(CleaningReport.user_id == user_id)
            .order_by(CleaningReport.id.desc())
            .first()
        )
        if not report:
            await message.answer("У тебя пока нет сохранённых отчётов.")
            return

        supplies = report.supplies or []
        supplies_lines = [f" • {item['item']}: {item['qty']}" for item in supplies]
        supplies_text = "\n".join(supplies_lines) if supplies_lines else " (не указаны)"

        text = (
            f"📋 Твой последний отчёт #{report.id}:\n\n"
            f"📍 Локация: {report.location}\n"
            f"⏱ Время: {report.start_time} - {report.end_time}\n"
            f"💰 Затраты: {report.total_cost:.2f} ₽\n"
            f"⭐ Оценка чистоты: {report.cleanliness_rating or 'ещё нет'}\n\n"
            f"📦 Расходники:\n{supplies_text}"
        )
        await message.answer(text, parse_mode=None)
    except Exception as e:
        logging.exception("Ошибка в /last_report", exc_info=e)
        await message.answer("❌ Не удалось получить последний отчёт. Попробуй позже.")
    finally:
        db.close()


@router.callback_query(F.data.startswith("rate:"))
async def handle_rating(callback: CallbackQuery):
    try:
        parts = callback.data.split(":")
        if len(parts) != 3:
            await callback.answer("Неверные данные", show_alert=True)
            return
        report_id = int(parts[1])
        score = int(parts[2])
        if score == 0:
            await callback.answer("Оценка отменена")
            await callback.message.edit_text("Оценка отменена администратором.")
            return

        rating_map = {5: "⭐⭐⭐⭐⭐ Отлично", 4: "⭐⭐⭐⭐ Хорошо", 3: "⭐⭐⭐ Удовлетворительно"}
        rating_text = rating_map.get(score, f"{score} звёзд")

        # Сохраняем в БД
        from database import set_cleanliness_rating, SessionLocal, CleaningReport

        ok = set_cleanliness_rating(report_id, rating_text)
        if not ok:
            await callback.answer("Ошибка сохранения оценки", show_alert=True)
            return

        # уведомляем админа и пользователя-отчёта
        await callback.answer("Оценка сохранена")
        await callback.message.edit_text(f"Отчёт #{report_id} оценён: {rating_text}")

        db = SessionLocal()
        try:
            report = db.query(CleaningReport).filter(CleaningReport.id == report_id).first()
            if report and report.user_id:
                try:
                    await callback.bot.send_message(report.user_id, f"📣 Ваш отчёт #{report_id} оценён: {rating_text}")
                except Exception:
                    pass
        finally:
            db.close()
    except Exception as e:
        logging.exception("Ошибка в обработке оценки", exc_info=e)
        await callback.answer("Ошибка при обработке оценки", show_alert=True)


@router.message(F.text == "❌ Отмена")
async def global_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Сессия отменена. /start", reply_markup=ReplyKeyboardRemove())


@router.message()
async def debug_any(message: Message):
    print(f"DEBUG ANY: {message.text} from {message.from_user.id}")
    await message.answer("DEBUG: я получил твое сообщение")


# ===== СОХРАНЕНИЕ В БД (возвращаем report_id) =====
async def save_to_database(data: Dict[str, Any], bot: Bot, admin_chat_id: int, user_id: int):
    from database import save_cleaning_report

    locationtext = data.get("location") or ""
    startcleantime = data.get("start_clean_time")
    endcleantime = data.get("end_clean_time")
    supplies = data.get("supplies") or []

    raw = {item["item"].lower(): item["qty"] for item in supplies}
    all_items = [
        "кофе","сухое молоко","шоколад","раф смесь","крышки","стаканы",
        "размешиватели","сахар","вода","салфетки","влажные салфетки",
        "держатели двойные","сиропы",
    ]
    suppliesdict = {name: float(raw.get(name, 0) or 0) for name in all_items}
    costs = calc_supply_costs(suppliesdict)
    totalcost = float(costs.get("всего", 0) or 0)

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
        # Основное фото отчёта из Telegram
        "photo_file_id": data.get("main_photo_file_id"),
        "photo_unique_id": data.get("main_photo_unique_id"),
    }

    report_id = save_cleaning_report(savedata)
    if report_id:
        message_text = (
            f"✅ <b>Новый отчет #{report_id} сохранен!</b>\n"
            f"📍 Локация: {locationtext}\n"
            f"⏱ Время: {startcleantime} - {endcleantime}\n"
            f"💰 Затраты: {totalcost:.2f} ₽\n"
        )
        await bot.send_message(admin_chat_id, message_text)
        return report_id
    else:
        await bot.send_message(admin_chat_id, "❌ Ошибка сохранения отчета в БД")
        return None


async def init_bot(external_bot: Bot):
    global bot
    bot = external_bot
