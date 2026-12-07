import asyncio
import html
import math
import os
import re
import sys
import time
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

import aiohttp
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from dotenv import load_dotenv


# Настройки загружаются из файла .env рядом с этим файлом.
load_dotenv(Path(__file__).with_name(".env"))

BOT_TOKEN = os.getenv("BOT_TOKEN")
REEF_API_KEY = os.getenv("REEF_API_KEY")
ADMIN_USER_ID_TEXT = os.getenv("ADMIN_USER_ID")

if not BOT_TOKEN:
    raise RuntimeError("В .env не задан BOT_TOKEN.")
if not REEF_API_KEY:
    raise RuntimeError("В .env не задан REEF_API_KEY.")
if not ADMIN_USER_ID_TEXT or not ADMIN_USER_ID_TEXT.isdigit():
    raise RuntimeError("В .env не задан корректный ADMIN_USER_ID.")

ADMIN_USER_ID = int(ADMIN_USER_ID_TEXT)

API_BASE = "https://api.reefapi.com"
DROM_SEARCH_URL = f"{API_BASE}/drom/v1/search"
DROM_MODELS_URL = f"{API_BASE}/drom/v1/models"
CREDITS_URL = f"{API_BASE}/account/v1/credits"

# Лимиты на пользователя для запросов к платным Drom endpoint.
# Счётчики хранятся в памяти и сбрасываются после перезапуска бота.
API_CALLS_PER_USER_PER_DAY = 8
API_COOLDOWN_SECONDS = 3
api_usage: dict[int, tuple[str, int]] = {}
api_last_call: dict[int, float] = {}
api_usage_lock = asyncio.Lock()

# Загруженные модели кешируются до перезапуска бота.
models_cache: dict[str, list[dict[str, str]]] = {}

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())


# ---------- Состояния ----------

class MarginStates(StatesGroup):
    editing = State()


class SearchStates(StatesGroup):
    make = State()
    model = State()
    region = State()
    max_price = State()


# ---------- Марки и города ----------

MAKES = [
    ("Toyota", "toyota"),
    ("Honda", "honda"),
    ("Nissan", "nissan"),
    ("Mazda", "mazda"),
    ("Mitsubishi", "mitsubishi"),
    ("Subaru", "subaru"),
    ("Lexus", "lexus"),
    ("BMW", "bmw"),
    ("Mercedes-Benz", "mercedes-benz"),
    ("Audi", "audi"),
    ("Volkswagen", "volkswagen"),
    ("Skoda", "skoda"),
    ("Hyundai", "hyundai"),
    ("Kia", "kia"),
    ("Geely", "geely"),
    ("Chery", "chery"),
    ("Haval", "haval"),
    ("Exeed", "exeed"),
    ("Lada", "lada"),
    ("UAZ", "uaz"),
    ("Renault", "renault"),
    ("Peugeot", "peugeot"),
    ("Citroen", "citroen"),
    ("Ford", "ford"),
    ("Chevrolet", "chevrolet"),
    ("Volvo", "volvo"),
    ("Porsche", "porsche"),
    ("Land Rover", "land-rover"),
    ("Jeep", "jeep"),
    ("Suzuki", "suzuki"),
]

MAKES_PER_PAGE = 6
MODELS_PER_PAGE = 8

REGIONS = [
    ("Москва", "moscow"),
    ("Санкт-Петербург", "sankt-peterburg"),
    ("Новосибирск", "novosibirsk"),
    ("Екатеринбург", "ekaterinburg"),
    ("Краснодар", "krasnodar"),
    ("Казань", "kazan"),
    ("Вся Россия", ""),
]

REGION_ALIASES = {
    "москва": "moscow",
    "москве": "moscow",
    "москву": "moscow",
    "санкт петербург": "sankt-peterburg",
    "санкт-петербург": "sankt-peterburg",
    "питер": "sankt-peterburg",
    "спб": "sankt-peterburg",
    "новосибирск": "novosibirsk",
    "новосибирске": "novosibirsk",
    "екатеринбург": "ekaterinburg",
    "екатеринбурге": "ekaterinburg",
    "краснодар": "krasnodar",
    "краснодаре": "krasnodar",
    "казань": "kazan",
    "казани": "kazan",
    "вся россия": "",
    "россия": "",
    "вся": "",
    "-": "",
}

MAKE_ALIASES = {
    "тойота": "toyota",
    "хонда": "honda",
    "ниссан": "nissan",
    "мазда": "mazda",
    "мицубиси": "mitsubishi",
    "субару": "subaru",
    "лексус": "lexus",
    "бмв": "bmw",
    "мерседес": "mercedes-benz",
    "мерседес-бенц": "mercedes-benz",
    "ауди": "audi",
    "фольксваген": "volkswagen",
    "шкода": "skoda",
    "хендай": "hyundai",
    "хундай": "hyundai",
    "киа": "kia",
    "джили": "geely",
    "черри": "chery",
    "чери": "chery",
    "хавал": "haval",
    "эксид": "exeed",
    "лада": "lada",
    "ваз": "lada",
    "уаз": "uaz",
    "рено": "renault",
    "пежо": "peugeot",
    "ситроен": "citroen",
    "форд": "ford",
    "шевроле": "chevrolet",
    "вольво": "volvo",
    "порше": "porsche",
    "ленд ровер": "land-rover",
    "джип": "jeep",
    "сузуки": "suzuki",
}


# ---------- Поля калькулятора ----------

MARGIN_FIELDS = {
    "purchase": ("🚗 Покупка автомобиля", "₽"),
    "sale": ("💵 Планируемая цена продажи", "₽"),
    "customs": ("🏛 Таможня", "₽"),
    "delivery": ("🚚 Доставка", "₽"),
    "repair": ("🔧 Ремонт и подготовка", "₽"),
    "other": ("📦 Прочие расходы", "₽"),
    "commission_pct": ("🤝 Комиссия", "%"),
    "tax_pct": ("🧾 Налог", "%"),
    "target_margin_pct": ("🎯 Целевая маржа", "%"),
}


# ---------- Клавиатуры ----------

def main_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🧮 Калькулятор сделки",
                    callback_data="menu:margin",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🚘 Поиск автомобилей Drom",
                    callback_data="menu:search",
                )
            ],
            [
                InlineKeyboardButton(
                    text="💳 Баланс ReefAPI",
                    callback_data="menu:credits",
                ),
                InlineKeyboardButton(
                    text="📘 Инструкция",
                    callback_data="menu:help",
                ),
            ],
        ]
    )


def cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✖️ Отмена",
                    callback_data="dialog:cancel",
                )
            ]
        ]
    )


def margin_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🚗 Покупка",
                    callback_data="calc:field:purchase",
                ),
                InlineKeyboardButton(
                    text="💵 Продажа",
                    callback_data="calc:field:sale",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🏛 Таможня",
                    callback_data="calc:field:customs",
                ),
                InlineKeyboardButton(
                    text="🚚 Доставка",
                    callback_data="calc:field:delivery",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🔧 Ремонт",
                    callback_data="calc:field:repair",
                ),
                InlineKeyboardButton(
                    text="📦 Прочие расходы",
                    callback_data="calc:field:other",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🤝 Комиссия %",
                    callback_data="calc:field:commission_pct",
                ),
                InlineKeyboardButton(
                    text="🧾 Налог %",
                    callback_data="calc:field:tax_pct",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🎯 Целевая маржа %",
                    callback_data="calc:field:target_margin_pct",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🧮 Рассчитать",
                    callback_data="calc:calculate",
                ),
                InlineKeyboardButton(
                    text="🧹 Очистить",
                    callback_data="calc:reset",
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🏠 Главное меню",
                    callback_data="menu:home",
                )
            ],
        ]
    )


def margin_result_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✏️ Изменить значения",
                    callback_data="calc:open",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔄 Новый расчёт",
                    callback_data="menu:margin",
                ),
                InlineKeyboardButton(
                    text="🏠 Главное меню",
                    callback_data="menu:home",
                ),
            ],
        ]
    )


def make_keyboard(page: int = 0) -> InlineKeyboardMarkup:
    start = page * MAKES_PER_PAGE
    items = MAKES[start:start + MAKES_PER_PAGE]
    rows = []

    for index in range(0, len(items), 2):
        rows.append(
            [
                InlineKeyboardButton(
                    text=name,
                    callback_data=f"make:{slug}",
                )
                for name, slug in items[index:index + 2]
            ]
        )

    navigation = []
    if page > 0:
        navigation.append(
            InlineKeyboardButton(
                text="⬅️ Назад",
                callback_data=f"makepage:{page - 1}",
            )
        )
    if start + MAKES_PER_PAGE < len(MAKES):
        navigation.append(
            InlineKeyboardButton(
                text="Далее ➡️",
                callback_data=f"makepage:{page + 1}",
            )
        )
    if navigation:
        rows.append(navigation)

    rows.extend(
        [
            [
                InlineKeyboardButton(
                    text="✍️ Ввести марку вручную",
                    callback_data="make:manual",
                )
            ],
            [
                InlineKeyboardButton(
                    text="✖️ Отмена",
                    callback_data="dialog:cancel",
                )
            ],
        ]
    )

    return InlineKeyboardMarkup(inline_keyboard=rows)


def model_keyboard(
    models: list[dict[str, str]],
    page: int = 0,
) -> InlineKeyboardMarkup:
    start = page * MODELS_PER_PAGE
    page_models = models[start:start + MODELS_PER_PAGE]
    rows = []

    for index, item in enumerate(page_models, start=start):
        rows.append(
            [
                InlineKeyboardButton(
                    text=item["name"][:60],
                    callback_data=f"modelchoose:{index}",
                )
            ]
        )

    navigation = []
    if page > 0:
        navigation.append(
            InlineKeyboardButton(
                text="⬅️ Назад",
                callback_data=f"modelpage:{page - 1}",
            )
        )
    if start + MODELS_PER_PAGE < len(models):
        navigation.append(
            InlineKeyboardButton(
                text="Далее ➡️",
                callback_data=f"modelpage:{page + 1}",
            )
        )
    if navigation:
        rows.append(navigation)

    rows.extend(
        [
            [
                InlineKeyboardButton(
                    text="✍️ Ввести модель вручную",
                    callback_data="model:manual",
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ Сменить марку",
                    callback_data="menu:search",
                )
            ],
            [
                InlineKeyboardButton(
                    text="✖️ Отмена",
                    callback_data="dialog:cancel",
                )
            ],
        ]
    )

    return InlineKeyboardMarkup(inline_keyboard=rows)


def region_keyboard() -> InlineKeyboardMarkup:
    rows = []

    for index in range(0, len(REGIONS), 2):
        rows.append(
            [
                InlineKeyboardButton(
                    text=name,
                    callback_data=f"region:{slug}",
                )
                for name, slug in REGIONS[index:index + 2]
            ]
        )

    rows.extend(
        [
            [
                InlineKeyboardButton(
                    text="✍️ Ввести другой город",
                    callback_data="region:manual",
                )
            ],
            [
                InlineKeyboardButton(
                    text="✖️ Отмена",
                    callback_data="dialog:cancel",
                )
            ],
        ]
    )

    return InlineKeyboardMarkup(inline_keyboard=rows)


def model_candidates_keyboard(
    candidates: list[dict[str, str]],
) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                text=item["name"][:60],
                callback_data=f"modelcandidate:{index}",
            )
        ]
        for index, item in enumerate(candidates[:5])
    ]

    rows.extend(
        [
            [
                InlineKeyboardButton(
                    text="✍️ Ввести название ещё раз",
                    callback_data="model:manual",
                )
            ],
            [
                InlineKeyboardButton(
                    text="✖️ Отмена",
                    callback_data="dialog:cancel",
                )
            ],
        ]
    )

    return InlineKeyboardMarkup(inline_keyboard=rows)


# ---------- Общие функции ----------

def valid_slug(value: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9-]+", value.lower()))


def parse_number(text: str) -> float | None:
    cleaned = (
        (text or "")
        .strip()
        .replace(" ", "")
        .replace("\u00a0", "")
        .replace(",", ".")
        .replace("₽", "")
        .replace("руб.", "")
        .replace("руб", "")
        .replace("%", "")
    )

    if not cleaned:
        return None

    try:
        number = float(cleaned)
    except ValueError:
        return None

    if not math.isfinite(number) or number < 0:
        return None

    return number


def format_rub(value: object) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "не указано"

    if not math.isfinite(number):
        return "не указано"

    text = f"{number:,.2f}".replace(",", " ").replace(".", ",")
    if text.endswith(",00"):
        text = text[:-3]

    return f"{text} ₽"


def format_percent(value: float) -> str:
    return f"{value:.2f}".replace(".", ",") + "%"


def normalize_text(value: str) -> str:
    return re.sub(
        r"[^a-zа-я0-9]+",
        "",
        value.lower().replace("ё", "е"),
    )


def transliterate(value: str) -> str:
    table = {
        "а": "a", "б": "b", "в": "v", "г": "g", "д": "d",
        "е": "e", "ж": "zh", "з": "z", "и": "i", "й": "y",
        "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
        "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
        "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh",
        "щ": "shch", "ъ": "", "ы": "y", "ь": "", "э": "e",
        "ю": "yu", "я": "ya",
    }
    value = value.lower().replace("ё", "е")
    return "".join(table.get(char, char) for char in value)


def normalize_model_query(value: str) -> str:
    compact = normalize_text(value)

    aliases = {
        "камри": "camry",
        "королла": "corolla",
        "рав4": "rav4",
        "рав": "rav4",
        "крузак": "landcruiser",
        "ландкрузер": "landcruiser",
        "лендкрузер": "landcruiser",
        "хайлендер": "highlander",
        "короллакросс": "corollacross",
        "срв": "crv",
        "црв": "crv",
        "аккорд": "accord",
        "сивик": "civic",
        "кашкай": "qashqai",
        "хтрейл": "xtrail",
        "икстрейл": "xtrail",
        "джук": "juke",
        "патрол": "patrol",
        "альмера": "almera",
        "веста": "vesta",
        "гранта": "granta",
        "ларгус": "largus",
        "нива": "niva",
        "приора": "priora",
        "солярис": "solaris",
        "рио": "rio",
        "поло": "polo",
        "тигуан": "tiguan",
        "туарег": "touareg",
        "октавия": "octavia",
        "рапид": "rapid",
        "кодиак": "kodiaq",
    }

    if compact in aliases:
        return aliases[compact]

    return re.sub(
        r"[^a-z0-9]+",
        "",
        transliterate(value),
    )


def normalize_region(value: str) -> str | None:
    cleaned = " ".join(
        value.strip().lower().replace("ё", "е").split()
    )

    if cleaned in REGION_ALIASES:
        return REGION_ALIASES[cleaned]

    slug = cleaned.strip("/")
    if valid_slug(slug):
        return slug

    transliterated = transliterate(cleaned)
    transliterated = re.sub(
        r"[^a-z0-9]+",
        "-",
        transliterated,
    ).strip("-")

    if valid_slug(transliterated):
        return transliterated

    return None


async def reserve_api_call(user_id: int) -> str | None:
    now = time.monotonic()
    today = date.today().isoformat()

    async with api_usage_lock:
        previous_day, used = api_usage.get(user_id, (today, 0))

        if previous_day != today:
            used = 0

        if used >= API_CALLS_PER_USER_PER_DAY:
            return (
                f"На сегодня достигнут лимит "
                f"{API_CALLS_PER_USER_PER_DAY} запросов к API. "
                "Попробуй завтра."
            )

        last_call = api_last_call.get(user_id)
        if last_call is not None:
            remaining = API_COOLDOWN_SECONDS - (now - last_call)
            if remaining > 0:
                return (
                    f"Перед следующим запросом подожди "
                    f"{math.ceil(remaining)} сек."
                )

        api_usage[user_id] = (today, used + 1)
        api_last_call[user_id] = now

    return None


async def reef_post(url: str, payload: dict) -> tuple[int, dict]:
    timeout = aiohttp.ClientTimeout(total=35)
    headers = {
        "x-api-key": REEF_API_KEY,
        "accept": "application/json",
        "content-type": "application/json",
    }

    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(
            url,
            headers=headers,
            json=payload,
        ) as response:
            try:
                result = await response.json(content_type=None)
            except (ValueError, aiohttp.ContentTypeError):
                return response.status, {}

            if not isinstance(result, dict):
                return response.status, {}

            return response.status, result


def reef_error_text(status: int, result: dict) -> str:
    error = result.get("error")

    if isinstance(error, dict):
        code = html.escape(str(error.get("code", "UNKNOWN")))
        description = html.escape(
            str(error.get("message", "Запрос не выполнен"))
        )
        return f"Ошибка ReefAPI (HTTP {status}): {code} — {description}"

    return f"ReefAPI вернул ошибку HTTP {status}."


def extract_model_records(data: object) -> list[dict[str, str]]:
    """Извлекает названия и slug моделей из ответа Drom /models."""
    records: list[dict[str, str]] = []
    seen: set[str] = set()

    def walk(value: object) -> None:
        if isinstance(value, list):
            for item in value:
                walk(item)
            return

        if not isinstance(value, dict):
            return

        slug = (
            value.get("slug")
            or value.get("model_slug")
            or value.get("url_slug")
        )
        name = (
            value.get("name")
            or value.get("title")
            or value.get("model_name")
            or value.get("model")
        )

        if isinstance(slug, str) and isinstance(name, str):
            slug = slug.strip().lower()
            name = name.strip()

            if valid_slug(slug) and name and slug not in seen:
                records.append({"slug": slug, "name": name})
                seen.add(slug)

        for child in value.values():
            if isinstance(child, (dict, list)):
                walk(child)

    walk(data)
    return records


def rank_models(
    user_input: str,
    models: list[dict[str, str]],
) -> list[tuple[float, dict[str, str]]]:
    query = normalize_model_query(user_input)
    ranked = []

    for model in models:
        slug = normalize_model_query(model["slug"])
        name = normalize_model_query(model["name"])

        score = max(
            SequenceMatcher(None, query, slug).ratio(),
            SequenceMatcher(None, query, name).ratio(),
        )

        if query == slug or query == name:
            score = 1.0

        ranked.append((score, model))

    return sorted(ranked, key=lambda item: item[0], reverse=True)


async def get_models_for_make(
    make: str,
    user_id: int,
) -> tuple[list[dict[str, str]] | None, str | None]:
    """Возвращает кеш моделей марки или загружает их через ReefAPI."""
    if make in models_cache:
        return models_cache[make], None

    limit_error = await reserve_api_call(user_id)
    if limit_error:
        return None, limit_error

    try:
        status, result = await reef_post(
            DROM_MODELS_URL,
            {"make": make},
        )
    except asyncio.TimeoutError:
        return None, "ReefAPI не ответил вовремя. Попробуй ещё раз."
    except aiohttp.ClientError:
        return None, "Не удалось подключиться к ReefAPI."

    if status != 200 or not result.get("ok"):
        return None, reef_error_text(status, result)

    models = extract_model_records(result.get("data"))

    if not models:
        return None, (
            "Не удалось прочитать список моделей из ответа ReefAPI. "
            "Проверь ответ endpoint models в Playground."
        )

    models_cache[make] = models
    return models, None


# ---------- Экран калькулятора ----------

async def show_margin_form(
    message: Message,
    state: FSMContext,
    notice: str | None = None,
) -> None:
    data = await state.get_data()
    values = data.get("margin_values", {})

    lines = [
        "🧮 <b>Калькулятор сделки</b>",
        "",
        "Нажми категорию, введи сумму или процент. "
        "Значение сохранится в форме.",
        "Поля можно заполнять в любом порядке.",
        "",
        "<b>Текущие данные:</b>",
    ]

    for key, (label, unit) in MARGIN_FIELDS.items():
        value = values.get(key)

        if value is None:
            if key == "target_margin_pct":
                shown = "15% (по умолчанию)"
            elif key in ("purchase", "sale"):
                shown = "⚠️ обязательно заполнить"
            else:
                shown = "не указано, будет 0"
        elif unit == "%":
            shown = format_percent(float(value))
        else:
            shown = format_rub(value)

        lines.append(f"{label}: <b>{shown}</b>")

    lines.extend(
        [
            "",
            "Для расчёта обязательны покупка и продажа.",
            "Неуказанные дополнительные расходы считаются равными 0 ₽.",
            "Комиссия и налог рассчитываются от цены продажи.",
        ]
    )

    if notice:
        lines.extend(["", notice])

    await message.answer(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=margin_keyboard(),
    )


async def show_help(message: Message) -> None:
    await message.answer(
        "📘 <b>Авто-помощник — инструкция</b>\n\n"
        "🚘 <b>Поиск автомобиля</b>\n"
        "1. Нажми «Поиск автомобилей Drom».\n"
        "2. Выбери марку кнопкой.\n"
        "3. Выбери модель кнопкой из каталога Drom. "
        "Если модели нет — введи её вручную по-русски или латиницей.\n"
        "4. Выбери город кнопкой или введи его название.\n"
        "5. Введи максимальную цену.\n\n"
        "Например, для Москвы бот использует slug "
        "<code>moscow</code>. Если указываешь другой город вручную, "
        "его slug может отличаться от простой транслитерации; "
        "при необходимости проверь URL этого города на Drom.\n\n"
        "🧮 <b>Калькулятор</b>\n"
        "Нажми категорию, введи значение, затем нажми «Рассчитать». "
        "Покупка и продажа обязательны; прочие незаполненные поля "
        "считаются нулевыми.\n\n"
        "<code>прибыль = продажа − все затраты</code>\n"
        "<code>маржа = прибыль / продажа × 100%</code>\n"
        "<code>ROI = прибыль / все затраты × 100%</code>\n\n"
        f"На одного пользователя действует лимит "
        f"{API_CALLS_PER_USER_PER_DAY} запросов к платным Drom endpoint "
        "в день. Запрос списка моделей и поиск могут каждый расходовать "
        "кредит ReefAPI.",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


async def start_margin(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(MarginStates.editing)
    await state.update_data(
        margin_values={"target_margin_pct": 15.0},
        awaiting_margin_field=None,
    )
    await show_margin_form(message, state)


async def start_search(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(SearchStates.make)
    await message.answer(
        "🚘 <b>Поиск автомобилей Drom</b>\n\n"
        "<b>Шаг 1 — выбери марку</b>\n"
        "Популярные марки расположены на страницах кнопок. "
        "Если нужной марки нет, нажми «Ввести марку вручную».",
        parse_mode="HTML",
        reply_markup=make_keyboard(0),
    )


async def show_model_page(
    message: Message,
    state: FSMContext,
    page: int,
    edit: bool = False,
) -> None:
    data = await state.get_data()
    make = data.get("make", "")
    models = data.get("model_choices", [])

    if not isinstance(models, list) or not models:
        await message.answer(
            "Список моделей пуст. Попробуй ввести модель вручную."
        )
        return

    page_count = max(1, math.ceil(len(models) / MODELS_PER_PAGE))
    page = max(0, min(page, page_count - 1))

    text = (
        f"🚘 <b>Марка: {html.escape(str(make))}</b>\n\n"
        "<b>Шаг 2 — выбери модель</b>\n"
        "Нажми подходящую модель. Если её нет в списке, "
        "нажми «Ввести модель вручную».\n\n"
        f"Страница {page + 1} из {page_count}"
    )

    keyboard = model_keyboard(models, page)

    if edit:
        await message.edit_text(
            text,
            parse_mode="HTML",
            reply_markup=keyboard,
        )
    else:
        await message.answer(
            text,
            parse_mode="HTML",
            reply_markup=keyboard,
        )


async def show_region_step(
    message: Message,
    state: FSMContext,
    model_slug: str,
    model_name: str,
) -> None:
    await state.update_data(model=model_slug)
    await state.set_state(SearchStates.region)
    await message.answer(
        f"✅ Модель выбрана: <b>{html.escape(model_name)}</b>\n\n"
        "<b>Шаг 3 — выбери город или регион</b>\n"
        "Можно выбрать кнопку или ввести название города сообщением.",
        parse_mode="HTML",
        reply_markup=region_keyboard(),
    )


# ---------- Главное меню ----------

@dp.message(Command("start"))
async def start_command(
    message: Message,
    state: FSMContext,
) -> None:
    await state.clear()
    await message.answer(
        "🚘 <b>Авто-помощник</b>\n\n"
        "Здесь можно найти объявления на Drom или оценить "
        "прибыльность сделки с автомобилем.\n\n"
        "Выбери нужный раздел:",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


@dp.message(Command("help"))
async def help_command(message: Message) -> None:
    await show_help(message)


@dp.message(Command("cancel"))
async def cancel_command(
    message: Message,
    state: FSMContext,
) -> None:
    await state.clear()
    await message.answer(
        "Действие отменено.",
        reply_markup=main_menu_keyboard(),
    )


@dp.callback_query(F.data == "menu:home")
async def menu_home(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await state.clear()
    await callback.answer()

    if isinstance(callback.message, Message):
        await callback.message.answer(
            "🏠 <b>Главное меню</b>",
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )


@dp.callback_query(F.data == "menu:help")
async def menu_help(callback: CallbackQuery) -> None:
    await callback.answer()

    if isinstance(callback.message, Message):
        await show_help(callback.message)


@dp.callback_query(F.data == "menu:margin")
async def menu_margin(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await callback.answer()

    if isinstance(callback.message, Message):
        await start_margin(callback.message, state)


@dp.callback_query(F.data == "menu:search")
async def menu_search(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await callback.answer()

    if isinstance(callback.message, Message):
        await start_search(callback.message, state)


@dp.callback_query(F.data == "menu:credits")
async def menu_credits(callback: CallbackQuery) -> None:
    await callback.answer()

    if isinstance(callback.message, Message):
        await send_credits(callback.message)


@dp.callback_query(F.data == "dialog:cancel")
async def cancel_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await state.clear()
    await callback.answer("Отменено.")

    if isinstance(callback.message, Message):
        await callback.message.answer(
            "Действие отменено.",
            reply_markup=main_menu_keyboard(),
        )


# ---------- Калькулятор: выбор категорий ----------

@dp.callback_query(F.data.startswith("calc:field:"))
async def margin_select_field(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    field = (callback.data or "").split(":")[-1]

    if field not in MARGIN_FIELDS:
        await callback.answer("Неизвестная категория.", show_alert=True)
        return

    await state.set_state(MarginStates.editing)
    await state.update_data(awaiting_margin_field=field)

    label, unit = MARGIN_FIELDS[field]
    example = "5" if unit == "%" else "250000"

    await callback.answer()

    if isinstance(callback.message, Message):
        await callback.message.answer(
            f"<b>{label}</b>\n\n"
            f"Введи значение {unit}. Например: "
            f"<code>{example}</code>.\n"
            "После ввода оно сохранится в форме.",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )


@dp.callback_query(F.data == "calc:open")
async def margin_reopen(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await state.set_state(MarginStates.editing)
    await state.update_data(awaiting_margin_field=None)
    await callback.answer()

    if isinstance(callback.message, Message):
        await show_margin_form(callback.message, state)


@dp.callback_query(F.data == "calc:reset")
async def margin_reset(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await state.set_state(MarginStates.editing)
    await state.update_data(
        margin_values={"target_margin_pct": 15.0},
        awaiting_margin_field=None,
    )
    await callback.answer("Форма очищена.")

    if isinstance(callback.message, Message):
        await show_margin_form(
            callback.message,
            state,
            "Форма очищена. Целевая маржа установлена на 15%.",
        )


@dp.message(MarginStates.editing)
async def margin_save_value(
    message: Message,
    state: FSMContext,
) -> None:
    data = await state.get_data()
    field = data.get("awaiting_margin_field")

    if field not in MARGIN_FIELDS:
        await show_margin_form(
            message,
            state,
            "Чтобы ввести или изменить значение, нажми нужную категорию.",
        )
        return

    value = parse_number(message.text or "")

    if value is None:
        await message.answer(
            "Не получилось прочитать число. Введи сумму или процент, "
            "например <code>250000</code> или <code>5</code>.",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        return

    label, unit = MARGIN_FIELDS[field]

    if unit == "%" and value > 100:
        await message.answer(
            "Процент должен быть от 0 до 100. Введи значение ещё раз.",
            reply_markup=cancel_keyboard(),
        )
        return

    if field in ("purchase", "sale") and value <= 0:
        await message.answer(
            "Цена покупки и продажи должны быть больше нуля.",
            reply_markup=cancel_keyboard(),
        )
        return

    values = data.get("margin_values", {})
    values[field] = value

    await state.update_data(
        margin_values=values,
        awaiting_margin_field=None,
    )

    shown_value = (
        format_percent(value)
        if unit == "%"
        else format_rub(value)
    )

    await show_margin_form(
        message,
        state,
        f"✅ Сохранено: {label} — <b>{shown_value}</b>.",
    )


@dp.callback_query(F.data == "calc:calculate")
async def margin_calculate(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    data = await state.get_data()
    values = data.get("margin_values", {})

    missing = []
    if values.get("purchase") is None:
        missing.append("покупку автомобиля")
    if values.get("sale") is None:
        missing.append("цену продажи")

    if missing:
        await callback.answer(
            "Для расчёта укажи покупку и продажу.",
            show_alert=True,
        )
        if isinstance(callback.message, Message):
            await show_margin_form(
                callback.message,
                state,
                "Обязательные поля: " + " и ".join(missing) + ".",
            )
        return

    purchase = float(values["purchase"])
    sale = float(values["sale"])
    customs = float(values.get("customs") or 0)
    delivery = float(values.get("delivery") or 0)
    repair = float(values.get("repair") or 0)
    other = float(values.get("other") or 0)
    commission_pct = float(values.get("commission_pct") or 0)
    tax_pct = float(values.get("tax_pct") or 0)
    target_margin_pct = float(values.get("target_margin_pct", 15.0))

    commission = sale * commission_pct / 100
    tax = sale * tax_pct / 100
    fixed_expenses = customs + delivery + repair + other
    total_costs = purchase + fixed_expenses + commission + tax
    profit = sale - total_costs

    margin_pct = profit / sale * 100
    roi_pct = profit / total_costs * 100 if total_costs else 0
    markup_pct = profit / purchase * 100 if purchase else 0

    combined_fee_rate = (commission_pct + tax_pct) / 100
    if combined_fee_rate < 1:
        break_even_sale = (
            purchase + fixed_expenses
        ) / (1 - combined_fee_rate)
        break_even_text = format_rub(break_even_sale)
    else:
        break_even_text = "не рассчитывается: комиссия и налог ≥ 100%"

    max_purchase = (
        sale
        - fixed_expenses
        - commission
        - tax
        - sale * target_margin_pct / 100
    )

    if max_purchase >= 0:
        max_purchase_text = format_rub(max_purchase)
    else:
        max_purchase_text = (
            "целевая маржа недостижима при заданных параметрах"
        )

    if profit > 0:
        verdict = "✅ Сделка прибыльная"
    elif profit == 0:
        verdict = "⚖️ Сделка в ноль"
    else:
        verdict = "⚠️ Сделка убыточная"

    result = (
        "📊 <b>Результат расчёта</b>\n\n"
        f"{verdict}\n\n"
        "<b>Цены</b>\n"
        f"Покупка: {format_rub(purchase)}\n"
        f"Продажа: {format_rub(sale)}\n\n"
        "<b>Расходы</b>\n"
        f"Таможня: {format_rub(customs)}\n"
        f"Доставка: {format_rub(delivery)}\n"
        f"Ремонт и подготовка: {format_rub(repair)}\n"
        f"Прочие расходы: {format_rub(other)}\n"
        f"Комиссия ({format_percent(commission_pct)}): "
        f"{format_rub(commission)}\n"
        f"Налог ({format_percent(tax_pct)}): {format_rub(tax)}\n"
        f"Общие затраты: <b>{format_rub(total_costs)}</b>\n\n"
        "<b>Доходность</b>\n"
        f"Чистая прибыль: <b>{format_rub(profit)}</b>\n"
        f"Маржа от цены продажи: <b>{format_percent(margin_pct)}</b>\n"
        f"ROI от всех затрат: <b>{format_percent(roi_pct)}</b>\n"
        f"Наценка к цене покупки: <b>{format_percent(markup_pct)}</b>\n\n"
        "<b>Ориентиры</b>\n"
        f"Цена продажи в ноль: {break_even_text}\n"
        f"Максимальная цена покупки для маржи "
        f"{format_percent(target_margin_pct)}: "
        f"<b>{max_purchase_text}</b>\n\n"
        "<i>Комиссия и налог в этом расчёте начисляются от цены продажи. "
        "Результат ориентировочный: проверь налоговую базу и учти "
        "все расходы своей сделки.</i>"
    )

    await callback.answer()

    if isinstance(callback.message, Message):
        await callback.message.answer(
            result,
            parse_mode="HTML",
            reply_markup=margin_result_keyboard(),
        )


# ---------- Выбор марки ----------

@dp.callback_query(F.data.startswith("makepage:"))
async def make_page_callback(callback: CallbackQuery) -> None:
    try:
        page = int((callback.data or "").split(":", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Не удалось открыть страницу.")
        return

    await callback.answer()

    if isinstance(callback.message, Message):
        await callback.message.edit_text(
            "🚘 <b>Шаг 1 — выбери марку автомобиля</b>",
            parse_mode="HTML",
            reply_markup=make_keyboard(max(0, page)),
        )


@dp.callback_query(F.data.startswith("make:"))
async def make_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return

    choice = (callback.data or "").split(":", 1)[1]

    if choice == "manual":
        await state.set_state(SearchStates.make)
        await callback.answer()
        await callback.message.edit_text(
            "✍️ <b>Введи марку автомобиля</b>\n\n"
            "Можно написать по-русски или латиницей: "
            "<code>Тойота</code> или <code>toyota</code>.",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        return

    if not valid_slug(choice):
        await callback.answer("Некорректная марка.", show_alert=True)
        return

    await state.clear()
    await state.update_data(make=choice)
    await state.set_state(SearchStates.model)

    await callback.answer()
    await callback.message.edit_text(
        f"🔎 <b>Загружаю модели марки {html.escape(choice)}…</b>",
        parse_mode="HTML",
    )

    user_id = callback.from_user.id
    models, error = await get_models_for_make(choice, user_id)

    if error:
        await callback.message.edit_text(
            f"🚘 <b>Марка: {html.escape(choice)}</b>\n\n"
            f"{html.escape(error)}\n\n"
            "Можно попробовать позже или ввести модель вручную.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="✍️ Ввести модель вручную",
                            callback_data="model:manual",
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            text="⬅️ К выбору марок",
                            callback_data="menu:search",
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            text="✖️ Отмена",
                            callback_data="dialog:cancel",
                        )
                    ],
                ]
            ),
        )
        return

    await state.update_data(model_choices=models)
    await show_model_page(
        callback.message,
        state,
        page=0,
        edit=True,
    )


# ---------- Выбор модели из каталога или ручной ввод ----------

@dp.callback_query(F.data.startswith("modelpage:"))
async def model_page_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    try:
        page = int((callback.data or "").split(":", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Некорректная страница.")
        return

    await callback.answer()

    if isinstance(callback.message, Message):
        await show_model_page(
            callback.message,
            state,
            page=page,
            edit=True,
        )


@dp.callback_query(F.data.startswith("modelchoose:"))
async def model_choose_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return

    try:
        index = int((callback.data or "").split(":", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Некорректный выбор.")
        return

    data = await state.get_data()
    models = data.get("model_choices", [])

    if not isinstance(models, list) or not 0 <= index < len(models):
        await callback.answer(
            "Список моделей устарел. Начни поиск заново.",
            show_alert=True,
        )
        return

    selected = models[index]
    await callback.answer()

    await show_region_step(
        callback.message,
        state,
        selected["slug"],
        selected["name"],
    )


@dp.callback_query(F.data == "model:manual")
async def model_manual_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await state.set_state(SearchStates.model)
    await callback.answer()

    if isinstance(callback.message, Message):
        await callback.message.answer(
            "✍️ <b>Введи название модели</b>\n\n"
            "Можно написать по-русски или латиницей:\n"
            "<code>Камри</code> или <code>Camry</code>.\n"
            "Бот сопоставит название с каталогом Drom.",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )


@dp.callback_query(F.data == "model:retry")
async def model_retry_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await state.set_state(SearchStates.model)
    await callback.answer()

    if isinstance(callback.message, Message):
        await callback.message.answer(
            "Напиши модель ещё раз по-русски или латиницей.",
            reply_markup=cancel_keyboard(),
        )


@dp.message(SearchStates.model)
async def search_model_text(
    message: Message,
    state: FSMContext,
) -> None:
    user_input = (message.text or "").strip()

    if not user_input:
        await message.answer(
            "Напиши название модели, например <code>Камри</code>.",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        return

    data = await state.get_data()
    make = data.get("make")
    models = data.get("model_choices", [])

    if not make:
        await state.clear()
        await message.answer(
            "Не нашёл выбранную марку. Начни поиск заново: /search"
        )
        return

    # Если каталог ещё не загружен, загружаем его один раз.
    user_id = message.from_user.id if message.from_user else None
    if user_id is None:
        await message.answer("Не удалось определить пользователя.")
        return

    if not isinstance(models, list) or not models:
        await message.answer("🔎 Проверяю модели в каталоге Drom…")
        models, error = await get_models_for_make(make, user_id)

        if error:
            await message.answer(
                html.escape(error),
                parse_mode="HTML",
            )
            return

        await state.update_data(model_choices=models)

    ranked = rank_models(user_input, models)

    if not ranked or ranked[0][0] < 0.48:
        await message.answer(
            "Не нашёл подходящую модель в каталоге Drom.\n"
            "Проверь написание или выбери модель кнопкой из списка.",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="📋 Вернуться к списку моделей",
                            callback_data="modelpage:0",
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            text="✍️ Ввести ещё раз",
                            callback_data="model:retry",
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            text="✖️ Отмена",
                            callback_data="dialog:cancel",
                        )
                    ],
                ]
            ),
        )
        return

    best_score, best_model = ranked[0]

    if best_score >= 0.82:
        await show_region_step(
            message,
            state,
            best_model["slug"],
            best_model["name"],
        )
        return

    candidates = [
        model
        for score, model in ranked[:5]
        if score >= max(0.48, best_score - 0.18)
    ]

    await state.update_data(model_candidates=candidates)
    await message.answer(
        "Нашёл несколько похожих моделей. "
        "Выбери подходящую кнопку:",
        reply_markup=model_candidates_keyboard(candidates),
    )


@dp.callback_query(F.data.startswith("modelcandidate:"))
async def model_candidate_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return

    try:
        index = int((callback.data or "").split(":", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Некорректный выбор.")
        return

    data = await state.get_data()
    candidates = data.get("model_candidates", [])

    if (
        not isinstance(candidates, list)
        or not 0 <= index < len(candidates)
    ):
        await callback.answer(
            "Варианты устарели. Введи название модели снова.",
            show_alert=True,
        )
        return

    selected = candidates[index]
    await callback.answer()

    await show_region_step(
        callback.message,
        state,
        selected["slug"],
        selected["name"],
    )


# ---------- Выбор региона и цены ----------

@dp.callback_query(F.data.startswith("region:"))
async def region_callback(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return

    choice = (callback.data or "").split(":", 1)[1]

    if choice == "manual":
        await state.set_state(SearchStates.region)
        await callback.answer()
        await callback.message.edit_text(
            "✍️ <b>Введи название города или региона</b>\n\n"
            "Можно написать по-русски, например "
            "<code>Москва</code> или <code>Казань</code>.\n"
            "Для нестандартного города бот попробует сформировать slug "
            "автоматически. Если Drom его не знает, запрос вернёт ошибку.",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        return

    await state.update_data(region=choice)
    await state.set_state(SearchStates.max_price)
    await callback.answer()
    await callback.message.edit_text(
        "💰 <b>Шаг 4 — максимальная цена</b>\n\n"
        "Введи сумму в рублях, например <code>2500000</code>.\n"
        "Без ограничения цены отправь <code>-</code>.",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


# ---------- Текстовый ввод марки и города ----------

@dp.message(SearchStates.make)
async def search_make_text(
    message: Message,
    state: FSMContext,
) -> None:
    raw_make = (message.text or "").strip().lower()
    make = MAKE_ALIASES.get(raw_make, raw_make)

    if not valid_slug(make):
        await message.answer(
            "Не распознал марку. Напиши её по-русски или латиницей, "
            "например <code>Тойота</code> или <code>toyota</code>.",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        return

    await state.clear()
    await state.update_data(make=make)
    await state.set_state(SearchStates.model)

    await message.answer(
        f"✅ Марка: <b>{html.escape(make)}</b>\n\n"
        "Загружаю список моделей Drom. Выбери модель кнопкой "
        "или введи название вручную.",
        parse_mode="HTML",
    )

    user_id = message.from_user.id if message.from_user else None
    if user_id is None:
        await message.answer("Не удалось определить пользователя.")
        return

    models, error = await get_models_for_make(make, user_id)

    if error:
        await message.answer(
            html.escape(error)
            + "\n\nМожно попробовать ввести модель вручную.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="✍️ Ввести модель",
                            callback_data="model:manual",
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            text="✖️ Отмена",
                            callback_data="dialog:cancel",
                        )
                    ],
                ]
            ),
        )
        return

    await state.update_data(model_choices=models)

    if isinstance(message, Message):
        await show_model_page(message, state, page=0)


@dp.message(SearchStates.region)
async def search_region_text(
    message: Message,
    state: FSMContext,
) -> None:
    raw_region = (message.text or "").strip()

    if not raw_region:
        await message.answer(
            "Введи город или выбери кнопку.",
            reply_markup=region_keyboard(),
        )
        return

    region = normalize_region(raw_region)

    if region is None:
        await message.answer(
            "Не получилось определить город. Выбери его кнопкой "
            "или укажи slug из URL Drom.",
            reply_markup=region_keyboard(),
        )
        return

    await state.update_data(region=region)
    await state.set_state(SearchStates.max_price)

    display_region = region if region else "вся Россия"

    await message.answer(
        f"✅ Регион: <b>{html.escape(display_region)}</b>\n\n"
        "Введи максимальную цену в рублях, например "
        "<code>2500000</code>.\n"
        "Без ограничения отправь <code>-</code>.",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@dp.message(SearchStates.max_price)
async def search_max_price_text(
    message: Message,
    state: FSMContext,
) -> None:
    text = (message.text or "").strip().replace(" ", "")
    data = await state.get_data()

    payload: dict[str, object] = {
        "make": data["make"],
        "model": data["model"],
        "page": 1,
        "sort": "price_asc",
    }

    if data.get("region"):
        payload["region"] = data["region"]

    if text not in {"-", "нет", "no"}:
        if not text.isdigit() or int(text) <= 0:
            await message.answer(
                "Введи положительную сумму или отправь "
                "<code>-</code>, чтобы искать без ограничения.",
                parse_mode="HTML",
                reply_markup=cancel_keyboard(),
            )
            return

        payload["max_price"] = int(text)

    await state.clear()
    await run_drom_search(message, payload)


# ---------- Команды поиска ----------

@dp.message(Command("search"))
async def search_command(
    message: Message,
    state: FSMContext,
) -> None:
    parts = (message.text or "").split()

    if len(parts) == 1:
        await start_search(message, state)
        return

    await message.answer(
        "Для поиска по-русски открой пошаговую форму командой "
        "<code>/search</code> или нажми «Поиск автомобилей Drom» "
        "в меню /start.",
        parse_mode="HTML",
    )


@dp.message(Command("models"))
async def models_command(message: Message) -> None:
    parts = (message.text or "").split()

    if len(parts) != 2:
        await message.answer(
            "Формат: <code>/models toyota</code>",
            parse_mode="HTML",
        )
        return

    raw_make = parts[1].lower()
    make = MAKE_ALIASES.get(raw_make, raw_make)

    if not valid_slug(make):
        await message.answer(
            "Не распознал марку. Пример: <code>/models toyota</code>.",
            parse_mode="HTML",
        )
        return

    user_id = message.from_user.id if message.from_user else None
    if user_id is None:
        await message.answer("Не удалось определить пользователя.")
        return

    models, error = await get_models_for_make(make, user_id)

    if error:
        await message.answer(
            html.escape(error),
            parse_mode="HTML",
        )
        return

    lines = [f"🚘 <b>Модели марки {html.escape(make)}</b>\n"]

    for item in (models or [])[:30]:
        lines.append(
            f"• {html.escape(item['name'])} — "
            f"<code>{html.escape(item['slug'])}</code>"
        )

    if models and len(models) > 30:
        lines.append(
            f"\nПоказаны первые 30 из {len(models)} моделей."
        )

    await message.answer(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


# ---------- Поиск объявлений Drom ----------

async def run_drom_search(
    message: Message,
    payload: dict,
) -> None:
    user_id = message.from_user.id if message.from_user else None

    if user_id is None:
        await message.answer("Не удалось определить пользователя.")
        return

    limit_error = await reserve_api_call(user_id)
    if limit_error:
        await message.answer(limit_error)
        return

    await message.answer("🔎 Ищу объявления на Drom…")

    try:
        status, result = await reef_post(
            DROM_SEARCH_URL,
            payload,
        )

        if status != 200 or not result.get("ok"):
            await message.answer(
                reef_error_text(status, result),
                parse_mode="HTML",
            )
            return

        data = result.get("data")
        if not isinstance(data, dict):
            await message.answer("В ответе ReefAPI нет блока data.")
            return

        results = data.get("results")
        if not isinstance(results, list) or not results:
            await message.answer(
                "Объявлений по этим параметрам не найдено.\n"
                "Попробуй другой город или измени максимальную цену.",
                reply_markup=main_menu_keyboard(),
            )
            return

        query = data.get("query")
        if not isinstance(query, dict):
            query = {}

        make = html.escape(str(query.get("make") or payload.get("make")))
        model = html.escape(str(query.get("model") or payload.get("model")))
        region = query.get("region") or payload.get("region")
        total = data.get("total", len(results))

        lines = [
            f"🚘 <b>{make} {model}</b>",
            f"Найдено объявлений: <b>{html.escape(str(total))}</b>",
            f"Регион: <code>{html.escape(str(region or 'вся Россия'))}</code>",
        ]

        if payload.get("max_price") is not None:
            lines.append(
                f"Максимальная цена: {format_rub(payload['max_price'])}"
            )

        lines.append("\n<b>Первые 6 объявлений:</b>\n")

        for item in results[:6]:
            if not isinstance(item, dict):
                continue

            title = html.escape(
                str(item.get("title") or "Без названия")
            )
            lines.append(f"<b>{title}</b>")

            details = [format_rub(item.get("price"))]

            if item.get("year"):
                details.append(str(item["year"]))

            if item.get("mileage_label"):
                details.append(str(item["mileage_label"]))
            elif item.get("mileage_km") is not None:
                try:
                    km = int(item["mileage_km"])
                    details.append(f"{km:,}".replace(",", " ") + " км")
                except (TypeError, ValueError):
                    pass

            if item.get("location"):
                details.append(str(item["location"]))

            lines.append(
                " · ".join(html.escape(part) for part in details)
            )

            if item.get("trim"):
                lines.append(
                    "Комплектация: "
                    + html.escape(str(item["trim"]))
                )

            if item.get("dealer_name"):
                lines.append(
                    "Продавец: "
                    + html.escape(str(item["dealer_name"]))
                )

            if item.get("price_rating_label"):
                lines.append(
                    "Оценка Drom: "
                    + html.escape(str(item["price_rating_label"]))
                )

            url = item.get("url")
            if (
                isinstance(url, str)
                and url.startswith("https://auto.drom.ru/")
            ):
                safe_url = html.escape(url, quote=True)
                lines.append(
                    f'<a href="{safe_url}">🔗 Открыть объявление</a>'
                )

            lines.append("")

        lines.append(
            "ℹ️ Проверяй актуальную цену и наличие на странице Drom."
        )

        await message.answer(
            "\n".join(lines),
            parse_mode="HTML",
            disable_web_page_preview=True,
            reply_markup=main_menu_keyboard(),
        )

    except asyncio.TimeoutError:
        await message.answer("Поиск не ответил вовремя.")
    except aiohttp.ClientError:
        await message.answer("Не удалось подключиться к ReefAPI.")
    except (TypeError, ValueError):
        await message.answer("ReefAPI вернул ответ неожиданного формата.")


# ---------- Баланс ReefAPI: только владельцу бота ----------

async def send_credits(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else None

    if user_id != ADMIN_USER_ID:
        await message.answer(
            "Проверка баланса доступна только владельцу бота."
        )
        return

    timeout = aiohttp.ClientTimeout(total=20)
    headers = {
        "x-api-key": REEF_API_KEY,
        "accept": "application/json",
    }

    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(
                CREDITS_URL,
                headers=headers,
            ) as response:
                try:
                    result = await response.json(content_type=None)
                except (ValueError, aiohttp.ContentTypeError):
                    await message.answer(
                        f"ReefAPI вернул не JSON. "
                        f"HTTP статус: {response.status}."
                    )
                    return

        if not isinstance(result, dict):
            await message.answer("ReefAPI вернул неожиданный ответ.")
            return

        if response.status != 200 or not result.get("ok"):
            await message.answer(
                reef_error_text(response.status, result),
                parse_mode="HTML",
            )
            return

        data = result.get("data")
        if not isinstance(data, dict):
            await message.answer("В ответе нет данных о балансе.")
            return

        await message.answer(
            "💳 <b>Баланс ReefAPI</b>\n\n"
            f"Доступно: <b>{data.get('remaining', '—')}</b>\n"
            f"Использовано: {data.get('used', '—')}\n"
            f"Всего выдано: {data.get('granted', '—')}",
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )

    except asyncio.TimeoutError:
        await message.answer("ReefAPI не ответил вовремя.")
    except aiohttp.ClientError:
        await message.answer("Не удалось подключиться к ReefAPI.")


@dp.message(Command("reefcredits"))
async def reef_credits_command(message: Message) -> None:
    await send_credits(message)


# ---------- Запуск ----------

async def main() -> None:
    print("Авто-помощник запущен.")
    print("Для остановки нажми Ctrl+C.")

    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nБот остановлен.")

