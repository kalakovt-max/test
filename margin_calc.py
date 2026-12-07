import math

from aiogram import F
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from config import dp


class MarginStates(StatesGroup):
    editing = State()


MARGIN_FIELDS = {
    "purchase": ("🚗 Покупка автомобиля", "₽"),
    "sale": ("💵 Планируемая цена продажи", "₽"),
    "customs": ("🏛 Таможня", "₽"),
    "delivery": ("🚚 Доставка", "₽"),
    "repair": ("🔧 Ремонт и подготовка", "₽"),
    "other": ("📦 Прочие расходы", "₽"),
    "commission_pct": ("🤝 Комиссия", "%"),
    "tax_pct": ("🧾 Налог", "%"),
    "target_pct": ("🎯 Целевая маржа", "%"),
}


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
                    callback_data="calc:field:target_pct",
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
        "Нажми категорию, введи значение — оно сохранится.",
        "Поля можно заполнять в любом порядке.",
        "",
        "<b>Текущие данные:</b>",
    ]

    for key, (label, unit) in MARGIN_FIELDS.items():
        value = values.get(key)

        if value is None:
            if key == "target_pct":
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
            "Неуказанные расходы считаются равными 0 ₽.",
            "Комиссия и налог считаются от цены продажи.",
        ]
    )

    if notice:
        lines.extend(["", notice])

    await message.answer(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=margin_keyboard(),
    )


async def start_margin(
    message: Message,
    state: FSMContext,
) -> None:
    await state.clear()
    await state.set_state(MarginStates.editing)
    await state.update_data(
        margin_values={"target_pct": 15.0},
        awaiting_margin_field=None,
    )
    await show_margin_form(message, state)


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
        margin_values={"target_pct": 15.0},
        awaiting_margin_field=None,
    )
    await callback.answer("Форма очищена.")

    if isinstance(callback.message, Message):
        await show_margin_form(
            callback.message,
            state,
            "Форма очищена. Целевая маржа установлена на 15%.",
        )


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
            f"<code>{example}</code>.",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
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
            "Чтобы ввести значение, сначала нажми категорию.",
        )
        return

    value = parse_number(message.text or "")
    if value is None:
        await message.answer(
            "Введи число, например <code>250000</code> или "
            "<code>5</code>.",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        return

    label, unit = MARGIN_FIELDS[field]

    if unit == "%" and value > 100:
        await message.answer(
            "Процент должен быть от 0 до 100.",
            reply_markup=cancel_keyboard(),
        )
        return

    if field in ("purchase", "sale") and value <= 0:
        await message.answer(
            "Цена покупки и продажи должна быть больше нуля.",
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
            "Сначала укажи покупку и продажу.",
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
    target_pct = float(values.get("target_pct", 15.0))

    commission = sale * commission_pct / 100
    tax = sale * tax_pct / 100
    fixed_expenses = customs + delivery + repair + other
    total_costs = purchase + fixed_expenses + commission + tax
    profit = sale - total_costs

    margin_pct = profit / sale * 100
    roi_pct = profit / total_costs * 100 if total_costs else 0
    markup_pct = profit / purchase * 100 if purchase else 0

    fee_rate = (commission_pct + tax_pct) / 100
    if fee_rate < 1:
        break_even_sale = (
            purchase + fixed_expenses
        ) / (1 - fee_rate)
        break_even_text = format_rub(break_even_sale)
    else:
        break_even_text = "не рассчитывается: комиссия и налог ≥ 100%"

    max_purchase = (
        sale
        - fixed_expenses
        - commission
        - tax
        - sale * target_pct / 100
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
        f"{format_percent(target_pct)}: "
        f"<b>{max_purchase_text}</b>\n\n"
        "<i>Комиссия и налог рассчитываются от цены продажи. "
        "Проверь налоговую базу для своей сделки.</i>"
    )

    await callback.answer()

    if isinstance(callback.message, Message):
        await callback.message.answer(
            result,
            parse_mode="HTML",
            reply_markup=margin_result_keyboard(),
        )
