from pathlib import Path

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, FSInputFile, Message
import structlog

from bot.config import Settings
from bot.db.repositories import UserRepository
from bot.keyboards import MENU_KEYBOARD, registration_keyboard

router = Router()
logger = structlog.get_logger()

PROJECT_ROOT = Path(__file__).resolve().parents[2]
START_IMAGE_PATH = PROJECT_ROOT / "bot" / "assets" / "debtly-start.png"
POLICY_PATH = PROJECT_ROOT / "docs" / "privacy-policy.md"
POLICY_TEXT = POLICY_PATH.read_text(encoding="utf-8")
START_CAPTION = (
    "Debtly помогает учитывать личные и групповые долги: добавляйте записи, "
    "смотрите баланс и отмечайте оплату."
)


class Registration(StatesGroup):
    waiting_for_name = State()
    waiting_for_card = State()


@router.message(CommandStart())
async def start(message: Message, users: UserRepository, settings: Settings) -> None:
    person = message.from_user
    if person is None:
        return
    name = " ".join(filter(None, [person.first_name, person.last_name]))
    await users.upsert_user(person.id, name, person.username)
    await message.answer_photo(
        FSInputFile(START_IMAGE_PATH),
        caption=START_CAPTION,
        reply_markup=registration_keyboard(settings.privacy_policy_url),
    )
    logger.info("user_started", telegram_id=person.id)


@router.message(Command("privacy"))
async def privacy(message: Message) -> None:
    for index in range(0, len(POLICY_TEXT), 4096):
        await message.answer(POLICY_TEXT[index : index + 4096])


@router.callback_query(F.data == "register")
async def begin_registration(callback: CallbackQuery, state: FSMContext) -> None:
    if callback.message is None or callback.message.chat.type != ChatType.PRIVATE:
        await callback.answer()
        return
    await state.set_state(Registration.waiting_for_name)
    await callback.message.answer("👤 Укажите ваше имя:")
    await callback.answer()


@router.message(Registration.waiting_for_name, F.text)
async def receive_registration_name(message: Message, state: FSMContext) -> None:
    display_name = message.text.strip()
    if len(display_name) > 255:
        await message.answer("⚠️ Имя не должно превышать 255 символов. Укажите ваше имя:")
        return
    if not display_name:
        await message.answer("⚠️ Имя не должно быть пустым. Укажите ваше имя:")
        return
    await state.update_data(display_name=display_name)
    await state.set_state(Registration.waiting_for_card)
    await message.answer("💳 Укажите номер карты:")


@router.message(Registration.waiting_for_card, F.text)
async def receive_registration_card(
    message: Message, state: FSMContext, users: UserRepository
) -> None:
    person = message.from_user
    card_number = message.text.strip()
    if person is None:
        return
    if len(card_number) > 64:
        await message.answer("⚠️ Номер карты не должен превышать 64 символа. Укажите номер карты:")
        return
    if not card_number:
        await message.answer("⚠️ Номер карты не должен быть пустым. Укажите номер карты:")
        return
    data = await state.get_data()
    await users.set_payment_details(person.id, str(data["display_name"]), card_number)
    await state.clear()
    await message.answer("✅ Данные сохранены!", reply_markup=MENU_KEYBOARD)
