from uuid import UUID

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup


MENU_KEYBOARD = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="➕ Записать долг"), KeyboardButton(text="📋 Проверить мои долги")],
        [KeyboardButton(text="📤 Посмотреть отправленные долги")],
        [KeyboardButton(text="Напомнить"), KeyboardButton(text="Напомнить через...")],
        [KeyboardButton(text="📱 Поделиться номером", request_contact=True)],
    ],
    resize_keyboard=True,
)

CANCEL_KEYBOARD = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="❌ Отмена")]],
    resize_keyboard=True,
)


def payment_keyboard(debt_id: UUID) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="✅ Долг погашен!", callback_data=f"pay:{debt_id}")]]
    )


def registration_keyboard(privacy_policy_url: str | None = None) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text="📝 Зарегистрироваться", callback_data="register")]]
    if privacy_policy_url:
        rows.append(
            [
                InlineKeyboardButton(
                    text="🔒 Политика конфиденциальности",
                    url=privacy_policy_url,
                )
            ]
        )
    return InlineKeyboardMarkup(
        inline_keyboard=rows
    )


def payment_debts_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="💳 Оплатить долги", callback_data="paydebts")]]
    )


def view_card_keyboard(creditor_id: UUID) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="👀 Посмотреть карту", callback_data=f"card:{creditor_id}")]]
    )


def reminder_delay_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="30 минут", callback_data="remind:1800"),
                InlineKeyboardButton(text="1 час", callback_data="remind:3600"),
            ],
            [
                InlineKeyboardButton(text="1 день", callback_data="remind:86400"),
                InlineKeyboardButton(text="3 дня", callback_data="remind:259200"),
            ],
        ]
    )
