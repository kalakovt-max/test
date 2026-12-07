import asyncio
import html
import math
import re
import time
from datetime import date
from difflib import SequenceMatcher

import aiohttp
from aiogram import F
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from config import (
    dp,
    REEF_API_KEY,
    DROM_SEARCH_URL,
    DROM_MODELS_URL,
    API_CALLS_PER_USER_PER_DAY,
    API_COOLDOWN_SECONDS,
    api_usage,
    api_last_call,
    api_usage_lock,
    drom_models_cache,
)


class DromSearchStates(StatesGroup):
    make = State()
    model = State()
    region = State()
    max_price = State()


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

REGIONS = [
    ("Москва", "moscow"),
    ("Санкт-Петербург", "sankt-peterburg"),
    ("Новосибирск", "novosibirsk"),
    ("Екатеринбург", "ekaterinburg"),
    ("Краснодар", "krasnodar"),
    ("Казань", "kazan"),
    ("Вся Россия", ""),
]

MAKES_PER_PAGE = 6
MODELS_PER_PAGE = 8


def valid_slug(value: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9-]+", value.lower()))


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


def make_keyboard(page: int = 0) -> InlineKeyboardMarkup:
    start = page * MAKES_PER_PAGE
    items = MAKES[start:start + MAKES_PER_PAGE]
    rows = []

    for index in range(0, len(items), 2):
        rows.append(
            [
                InlineKeyboardButton(
                    text=name,
                    callback_data=f"drom_make:{slug}",
                )
                for name, slug in items[index:index + 2]
            ]
        )

    navigation = []
    if page > 0:
        navigation.append(
            InlineKeyboardButton(
                text="⬅️ Назад",
                callback_data=f"drom_makepage:{page - 1}",
            )
        )
    if start + MAKES_PER_PAGE < len(MAKES):
        navigation.append(
            InlineKeyboardButton(
                text="Далее ➡️",
                callback_data=f"drom_makepage:{page + 1}",
            )
        )
    if navigation:
        rows.append(navigation)

    rows.append(
        [
            InlineKeyboardButton(
                text="✍️ Ввести марку вручную",
                callback_data="drom_make:manual",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="✖️ Отмена",
                callback_data="dialog:cancel",
            )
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
                    callback_data=f"drom_model_choose:{index}",
                )
            ]
        )

    navigation = []
    if page > 0:
        navigation.append(
            InlineKeyboardButton(
                text="⬅️ Назад",
                callback_data=f"drom_model_page:{page - 1}",
            )
        )
    if start + MODELS_PER_PAGE < len(models):
        navigation.append(
            InlineKeyboardButton(
                text="Далее ➡️",
                callback_data=f"drom_model_page:{page + 1}",
            )
        )
    if navigation:
        rows.append(navigation)

    rows.append(
        [
            InlineKeyboardButton(
                text="✍️ Ввести модель вручную",
                callback_data="drom_model:manual",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ Сменить марку",
                callback_data="menu:drom",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="✖️ Отмена",
                callback_data="dialog:cancel",
            )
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
                    callback_data=f"drom_region:{slug}",
                )
                for name, slug in REGIONS[index:index + 2]
            ]
        )

    rows.append(
        [
            InlineKeyboardButton(
                text="✍️ Ввести другой город",
                callback_data="drom_region:manual",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="✖️ Отмена",
                callback_data="dialog:cancel",
            )
        ]
    )

    return InlineKeyboardMarkup(inline_keyboard=rows)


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
                f"{API_CALLS_PER_USER_PER_DAY} запросов к API."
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
            except (aiohttp.ContentTypeError, ValueError):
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


async def get_drom_models(
    make: str,
    user_id: int,
) -> tuple[list[dict[str, str]] | None, str | None]:
    if make in drom_models_cache:
        return drom_models_cache[make], None

    limit_error = await reserve_api_call(user_id)
    if limit_error:
        return None, limit_error

    try:
        status, result = await reef_post(
            DROM_MODELS_URL,
            {"make": make},
        )
    except asyncio.TimeoutError:
        return None, "ReefAPI не ответил вовремя."
    except aiohttp.ClientError:
        return None, "Не удалось подключиться к ReefAPI."

    if status != 200 or not result.get("ok"):
        return None, reef_error_text(status, result)

    models = extract_model_records(result.get("data"))
    if not models:
        return None, "Не удалось прочитать список моделей Drom."

    drom_models_cache[make] = models
    return models, None


def normalize_make(value: str) -> str:
    value = value.strip().lower()
    return MAKE_ALIASES.get(value, value)


def normalize_model_query(value: str) -> str:
    value = value.lower().replace("ё", "е")
    compact = re.sub(r"[^a-zа-я0-9]+", "", value)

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

    return re.sub(r"[^a-z0-9]+", "", value)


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


def normalize_region(value: str) -> str:
    cleaned = " ".join(
        value.strip().lower().replace("ё", "е").split()
    )

    aliases = {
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

    if cleaned in aliases:
        return aliases[cleaned]

    if valid_slug(cleaned):
        return cleaned

    return cleaned.replace(" ", "-")


async def start_drom_search(
    message: Message,
    state: FSMContext,
) -> None:
    await state.clear()
    await state.set_state(DromSearchStates.make)
    await message.answer(
        "🚘 <b>Поиск автомобилей Drom</b>\n\n"
        "<b>Шаг 1 из 4 — выбери марку</b>\n"
        "Если нужной марки нет в списке, нажми "
        "«Ввести марку вручную».",
        parse_mode="HTML",
        reply_markup=make_keyboard(0),
    )


@dp.callback_query(F.data == "menu:drom")
async def menu_drom(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await callback.answer()
    if isinstance(callback.message, Message):
        await start_drom_search(callback.message, state)


@dp.callback_query(F.data.startswith("drom_makepage:"))
async def drom_make_page(
    callback: CallbackQuery,
) -> None:
    try:
        page = int((callback.data or "").split(":", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Не удалось открыть страницу.")
        return

    await callback.answer()
    if isinstance(callback.message, Message):
        await callback.message.edit_text(
            "🚘 <b>Шаг 1 из 4 — выбери марку</b>",
            parse_mode="HTML",
            reply_markup=make_keyboard(max(0, page)),
        )


@dp.callback_query(F.data.startswith("drom_make:"))
async def drom_make(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return

    choice = (callback.data or "").split(":", 1)[1]

    if choice == "manual":
        await state.set_state(DromSearchStates.make)
        await callback.answer()
        await callback.message.edit_text(
            "✍️ <b>Введи марку вручную</b>\n\n"
            "Можно по-русски или латиницей:\n"
            "<code>Тойота</code> или <code>toyota</code>",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        return

    if not valid_slug(choice):
        await callback.answer("Некорректная марка.", show_alert=True)
        return

    await state.clear()
    await state.update_data(make=choice)
    await state.set_state(DromSearchStates.model)

    await callback.answer()
    await callback.message.edit_text(
        f"🔎 Загружаю модели марки "
        f"<b>{html.escape(choice)}</b>…",
        parse_mode="HTML",
    )

    models, error = await get_drom_models(
        choice,
        callback.from_user.id,
    )

    if error:
        await callback.message.edit_text(
            f"{html.escape(error)}\n\n"
            "Можно ввести модель вручную.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="✍️ Ввести модель вручную",
                            callback_data="drom_model:manual",
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            text="⬅️ Сменить марку",
                            callback_data="menu:drom",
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
    await show_drom_model_page(
        callback.message,
        state,
        page=0,
        edit=True,
    )


async def show_drom_model_page(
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
            "Список моделей пуст.",
            reply_markup=cancel_keyboard(),
        )
        return

    page_count = max(1, math.ceil(len(models) / MODELS_PER_PAGE))
    page = max(0, min(page, page_count - 1))

    text = (
        f"🚘 <b>Марка: {html.escape(str(make))}</b>\n\n"
        "<b>Шаг 2 из 4 — выбери модель</b>\n"
        "Если нужной модели нет в списке, нажми "
        "«Ввести модель вручную».\n\n"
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


@dp.callback_query(F.data.startswith("drom_model_page:"))
async def drom_model_page(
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
        await show_drom_model_page(
            callback.message,
            state,
            page=page,
            edit=True,
        )


@dp.callback_query(F.data.startswith("drom_model_choose:"))
async def drom_model_choose(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return

    try:
        index = int((callback.data or "").split(":", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Некорректная модель.")
        return

    data = await state.get_data()
    models = data.get("model_choices", [])

    if not isinstance(models, list) or not 0 <= index < len(models):
        await callback.answer(
            "Список моделей устарел.",
            show_alert=True,
        )
        return

    selected = models[index]
    await state.update_data(model=selected["slug"])
    await state.set_state(DromSearchStates.region)

    await callback.answer()
    await callback.message.answer(
        f"✅ Модель: <b>{html.escape(selected['name'])}</b>\n\n"
        "<b>Шаг 3 из 4 — выбери регион</b>",
        parse_mode="HTML",
        reply_markup=region_keyboard(),
    )


@dp.callback_query(F.data == "drom_model:manual")
async def drom_model_manual(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await state.set_state(DromSearchStates.model)
    await callback.answer()

    if isinstance(callback.message, Message):
        await callback.message.answer(
            "✍️ <b>Введи модель вручную</b>\n\n"
            "Можно по-русски или латиницей:\n"
            "<code>Камри</code> или <code>Camry</code>",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )


@dp.message(DromSearchStates.make)
async def drom_make_text(
    message: Message,
    state: FSMContext,
) -> None:
    make = normalize_make(message.text or "")

    if not valid_slug(make):
        await message.answer(
            "Введи марку латиницей или по-русски, например "
            "<code>toyota</code> или <code>Тойота</code>.",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        return

    await state.clear()
    await state.update_data(make=make)
    await state.set_state(DromSearchStates.model)

    await message.answer(
        f"🔎 Загружаю модели марки "
        f"<b>{html.escape(make)}</b>…",
        parse_mode="HTML",
    )

    user_id = message.from_user.id if message.from_user else None
    if user_id is None:
        await message.answer("Не удалось определить пользователя.")
        return

    models, error = await get_drom_models(make, user_id)
    if error:
        await message.answer(
            html.escape(error),
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        return

    await state.update_data(model_choices=models)
    await show_drom_model_page(message, state, page=0)


@dp.message(DromSearchStates.model)
async def drom_model_text(
    message: Message,
    state: FSMContext,
) -> None:
    user_input = (message.text or "").strip()

    if not user_input:
        await message.answer(
            "Введи название модели.",
            reply_markup=cancel_keyboard(),
        )
        return

    data = await state.get_data()
    models = data.get("model_choices", [])
    make = data.get("make")

    if not make:
        await state.clear()
        await message.answer(
            "Начни поиск заново: /start",
            reply_markup=None,
        )
        return

    if not isinstance(models, list) or not models:
        model_slug = normalize_model_query(user_input)
        model_name = user_input
        await state.update_data(model=model_slug)
        await state.set_state(DromSearchStates.region)

        await message.answer(
            f"✅ Модель: <b>{html.escape(model_name)}</b>\n\n"
            "<b>Шаг 3 из 4 — выбери регион</b>",
            parse_mode="HTML",
            reply_markup=region_keyboard(),
        )
        return

    ranked = rank_models(user_input, models)

    if not ranked or ranked[0][0] < 0.48:
        await message.answer(
            "Не нашёл подходящую модель.\n"
            "Проверь написание или выбери модель кнопкой.",
            reply_markup=cancel_keyboard(),
        )
        return

    best_score, best_model = ranked[0]

    await state.update_data(model=best_model["slug"])
    await state.set_state(DromSearchStates.region)

    await message.answer(
        f"✅ Модель: "
        f"<b>{html.escape(best_model['name'])}</b>\n\n"
        "<b>Шаг 3 из 4 — выбери регион</b>",
        parse_mode="HTML",
        reply_markup=region_keyboard(),
    )


@dp.callback_query(F.data.startswith("drom_region:"))
async def drom_region(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return

    choice = (callback.data or "").split(":", 1)[1]

    if choice == "manual":
        await state.set_state(DromSearchStates.region)
        await callback.answer()
        await callback.message.edit_text(
            "✍️ <b>Введи город вручную</b>\n\n"
            "Например: <code>Москва</code>, <code>Казань</code>\n"
            "или slug: <code>moscow</code>, "
            "<code>kazan</code>",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        return

    await state.update_data(region=choice)
    await state.set_state(DromSearchStates.max_price)

    await callback.answer()
    await callback.message.edit_text(
        "💰 <b>Шаг 4 из 4 — максимальная цена</b>\n\n"
        "Введи цену в рублях, например <code>2500000</code>.\n"
        "Для поиска без ограничения отправь <code>-</code>.",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@dp.message(DromSearchStates.region)
async def drom_region_text(
    message: Message,
    state: FSMContext,
) -> None:
    region = normalize_region(message.text or "")

    await state.update_data(region=region)
    await state.set_state(DromSearchStates.max_price)

    await message.answer(
        "💰 <b>Шаг 4 из 4 — максимальная цена</b>\n\n"
        "Введи цену в рублях или отправь <code>-</code>",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@dp.message(DromSearchStates.max_price)
async def drom_price_text(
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
                "Введи положительную цену или отправь "
                "<code>-</code>",
                parse_mode="HTML",
                reply_markup=cancel_keyboard(),
            )
            return
        payload["max_price"] = int(text)

    await state.clear()
    await run_drom_search(message, payload)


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
                "Объявлений по этим параметрам не найдено.",
                reply_markup=None,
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
            f"🚘 <b>Drom · {make} {model}</b>",
            f"Найдено объявлений: <b>{html.escape(str(total))}</b>",
            f"Регион: "
            f"<code>{html.escape(str(region or 'вся Россия'))}</code>",
        ]

        if payload.get("max_price") is not None:
            lines.append(
                f"Максимальная цена: "
                f"{format_rub(payload['max_price'])}"
            )

        lines.append("\n<b>До 6 объявлений:</b>\n")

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

            url = item.get("url")
            if (
                isinstance(url, str)
                and url.startswith("https://auto.drom.ru/")
            ):
                lines.append(
                    f'<a href="{html.escape(url, quote=True)}">'
                    "🔗 Открыть объявление Drom</a>"
                )

            lines.append("")

        lines.append(
            "ℹ️ Проверяй актуальную цену и наличие на странице Drom."
        )

        from main import main_menu_keyboard
        await message.answer(
            "\n".join(lines),
            parse_mode="HTML",
            disable_web_page_preview=True,
            reply_markup=main_menu_keyboard(),
        )

    except asyncio.TimeoutError:
        await message.answer("Drom не ответил вовремя.")
    except aiohttp.ClientError:
        await message.answer("Не удалось подключиться к ReefAPI.")
    except (TypeError, ValueError):
        await message.answer("ReefAPI вернул ответ неожиданного формата.")
