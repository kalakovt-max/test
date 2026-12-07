"""Telegram UI and Apipoint API integration for vehicle history checks."""

import asyncio
import json
import re
from typing import Any

import aiohttp
from aiogram import F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from config import APIPOINT_TOKEN, dp

API_CALL_URL = "https://apipoint.ru/api/call"
VIN_RE = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$", re.IGNORECASE)
PLATE_RE = re.compile(r"^[АВЕКМНОРСТУХ]\d{3}(?<!000)[АВЕКМНОРСТУХ]{2}\d{2,3}$", re.IGNORECASE)
FRAME_RE = re.compile(r"^[A-Za-z0-9-]{7,15}$")


class VehicleCheckStates(StatesGroup):
    waiting_for_input = State()


# Source names and request parameters are taken from the Apipoint docs supplied
# for this bot. For methods with alternatives the bot selects the matching key.
CATEGORIES: dict[str, dict[str, Any]] = {
    "reportjson": {
        "title": "📑 Полный автомобильный отчёт",
        "description": "VIN или номер кузова; отчёт формируется асинхронно (50 ₽).",
        "fields": ["vin_or_frame"],
    },
    "api": {
        "title": "🚘 Информация по параметрам",
        "description": "VIN или госномер; характеристики и юридические сведения.",
        "fields": ["vin_or_plate_api"],
    },
    "fullapi": {
        "title": "🧾 Полная информация",
        "description": "Агрегированная история автомобиля по VIN (25 ₽).",
        "fields": ["vin"],
    },
    "probeg": {
        "title": "🛣 Получение пробега",
        "description": "Последняя найденная запись о пробеге по VIN (1,10 ₽).",
        "fields": ["vin"],
    },
    "dtp": {
        "title": "💥 ДТП по VIN (кэш)",
        "description": "Сведения о ДТП из кэша по VIN (0,60 ₽).",
        "fields": ["vin"],
    },
    "vindecode": {
        "title": "🔎 Расшифровка VIN",
        "description": "Заводские данные автомобиля по VIN (1,10 ₽).",
        "fields": ["vin"],
    },
    "gai": {
        "title": "🚔 Проверка данных ГИБДД по VIN",
        "description": "Регистрационные действия, ограничения и розыск (21 ₽).",
        "fields": ["vin"],
    },
    "gosuslugifineinfo": {
        "title": "🧾 Проверка штрафов",
        "description": "Проверка по номеру постановления или водительскому удостоверению (1,30 ₽).",
        "fields": ["fine_identifier"],
    },
    "eaistobyvinorgosnum": {
        "title": "🛠 Пройденные ТО",
        "description": "Диагностические карты по VIN или госномеру (2 ₽).",
        "fields": ["vin_or_plate_eaisto"],
    },
    "notary": {
        "title": "⚖️ Проверка залогов по VIN",
        "description": "Поиск автомобиля в реестре залогов (1,90 ₽).",
        "fields": ["vin"],
    },
    "fts": {
        "title": "🛃 Таможенное оформление",
        "description": "Сведения ФТС по VIN (1,40 ₽).",
        "fields": ["vin"],
    },
    "carshering": {
        "title": "🚗 Использование в каршеринге",
        "description": "Проверка по государственному номеру.",
        "fields": ["plate_carshering"],
    },
    "pic": {
        "title": "📷 Фотографии автомобиля",
        "description": "Поиск архивных фотографий по VIN или госномеру (1,50 ₽).",
        "fields": ["vin_or_plate_pic"],
    },
    "taxi": {
        "title": "🚕 Проверка по базе такси",
        "description": "Проверка транспортного средства по госномеру (1,50 ₽).",
        "fields": ["plate_taxi"],
    },
    "otoInfo": {
        "title": "🏢 Информация по ОТО",
        "description": "Данные оператора техосмотра; нужен ID из ответа ЕАИСТО (1,60 ₽).",
        "fields": ["oto_id"],
    },
}

FIELD_PROMPTS = {
    "vin": "Отправьте 17-значный VIN (латинские буквы и цифры; I, O и Q не используются).",
    "vin_or_frame": "Отправьте VIN (17 символов) или номер кузова (7–15 латинских букв, цифр или дефисов).",
    "vin_or_plate_api": "Отправьте VIN или российский госномер.",
    "fine_identifier": "Отправьте номер постановления (УИН) или серию и номер водительского удостоверения.",
    "vin_or_plate_eaisto": "Отправьте VIN или российский госномер.",
    "plate_carshering": "Отправьте российский госномер автомобиля.",
    "vin_or_plate_pic": "Отправьте VIN или российский госномер.",
    "plate_taxi": "Отправьте российский госномер автомобиля.",
    "oto_id": "Отправьте числовой ID оператора ОТО из результата проверки ЕАИСТО.",
}


def category_keyboard() -> InlineKeyboardMarkup:
    rows = []
    for source, item in CATEGORIES.items():
        rows.append([
            InlineKeyboardButton(
                text=item["title"],
                callback_data=f"vehicle:category:{source}",
            )
        ])
    rows.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="menu:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✖️ Отмена", callback_data="vehicle:cancel")],
        [InlineKeyboardButton(text="📋 Категории", callback_data="vehicle:menu")],
    ])


def normalize_plate(value: str) -> str:
    return re.sub(r"\s+", "", value.strip().upper()).replace("Ё", "Е")


def make_payload(source: str, field: str, raw: str) -> tuple[dict[str, Any] | None, str | None]:
    value = raw.strip()
    if field in {"vin", "vin_or_frame", "vin_or_plate_api", "vin_or_plate_eaisto", "vin_or_plate_pic"}:
        value = value.upper()

    if field == "vin":
        if not VIN_RE.fullmatch(value):
            return None, "VIN должен содержать ровно 17 допустимых латинских букв или цифр."
        return {"sources": source, "vin": value}, None

    if field == "vin_or_frame":
        if VIN_RE.fullmatch(value):
            return {"sources": source, "vin": value, "mode": "create"}, None
        if FRAME_RE.fullmatch(value):
            return {"sources": source, "frame": value, "mode": "create"}, None
        return None, "Введите корректный VIN (17 символов) или номер кузова (7–15 символов)."

    if field in {"vin_or_plate_api", "vin_or_plate_eaisto", "vin_or_plate_pic"}:
        if VIN_RE.fullmatch(value):
            key = "vin"
        else:
            value = normalize_plate(value)
            if not PLATE_RE.fullmatch(value):
                return None, "Введите корректный 17-значный VIN или российский госномер, например А123ВС77."
            key = {"vin_or_plate_api": "gosnumber", "vin_or_plate_eaisto": "gosnomer", "vin_or_plate_pic": "gosnomer"}[field]
        payload: dict[str, Any] = {"sources": source, key: value}
        if source == "eaistobyvinorgosnum":
            payload["cache"] = True
        return payload, None

    if field in {"plate_carshering", "plate_taxi"}:
        value = normalize_plate(value)
        if not PLATE_RE.fullmatch(value):
            return None, "Введите корректный российский госномер, например А123ВС77."
        if field == "plate_carshering":
            return {"sources": source, "number": value, "method": "checknumber"}, None
        return {"sources": source, "gosNumber": value}, None

    if field == "fine_identifier":
        compact = re.sub(r"\s+", "", value).upper()
        if not compact or len(compact) > 40:
            return None, "Проверьте номер постановления или водительского удостоверения и попробуйте ещё раз."
        # The API accepts either identifier; numeric UINs are sent as numpost,
        # other document identifiers as vu.
        key = "numpost" if compact.isdigit() else "vu"
        return {"sources": source, key: compact}, None

    if field == "oto_id":
        if not value.isdigit():
            return None, "ID ОТО должен состоять только из цифр."
        return {"sources": source, "id": value}, None

    return None, "Неизвестный параметр проверки."


async def apipoint_post(payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    if not APIPOINT_TOKEN:
        raise RuntimeError("Не настроен APIPOINT_TOKEN в .env.")

    timeout = aiohttp.ClientTimeout(total=70)
    headers = {
        "Authorization": f"Bearer {APIPOINT_TOKEN}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(API_CALL_URL, headers=headers, json=payload) as response:
            try:
                data = await response.json(content_type=None)
            except (ValueError, aiohttp.ContentTypeError):
                return response.status, {"_text": (await response.text())[:1000]}
            return response.status, data if isinstance(data, dict) else {"_response": data}


def response_text(status: int, data: dict[str, Any], source: str) -> str:
    if status != 200:
        return f"Apipoint вернул HTTP {status}.\n{json.dumps(data, ensure_ascii=False, indent=2)[:2500]}"
    result = data.get("result")
    source_result = result.get(source) if isinstance(result, dict) else None
    if data.get("status", 200) != 200:
        return f"Запрос не выполнен.\n{json.dumps(data, ensure_ascii=False, indent=2)[:2500]}"
    if isinstance(source_result, dict) and source_result.get("error") not in (None, False, 0, ""):
        return f"Источник {source} вернул ошибку.\n{json.dumps(source_result, ensure_ascii=False, indent=2)[:2500]}"

    lines = [f"✅ Проверка завершена: {CATEGORIES[source]['title']}"]
    if data.get("price") is not None:
        lines.append(f"Цена запроса: {data['price']} ₽")
    if data.get("balance") is not None:
        lines.append(f"Баланс Apipoint: {data['balance']} ₽")
    if source_result is not None:
        body = json.dumps(source_result, ensure_ascii=False, indent=2)
    else:
        body = json.dumps(data, ensure_ascii=False, indent=2)
    lines.extend(["", body])
    return "\n".join(lines)


async def send_long_text(message: Message, text: str) -> None:
    # Telegram message text limit is 4096 characters; leave headroom.
    chunks = [text[index:index + 3800] for index in range(0, len(text), 3800)]
    for chunk in chunks:
        await message.answer(chunk)


async def get_report_result(message: Message, task_id: int) -> None:
    await message.answer("⏳ Отчёт создаётся. Проверяю готовность примерно каждые 10 секунд (до 5 минут)…")
    for attempt in range(30):
        await asyncio.sleep(10)
        status, data = await apipoint_post({"sources": "reportjson", "mode": "check", "id": task_id})
        report = data.get("result", {}).get("reportjson", {}) if isinstance(data.get("result"), dict) else {}
        task = report.get("Task", {}) if isinstance(report, dict) else {}
        task_status = task.get("Status") if isinstance(task, dict) else None
        if task_status in (1, "1", "Completed", "completed"):
            result_status, result_data = await apipoint_post({"sources": "reportjson", "mode": "result", "id": task_id})
            await send_long_text(message, response_text(result_status, result_data, "reportjson"))
            return
        if status != 200 or (isinstance(report, dict) and report.get("Error")):
            await send_long_text(message, f"Не удалось проверить статус отчёта.\n{json.dumps(data, ensure_ascii=False, indent=2)[:2500]}")
            return
        if isinstance(task, dict) and task_status not in (None, 0, "0", "InProgress", "Processing", "Pending"):
            await send_long_text(message, f"Отчёт завершился с неожиданным статусом {task_status}.\n{json.dumps(data, ensure_ascii=False, indent=2)[:2000]}")
            return
    await message.answer(f"Отчёт пока не готов. ID задачи: {task_id}. Попробуйте позже; повторно запросить результат можно через API Apipoint.")


async def run_check(message: Message, source: str, payload: dict[str, Any]) -> None:
    if not APIPOINT_TOKEN:
        await message.answer("Apipoint не настроен: добавьте APIPOINT_TOKEN в .env на сервере.")
        return
    await message.answer("🔎 Отправляю запрос в Apipoint…")
    try:
        status, data = await apipoint_post(payload)
        if source == "reportjson":
            report = data.get("result", {}).get("reportjson", {}) if isinstance(data.get("result"), dict) else {}
            task = report.get("Task", {}) if isinstance(report, dict) else {}
            task_id = task.get("ID") if isinstance(task, dict) else None
            if status != 200 or data.get("status", 200) != 200 or not task_id:
                await send_long_text(message, response_text(status, data, source))
                return
            await message.answer(f"Задача отчёта создана. ID: {task_id}. Стоимость по документации: 50 ₽.")
            await get_report_result(message, int(task_id))
            return
        await send_long_text(message, response_text(status, data, source))
    except RuntimeError as error:
        await message.answer(str(error))
    except asyncio.TimeoutError:
        await message.answer("Apipoint не ответил вовремя. Попробуйте повторить запрос позже.")
    except aiohttp.ClientError:
        await message.answer("Не удалось подключиться к Apipoint.")


@dp.message(Command("vehicle"))
async def vehicle_command(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "🚘 <b>Проверка автомобиля</b>\n\nВыберите категорию. Платные запросы списываются с баланса вашего аккаунта Apipoint.",
        parse_mode="HTML",
        reply_markup=category_keyboard(),
    )


@dp.callback_query(F.data == "vehicle:menu")
async def vehicle_menu_callback(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer()
    if isinstance(callback.message, Message):
        await callback.message.answer(
            "🚘 Выберите категорию проверки:",
            reply_markup=category_keyboard(),
        )


@dp.callback_query(F.data == "vehicle:cancel")
async def vehicle_cancel_callback(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer("Отменено")
    if isinstance(callback.message, Message):
        await callback.message.answer("Проверка отменена. Для нового запроса отправьте /vehicle.")


@dp.callback_query(F.data.startswith("vehicle:category:"))
async def vehicle_category_callback(callback: CallbackQuery, state: FSMContext) -> None:
    source = (callback.data or "").rsplit(":", 1)[-1]
    category = CATEGORIES.get(source)
    if not category:
        await callback.answer("Неизвестная категория.", show_alert=True)
        return
    await state.clear()
    await state.update_data(vehicle_source=source)
    await state.set_state(VehicleCheckStates.waiting_for_input)
    await callback.answer()
    if isinstance(callback.message, Message):
        await callback.message.answer(
            f"{category['title']}\n{category['description']}\n\n{FIELD_PROMPTS[category['fields'][0]]}",
            reply_markup=cancel_keyboard(),
        )


@dp.message(VehicleCheckStates.waiting_for_input)
async def vehicle_input(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    data = await state.get_data()
    source = data.get("vehicle_source")
    category = CATEGORIES.get(source)
    if not category:
        await state.clear()
        await message.answer("Сессия проверки устарела. Отправьте /vehicle и выберите категорию заново.")
        return
    payload, error = make_payload(source, category["fields"][0], raw)
    if error:
        await message.answer(error, reply_markup=cancel_keyboard())
        return
    await state.clear()
    await run_check(message, source, payload or {})
