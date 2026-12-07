import asyncio
import sys
import aiohttp
from aiogram import F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from config import (
    bot,
    dp,
    ADMIN_USER_ID,
    CREDITS_URL,
    REEF_API_KEY,
)

import margin_calc
import search_drom
import search_avito
import vehicle_check


# ---------- Главное меню ----------

def main_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🚘 Автопомощник",
                    callback_data="menu:assistant",
                )
            ],
            [
                InlineKeyboardButton(
                    text="💡 Советы и помощь",
                    callback_data="menu:tips",
                )
            ],
            [
                InlineKeyboardButton(
                    text="📘 Информация о боте",
                    callback_data="menu:about",
                )
            ],
        ]
    )


def assistant_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🚘 Поиск Drom",
                    callback_data="menu:drom",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🚙 Поиск Avito",
                    callback_data="menu:avito",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔎 Проверка автомобиля",
                    callback_data="menu:vehicle",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🧮 Калькулятор сделки",
                    callback_data="menu:margin",
                )
            ],
            [
                InlineKeyboardButton(
                    text="⬅️ Назад",
                    callback_data="menu:home",
                )
            ],
        ]
    )


# ---------- Команды ----------

@dp.message(Command("start"))
async def start_command(
    message: Message,
    state: FSMContext,
) -> None:
    await state.clear()

    await message.answer(
        "🚘 <b>Добро пожаловать в Авто-помощник</b>\n\n"
        "Я могу помочь вам:\n"
        "• искать автомобили на Drom и Avito;\n"
        "• выполнить проверки автомобиля через Apipoint;\n"
        "• подобрать объявления по марке, модели и региону;\n"
        "• установить максимальную цену поиска;\n"
        "• рассчитать расходы и прибыль по сделке;\n"
        "• получить важные советы перед покупкой.\n\n"
        "<b>Выберите раздел:</b>",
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


@dp.message(Command("reefcredits"))
async def reef_credits_command(message: Message) -> None:
    await send_credits(message)


# ---------- Кнопки главного меню ----------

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


@dp.callback_query(F.data == "menu:assistant")
async def open_assistant(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await state.clear()
    await callback.answer()

    if isinstance(callback.message, Message):
        await callback.message.answer(
            "🚘 <b>Автопомощник</b>\n\n"
            "Выберите нужный инструмент:",
            parse_mode="HTML",
            reply_markup=assistant_keyboard(),
        )


@dp.callback_query(F.data == "menu:vehicle")
async def open_vehicle_checks(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await callback.answer()
    await state.clear()
    if isinstance(callback.message, Message):
        await callback.message.answer(
            "🚘 <b>Проверка автомобиля</b>\n\n"
            "Выберите категорию. Запросы оплачиваются с баланса Apipoint:",
            parse_mode="HTML",
            reply_markup=vehicle_check.category_keyboard(),
        )


@dp.callback_query(F.data == "menu:tips")
async def open_tips(callback: CallbackQuery) -> None:
    await callback.answer()

    if isinstance(callback.message, Message):
        await callback.message.answer(
            "💡 <b>Важные советы перед покупкой автомобиля</b>\n\n"
            "1. Проверьте VIN и историю автомобиля.\n"
            "2. Проверьте номер кузова и отсутствие расхождений.\n"
            "3. Проверьте залог, ДТП, аресты и ограничения ГИБДД.\n"
            "4. Закажите независимый технический осмотр.\n"
            "5. Проверьте двигатель, АКПП, подвеску и электрику.\n"
            "6. Осмотрите кузов на заварку и перекраску.\n"
            "7. Проверьте пробег по историям ТО и сервисам.\n"
            "8. Не вносите предоплату без договора и документов.\n"
            "9. Учтите доставку, налог, ОСАГО и ремонт.\n"
            "10. Торгуйтесь только после выявления недостатков.\n\n"
            "Перед покупкой полезно проконсультироваться "
            "с независимым автомехаником.",
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )


@dp.callback_query(F.data == "menu:about")
async def open_about(callback: CallbackQuery) -> None:
    await callback.answer()

    if isinstance(callback.message, Message):
        await callback.message.answer(
            "📘 <b>О боте</b>\n\n"
            "Авто-помощник объединяет поиск объявлений "
            "на Drom и Avito с проверками Apipoint и калькулятором сделки.\n\n"
            "<b>Возможности:</b>\n"
            "• поиск по марке и модели;\n"
            "• проверки VIN, ДТП, пробега и ГИБДД;\n"
            "• выбор региона;\n"
            "• ограничение максимальной цены;\n"
            "• расчёт прибыли, маржи и ROI;\n"
            "• советы перед покупкой автомобиля.\n\n"
            "Данные получаются из ReefAPI и Apipoint и могут обновляться.",
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )


@dp.callback_query(F.data == "menu:margin")
async def menu_margin(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await callback.answer()

    if isinstance(callback.message, Message):
        await margin_calc.start_margin(callback.message, state)


@dp.callback_query(F.data == "menu:help")
async def menu_help(callback: CallbackQuery) -> None:
    await callback.answer()

    if isinstance(callback.message, Message):
        await show_help(callback.message)


@dp.callback_query(F.data == "menu:credits")
async def menu_credits(callback: CallbackQuery) -> None:
    await callback.answer()

    if isinstance(callback.message, Message):
        await send_credits(callback.message)


# ---------- Инструкция ----------

async def show_help(message: Message) -> None:
    await message.answer(
        "📘 <b>Инструкция</b>\n\n"
        "<b>Автопомощник</b>\n"
        "Нажмите «Автопомощник», затем выберите Drom, Avito, "
        "проверку автомобиля или калькулятор сделки.\n\n"
        "<b>Проверка автомобиля</b>\n"
        "Выберите категорию и отправьте VIN, госномер или другой параметр.\n\n"
        "<b>Drom</b>\n"
        "Выберите марку, модель, регион и максимальную цену.\n\n"
        "<b>Avito</b>\n"
        "Выберите марку и модель, регион и максимальную цену.\n\n"
        "<b>Калькулятор</b>\n"
        "Заполните цену покупки и цену продажи. Остальные "
        "расходы можно добавить или оставить нулевыми.",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


# ---------- Баланс ReefAPI ----------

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

                status = response.status

        if not isinstance(result, dict):
            await message.answer("ReefAPI вернул неожиданный ответ.")
            return

        if status != 200 or not result.get("ok"):
            error = result.get("error")

            if isinstance(error, dict):
                await message.answer(
                    "Ошибка ReefAPI: "
                    f"{error.get('message', 'Запрос не выполнен')}"
                )
            else:
                await message.answer(
                    f"ReefAPI вернул HTTP {status}"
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


# ---------- Запуск бота ----------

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
        sys.exit(0)
