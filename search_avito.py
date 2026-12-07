import html
import re
import asyncio
import math
import time
from datetime import date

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
    AVITO_CARS_SEARCH_URL,
    API_CALLS_PER_USER_PER_DAY,
    API_COOLDOWN_SECONDS,
    api_usage,
    api_last_call,
    api_usage_lock,
)


class AvitoSearchStates(StatesGroup):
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

POPULAR_MODELS = {
    "toyota": [
        ("Camry", "camry"),
        ("Corolla", "corolla"),
        ("RAV4", "rav4"),
        ("Land Cruiser", "land-cruiser"),
        ("Highlander", "highlander"),
        ("Corolla Cross", "corolla-cross"),
    ],
    "honda": [
        ("CR-V", "cr-v"),
        ("Accord", "accord"),
        ("Civic", "civic"),
        ("Pilot", "pilot"),
        ("Fit", "fit"),
        ("HR-V", "hr-v"),
    ],
    "nissan": [
        ("Qashqai", "qashqai"),
        ("X-Trail", "x-trail"),
        ("Juke", "juke"),
        ("Patrol", "patrol"),
        ("Teana", "teana"),
        ("Almera", "almera"),
    ],
    "bmw": [
        ("X1", "x1"),
        ("X3", "x3"),
        ("X5", "x5"),
        ("X6", "x6"),
        ("3 Series", "3-series"),
        ("5 Series", "5-series"),
    ],
    "lada": [
        ("Vesta", "vesta"),
        ("Granta", "granta"),
        ("Largus", "largus"),
        ("Niva", "niva"),
        ("Priora", "priora"),
    ],
    "hyundai": [
        ("Solaris", "solaris"),
        ("Creta", "creta"),
        ("Tucson", "tucson"),
        ("Santa Fe", "santa-fe"),
        ("Elantra", "elantra"),
    ],
    "kia": [
        ("Rio", "rio"),
        ("Sportage", "sportage"),
        ("Sorento", "sorento"),
        ("Ceed", "ceed"),
        ("K5", "k5"),
    ],
    "volkswagen": [
        ("Polo", "polo"),
        ("Tiguan", "tiguan"),
        ("Touareg", "touareg"),
        ("Passat", "passat"),
        ("Golf", "golf"),
    ],
}

REGIONS = [
    ("Москва", "moskva"),
    ("Санкт-Петербург", "sankt-peterburg"),
    ("Новосибирск", "novosibirsk"),
    ("Екатеринбург", "ekaterinburg"),
    ("Краснодар", "krasnodar"),
    ("Казань", "kazan"),
    ("Вся Россия", "all"),
]

MAKES_PER_PAGE = 6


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
    from main import main_menu_keyboard
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✖️ Отмена",
                    callback_data="dialog:cancel",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🏠 Главное меню",
                    callback_data="menu:home",
                )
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
                    callback_data=f"avito_make:{slug}",
                )
                for name, slug in items[index:index + 2]
            ]
        )

    navigation = []
    if page > 0:
        navigation.append(
            InlineKeyboardButton(
                text="⬅️ Назад",
                callback_data=f"avito_makepage:{page - 1}",
            )
        )
    if start + MAKES_PER_PAGE < len(MAKES):
        navigation.append(
            InlineKeyboardButton(
                text="Далее ➡️",
                callback_data=f"avito_makepage:{page + 1}",
            )
        )
    if navigation:
        rows.append(navigation)

    rows.append(
        [
            InlineKeyboardButton(
                text="✍️ Ввести марку вручную",
                callback_data="avito_make:manual",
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


def model_keyboard(make: str) -> InlineKeyboardMarkup:
    models = POPULAR_MODELS.get(make, [])
    rows = []

    for index in range(0, len(models), 2):
        rows.append(
            [
                InlineKeyboardButton(
                    text=name,
                    callback_data=f"avito_model:{slug}",
                )
                for name, slug in models[index:index + 2]
            ]
        )

    rows.append(
        [
            InlineKeyboardButton(
                text="✍️ Ввести модель вручную",
                callback_data="avito_model:manual",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="⬅️ Сменить марку",
                callback_data="menu:avito",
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
                    callback_data=f"avito_region:{slug}",
                )
                for name, slug in REGIONS[index:index + 2]
            ]
        )

    rows.append(
        [
            InlineKeyboardButton(
                text="✍️ Ввести другой город",
                callback_data="avito_region:manual",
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
                return f"Перед следующим запросом подожди {math.ceil(remaining)} сек."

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


def normalize_make(value: str) -> str:
    value = value.strip().lower()
    return MAKE_ALIASES.get(value, value)


def normalize_model(value: str) -> str:
    value = value.strip().lower().replace("ё", "е")

    aliases = {
        "камри": "camry",
        "королла": "corolla",
        "рав4": "rav4",
        "рав": "rav4",
        "хайлендер": "highlander",
        "крузак": "land-cruiser",
        "лэндкрузер": "land-cruiser",
        "аккорд": "accord",
        "сивик": "civic",
        "кашкай": "qashqai",
        "хтрейл": "x-trail",
        "икстрейл": "x-trail",
        "веста": "vesta",
        "гранта": "granta",
        "нива": "niva",
        "солярис": "solaris",
        "рио": "rio",
        "поло": "polo",
        "тигуан": "tiguan",
        "туарег": "touareg",
        "октавия": "octavia",
        "рапид": "rapid",
        "кодиак": "kodiaq",
    }

    if value in aliases:
        return aliases[value]

    return re.sub(r"[^a-z0-9-]+", "-", value).strip("-")


def normalize_region(value: str) -> str:
    cleaned = " ".join(
        value.strip().lower().replace("ё", "е").split()
    )

    aliases = {
        "москва": "moskva",
        "москве": "moskva",
        "москву": "moskva",
        "санкт петербург": "sankt-peterburg",
        "санкт-петербург": "sankt-peterburg",
        "питер": "sankt-peterburg",
        "спб": "sankt-peterburg",
        "новосибирск": "novosibirsk",
        "новосибирске": "novosibirsk",
        "екатеринбург": "ekaterinburg",
        "краснодар": "krasnodar",
        "казань": "kazan",
        "казани": "kazan",
        "вся россия": "all",
        "россия": "all",
        "-": "all",
    }

    if cleaned in aliases:
        return aliases[cleaned]

    return cleaned.replace(" ", "-")


async def start_avito_search(
    message: Message,
    state: FSMContext,
) -> None:
    await state.clear()
    await state.set_state(AvitoSearchStates.make)
    await message.answer(
        "🚙 <b>Поиск автомобилей на Avito</b>\n\n"
        "<b>Шаг 1 из 4 — выбери марку</b>\n"
        "Марки разделены по страницам.",
        parse_mode="HTML",
        reply_markup=make_keyboard(0),
    )


@dp.callback_query(F.data == "menu:avito")
async def menu_avito(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await callback.answer()
    if isinstance(callback.message, Message):
        await start_avito_search(callback.message, state)


@dp.callback_query(F.data.startswith("avito_makepage:"))
async def avito_make_page(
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
            "🚙 <b>Шаг 1 из 4 — выбери марку</b>",
            parse_mode="HTML",
            reply_markup=make_keyboard(max(0, page)),
        )


@dp.callback_query(F.data.startswith("avito_make:"))
async def avito_make(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return

    choice = (callback.data or "").split(":", 1)[1]

    if choice == "manual":
        await state.set_state(AvitoSearchStates.make)
        await callback.answer()
        await callback.message.edit_text(
            "✍️ <b>Введи марку вручную</b>\n\n"
            "Можно по-русски или латиницей:\n"
            "<code>Тойота</code> или <code>Toyota</code>",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        return

    if not valid_slug(choice):
        await callback.answer("Некорректная марка.", show_alert=True)
        return

    await state.update_data(make=choice)
    await state.set_state(AvitoSearchStates.model)

    await callback.answer()
    await callback.message.edit_text(
        f"🚙 <b>Марка: {html.escape(choice)}</b>\n\n"
        "<b>Шаг 2 из 4 — выбери модель</b>\n"
        "Если нужной модели нет в списке, нажми "
        "«Ввести модель вручную».",
        parse_mode="HTML",
        reply_markup=model_keyboard(choice),
    )


@dp.callback_query(F.data.startswith("avito_model:"))
async def avito_model(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return

    choice = (callback.data or "").split(":", 1)[1]

    if choice == "manual":
        await state.set_state(AvitoSearchStates.model)
        await callback.answer()
        await callback.message.edit_text(
            "✍️ <b>Введи модель вручную</b>\n\n"
            "Можно по-русски или латиницей:\n"
            "<code>Камри</code> или <code>Camry</code>",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        return

    if not valid_slug(choice):
        await callback.answer("Некорректная модель.", show_alert=True)
        return

    await state.update_data(model=choice)
    await state.set_state(AvitoSearchStates.region)

    await callback.answer()
    await callback.message.edit_text(
        f"✅ Модель: <b>{html.escape(choice)}</b>\n\n"
        "<b>Шаг 3 из 4 — выбери регион</b>",
        parse_mode="HTML",
        reply_markup=region_keyboard(),
    )


@dp.callback_query(F.data.startswith("avito_region:"))
async def avito_region(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    if not isinstance(callback.message, Message):
        await callback.answer()
        return

    choice = (callback.data or "").split(":", 1)[1]

    if choice == "manual":
        await state.set_state(AvitoSearchStates.region)
        await callback.answer()
        await callback.message.edit_text(
            "✍️ <b>Введи город вручную</b>\n\n"
            "Например: <code>Москва</code>, <code>Казань</code>\n"
            "или slug: <code>moskva</code>, "
            "<code>kazan</code>",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        return

    await state.update_data(region=choice)
    await state.set_state(AvitoSearchStates.max_price)

    await callback.answer()
    await callback.message.edit_text(
        "💰 <b>Шаг 4 из 4 — максимальная цена</b>\n\n"
        "Введи цену в рублях, например <code>2500000</code>.\n"
        "Для поиска без ограничения отправь <code>-</code>.",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@dp.message(AvitoSearchStates.make)
async def avito_make_text(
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

    await state.update_data(make=make)
    await state.set_state(AvitoSearchStates.model)

    await message.answer(
        f"🚙 <b>Марка: {html.escape(make)}</b>\n\n"
        "<b>Шаг 2 из 4 — выбери модель</b>",
        parse_mode="HTML",
        reply_markup=model_keyboard(make),
    )


@dp.message(AvitoSearchStates.model)
async def avito_model_text(
    message: Message,
    state: FSMContext,
) -> None:
    model = normalize_model(message.text or "")
    if not model:
        await message.answer(
            "Введи название модели по-русски или латиницей.",
            reply_markup=cancel_keyboard(),
        )
        return

    await state.update_data(model=model)
    await state.set_state(AvitoSearchStates.region)

    await message.answer(
        f"✅ Модель: <b>{html.escape(model)}</b>\n\n"
        "<b>Шаг 3 из 4 — выбери регион</b>",
        parse_mode="HTML",
        reply_markup=region_keyboard(),
    )


@dp.message(AvitoSearchStates.region)
async def avito_region_text(
    message: Message,
    state: FSMContext,
) -> None:
    region = normalize_region(message.text or "")

    if not region:
        await message.answer(
            "Введи название города или выбери город кнопкой.",
            reply_markup=region_keyboard(),
        )
        return

    await state.update_data(region=region)
    await state.set_state(AvitoSearchStates.max_price)

    await message.answer(
        "💰 <b>Шаг 4 из 4 — максимальная цена</b>\n\n"
        "Введи цену в рублях или отправь <code>-</code>",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@dp.message(AvitoSearchStates.max_price)
async def avito_price_text(
    message: Message,
    state: FSMContext,
) -> None:
    text = (message.text or "").strip().replace(" ", "")
    data = await state.get_data()

    payload: dict[str, object] = {
        "make": data["make"],
        "model": data["model"],
        "location": data.get("region", "all"),
        "sort": "newest",
        "page": 1,
    }

    if text not in {"-", "нет", "no"}:
        if not text.isdigit() or int(text) <= 0:
            await message.answer(
                "Введи положительную цену или отправь <code>-</code>",
                parse_mode="HTML",
                reply_markup=cancel_keyboard(),
            )
            return
        payload["price_max"] = int(text)

    await state.clear()
    await run_avito_search(message, payload)


async def run_avito_search(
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

    await message.answer(
        "🔎 Ищу автомобили на Avito…"
    )

    try:
        status, result = await reef_post(
            AVITO_CARS_SEARCH_URL,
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

        listings = data.get("listings")
        if not isinstance(listings, list):
            listings = data.get("results")

        if not isinstance(listings, list) or not listings:
            await message.answer(
                "На Avito не найдено объявлений по этим параметрам.",
                reply_markup=None,
            )
            return

        make = html.escape(str(payload.get("make", "")))
        model = html.escape(str(payload.get("model", "")))
        region = html.escape(
            str(payload.get("location", "all") or "вся Россия")
        )
        total = data.get("total", data.get("count", len(listings)))

        lines = [
            f"🚙 <b>Avito · {make} {model}</b>",
            f"Найдено объявлений: <b>{html.escape(str(total))}</b>",
            f"Регион: <code>{region}</code>",
        ]

        if payload.get("price_max") is not None:
            lines.append(
                f"Максимальная цена: {format_rub(payload['price_max'])}"
            )

        lines.append("\n<b>До 6 объявлений:</b>\n")

        for item in listings[:6]:
            if not isinstance(item, dict):
                continue

            title = html.escape(str(item.get("title") or "Без названия"))
            lines.append(f"<b>{title}</b>")

            price_text = item.get("price_text")
            if price_text:
                price = str(price_text)
            elif item.get("price") is not None:
                price = format_rub(item["price"])
            else:
                price = "Цена не указана"

            if item.get("price_is_from"):
                price = f"от {price}"

            details = [price]

            if item.get("year"):
                details.append(str(item["year"]))

            mileage_label = item.get("mileage_label")
            mileage_km = item.get("mileage_km")
            if mileage_label:
                details.append(str(mileage_label))
            elif mileage_km is not None:
                try:
                    km = int(mileage_km)
                    details.append(f"{km:,}".replace(",", " ") + " км")
                except (TypeError, ValueError):
                    pass

            params = item.get("params_summary")
            if isinstance(params, str) and params:
                details.append(params)

            location = item.get("location")
            if isinstance(location, dict) and location.get("name"):
                details.append(str(location["name"]))

            lines.append(
                " · ".join(html.escape(part) for part in details)
            )

            seller = item.get("seller")
            if isinstance(seller, dict):
                seller_name = seller.get("name")
                seller_type = seller.get("type_label") or seller.get("type")
                if seller_name:
                    seller_line = f"Продавец: {seller_name}"
                    if seller_type:
                        seller_line += f" ({seller_type})"
                    lines.append(html.escape(seller_line))
                elif seller_type:
                    lines.append(
                        "Продавец: " + html.escape(str(seller_type))
                    )

            snippet = item.get("description_snippet")
            if isinstance(snippet, str) and snippet.strip():
                snippet = snippet.strip()
                if len(snippet) > 220:
                    snippet = snippet[:217] + "..."
                lines.append(html.escape(snippet))

            url = item.get("url")
            if isinstance(url, str) and url.startswith("https://www.avito.ru/"):
                lines.append(
                    f'<a href="{html.escape(url, quote=True)}">'
                    "🔗 Открыть объявление Avito</a>"
                )

            lines.append("")

        lines.append(
            "ℹ️ Проверяй актуальную цену и наличие на странице Avito."
        )

        from main import main_menu_keyboard
        await message.answer(
            "\n".join(lines),
            parse_mode="HTML",
            disable_web_page_preview=True,
            reply_markup=main_menu_keyboard(),
        )

    except asyncio.TimeoutError:
        await message.answer("Avito не ответил вовремя.")
    except aiohttp.ClientError:
        await message.answer("Не удалось подключиться к ReefAPI.")
    except (TypeError, ValueError):
        await message.answer("Avito вернул ответ неожиданного формата.")
