import asyncio
from collections import defaultdict
from decimal import Decimal
from html import escape
from uuid import UUID

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
import structlog

from bot.db.repositories import DebtRepository, GroupMemberRepository, UserRepository
from bot.keyboards import (
    CANCEL_KEYBOARD,
    MENU_KEYBOARD,
    payment_debts_keyboard,
    payment_keyboard,
    reminder_delay_keyboard,
    view_card_keyboard,
)
from bot.services.debts import DebtInputError, DebtService, parse_group_debt, split_amount

router = Router()
logger = structlog.get_logger()
GROUP_TYPES = {ChatType.GROUP, ChatType.SUPERGROUP}
REMINDER_DELAYS = {1800: "30 минут", 3600: "1 час", 86400: "1 день", 259200: "3 дня"}
DELIVERY_CONCURRENCY = 10
IDEMPOTENCY_CACHE_LIMIT = 4096
TELEGRAM_MESSAGE_LIMIT = 4096
reminder_tasks: set[asyncio.Task[None]] = set()
processed_group_updates: dict[tuple[int, int, str], None] = {}
processed_reminder_callbacks: dict[str, None] = {}
GROUP_HELP_TEXT = "\n".join(
    [
        "Доступные команды:",
        "/newdebt 200грн all — записать долг всем известным участникам группы.",
        "/newdebt 200грн @vasya123 @petya987 — записать долг выбранным участникам.",
        "/mydebts — показать ваши непогашенные долги.",
        "/delegka 1000грн all — разделить сумму между всеми известными участниками.",
        "/delegka 1000грн @vasya123 @vlad333 — разделить сумму между выбранными участниками.",
    ]
)


class DebtInput(StatesGroup):
    waiting_for_record = State()


async def restore_menu(message: Message, text: str) -> None:
    await message.answer(text, reply_markup=MENU_KEYBOARD)


def split_telegram_text(text: str, limit: int = TELEGRAM_MESSAGE_LIMIT) -> list[str]:
    chunks: list[str] = []
    remaining = text
    while len(remaining) > limit:
        split_at = remaining.rfind("\n", 0, limit + 1)
        if split_at <= 0:
            split_at = limit
        chunks.append(remaining[:split_at])
        remaining = remaining[split_at:]
        if remaining.startswith("\n"):
            remaining = remaining[1:]
    if remaining or not chunks:
        chunks.append(remaining)
    return chunks


def remember_once(cache: dict[object, None], key: object) -> bool:
    if key in cache:
        return False
    if len(cache) >= IDEMPOTENCY_CACHE_LIMIT:
        cache.pop(next(iter(cache)))
    cache[key] = None
    return True


def claim_group_update(message: Message, operation: str) -> bool:
    message_id = getattr(message, "message_id", None)
    if message_id is None:
        return True
    return remember_once(
        processed_group_updates,
        (int(message.chat.id), int(message_id), operation),
    )


async def find_users_by_ids(
    users: UserRepository, user_ids: list[object]
) -> dict[object, dict[str, object]]:
    batch_finder = getattr(users, "find_by_ids", None)
    if batch_finder is not None:
        return await batch_finder(user_ids)
    found = await asyncio.gather(*(users.find_by_id(user_id) for user_id in dict.fromkeys(user_ids)))
    return {user["id"] if "id" in user else user_id: user for user_id, user in zip(dict.fromkeys(user_ids), found) if user}


async def send_debt_list(
    message: Message, users: UserRepository, debts: DebtRepository, with_payment_button: bool = True
) -> None:
    person = message.from_user
    if person is None:
        return
    user = await users.find_by_telegram_id(person.id)
    if user is None:
        await message.answer("⚠️ Сначала отправьте /start.")
        return
    unpaid = await debts.get_unpaid_for_debtor(user["id"])
    if not unpaid:
        await message.answer("🎉 У вас нет непогашенных долгов!")
        return
    totals: dict[str, Decimal] = defaultdict(Decimal)
    lines = ["📋 Ваши непогашенные долги:"]
    creditors = await find_users_by_ids(users, [debt["creditor_id"] for debt in unpaid])
    for debt in unpaid:
        totals[str(debt["currency"])] += Decimal(str(debt["amount"]))
        creditor = creditors.get(debt["creditor_id"])
        label = f"@{creditor['username']}" if creditor and creditor.get("username") else "пользователя"
        lines.append(f"• {debt['amount']} {debt['currency']} от {label}")
    lines.append("\n💰 Итого: " + ", ".join(f"{total} {currency}" for currency, total in totals.items()))
    chunks = split_telegram_text("\n".join(lines))
    for index, chunk in enumerate(chunks):
        await message.answer(
            chunk,
            reply_markup=(
                payment_debts_keyboard()
                if with_payment_button and index == len(chunks) - 1
                else None
            ),
        )


def creditor_label(creditor: dict[str, object]) -> str:
    name = str(creditor.get("display_name") or creditor.get("name") or "Пользователь")
    username = creditor.get("username")
    return f"{name} @{username}" if username else name


def format_card_message(creditor: dict[str, object]) -> str:
    card_number = creditor.get("card_number")
    if not card_number:
        return "⚠️ Человек не указал свою карту"
    name = escape(str(creditor.get("display_name") or creditor.get("name") or "Пользователь"))
    username = creditor.get("username")
    username_label = f" @{escape(str(username))}" if username else ""
    return f"💳 Карта {name}{username_label}:\n\n<code>{escape(str(card_number))}</code>"


async def get_callback_debtor(
    callback: CallbackQuery, users: UserRepository
) -> dict[str, object] | None:
    if callback.from_user is None:
        return None
    return await users.find_by_telegram_id(callback.from_user.id)


@router.callback_query(F.data == "paydebts")
async def show_payment_creditors(
    callback: CallbackQuery, users: UserRepository, debts: DebtRepository
) -> None:
    if callback.message is None or callback.message.chat.type != ChatType.PRIVATE:
        await callback.answer()
        return
    debtor = await get_callback_debtor(callback, users)
    if debtor is None:
        await callback.answer("⚠️ Сначала отправьте /start.", show_alert=True)
        return
    unpaid = await debts.get_unpaid_for_debtor(debtor["id"])
    by_creditor: dict[object, list[dict[str, object]]] = defaultdict(list)
    for debt in unpaid:
        by_creditor[debt["creditor_id"]].append(debt)
    if not by_creditor:
        await callback.answer("🎉 У вас нет непогашенных долгов!", show_alert=True)
        return
    creditors = await find_users_by_ids(users, list(by_creditor))
    await callback.answer()
    for creditor_id, creditor_debts in by_creditor.items():
        creditor = creditors.get(creditor_id)
        if creditor is None:
            continue
        lines = [f"💸 Долги для {creditor_label(creditor)}:"]
        lines.extend(f"• {debt['amount']} {debt['currency']}" for debt in creditor_debts)
        await callback.message.answer("\n".join(lines), reply_markup=view_card_keyboard(creditor_id))


@router.callback_query(F.data.startswith("card:"))
async def show_creditor_card(
    callback: CallbackQuery, users: UserRepository, debts: DebtRepository
) -> None:
    if callback.data is None or callback.message is None or callback.message.chat.type != ChatType.PRIVATE:
        return
    try:
        creditor_id = UUID(callback.data.removeprefix("card:"))
    except ValueError:
        await callback.answer("⚠️ Некорректная кнопка.", show_alert=True)
        return
    debtor = await get_callback_debtor(callback, users)
    if debtor is None:
        await callback.answer("⚠️ Сначала отправьте /start.", show_alert=True)
        return
    unpaid = await debts.get_unpaid_for_debtor(debtor["id"])
    if not any(debt["creditor_id"] == creditor_id for debt in unpaid):
        await callback.answer("⚠️ Этот долг уже неактуален.", show_alert=True)
        return
    creditor = await users.find_by_id(creditor_id)
    if creditor is None:
        await callback.answer("⚠️ Данные человека не найдены.", show_alert=True)
        return
    await callback.answer()
    await callback.message.answer(format_card_message(creditor), parse_mode="HTML")


def format_reminder_text(creditor: dict[str, object], debts: list[dict[str, object]]) -> str:
    name = str(creditor["name"])
    if len(debts) == 1:
        debt = debts[0]
        return f"{name} напоминает вам про долг: {debt['amount']} {debt['currency']}"
    lines = [f"{name} напоминает про долги:"]
    lines.extend(f"• {debt['amount']} {debt['currency']}" for debt in debts)
    return "\n".join(lines)


async def send_reminders_for_creditor(
    bot: Bot, creditor: dict[str, object], users: UserRepository, debts: DebtRepository
) -> int:
    unpaid = await debts.get_unpaid_for_creditor(creditor["id"])
    by_debtor: dict[object, list[dict[str, object]]] = defaultdict(list)
    for debt in unpaid:
        by_debtor[debt["debtor_id"]].append(debt)

    debtors = await find_users_by_ids(users, list(by_debtor))
    semaphore = asyncio.Semaphore(DELIVERY_CONCURRENCY)

    async def deliver(debtor_id: object, debtor_debts: list[dict[str, object]]) -> bool:
        debtor = debtors.get(debtor_id)
        if debtor is None:
            return False
        try:
            async with semaphore:
                for chunk in split_telegram_text(format_reminder_text(creditor, debtor_debts)):
                    await bot.send_message(
                        chat_id=int(debtor["telegram_id"]),
                        text=chunk,
                    )
        except TelegramAPIError:
            logger.warning("reminder_delivery_failed", debtor_telegram_id=debtor["telegram_id"])
            return False
        return True

    results = await asyncio.gather(
        *(deliver(debtor_id, debtor_debts) for debtor_id, debtor_debts in by_debtor.items())
    )
    return sum(results)


async def delayed_reminder(
    delay: int, bot: Bot, creditor: dict[str, object], users: UserRepository, debts: DebtRepository
) -> None:
    await asyncio.sleep(delay)
    await send_reminders_for_creditor(bot, creditor, users, debts)


def schedule_reminder(
    delay: int, bot: Bot, creditor: dict[str, object], users: UserRepository, debts: DebtRepository
) -> None:
    task = asyncio.create_task(delayed_reminder(delay, bot, creditor, users, debts))
    reminder_tasks.add(task)
    task.add_done_callback(reminder_tasks.discard)


async def cancel_reminders() -> None:
    tasks = tuple(reminder_tasks)
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    reminder_tasks.clear()


async def notify_debtor(message: Message, debtor: dict[str, object], debt: dict[str, object]) -> bool:
    person = message.from_user
    if person is None:
        return False
    try:
        await message.bot.send_message(
            chat_id=int(debtor["telegram_id"]),
            text=(
                f"🔔 На вас записан долг: {debt['amount']} {debt['currency']} "
                f"от {person.full_name} @{person.username or person.id}"
            ),
        )
    except TelegramAPIError:
        logger.warning("debt_notification_failed", debtor_telegram_id=debtor["telegram_id"])
        return False
    return True


async def create_debts(
    message: Message,
    creditor: dict[str, object],
    recipients: list[dict[str, object]],
    amounts: list[Decimal],
    currency: str,
    debts: DebtRepository,
) -> tuple[list[dict[str, object]], int]:
    batch_creator = getattr(debts, "create_many", None)
    if batch_creator is not None:
        created = await batch_creator(
            [recipient["id"] for recipient in recipients], creditor["id"], amounts, currency
        )
    else:
        created = await asyncio.gather(
            *(
                debts.create_debt(recipient["id"], creditor["id"], amount, currency)
                for recipient, amount in zip(recipients, amounts, strict=True)
            )
        )

    semaphore = asyncio.Semaphore(DELIVERY_CONCURRENCY)

    async def notify(recipient: dict[str, object], debt: dict[str, object]) -> bool:
        async with semaphore:
            return await notify_debtor(message, recipient, debt)

    delivered = await asyncio.gather(
        *(notify(recipient, debt) for recipient, debt in zip(recipients, created, strict=True))
    )
    return created, sum(not result for result in delivered)


async def send_group_confirmations(
    message: Message,
    creditor: dict[str, object],
    recipients: list[dict[str, object]],
    created: list[dict[str, object]],
) -> None:
    for recipient, debt in zip(recipients, created, strict=True):
        label = f"@{recipient['username']}" if recipient.get("username") else str(recipient.get("phone", "пользователя"))
        try:
            await message.bot.send_message(
                chat_id=int(creditor["telegram_id"]),
                text=f"✅ Долг на {label} успешно записан",
                reply_markup=payment_keyboard(debt["id"]),
            )
        except TelegramAPIError:
            logger.warning(
                "group_confirmation_failed",
                creditor_telegram_id=creditor["telegram_id"],
            )


def format_group_debt_summary(created_count: int, undelivered_count: int) -> str:
    return f"✅ Записано долгов: {created_count}. Не доставлено уведомлений: {undelivered_count}."


async def resolve_group_recipients(
    message: Message,
    creditor: dict[str, object],
    groups: GroupMemberRepository,
    users: UserRepository,
    targets: tuple[str, ...],
    all_members: bool,
) -> list[dict[str, object]]:
    if all_members:
        member_rows = await groups.get_members(message.chat.id, creditor["id"])
        members = await find_users_by_ids(users, [member["user_id"] for member in member_rows])
        recipients = [members[member["user_id"]] for member in member_rows if member["user_id"] in members]
    else:
        recipients = await users.find_targets(targets)
        if len(recipients) != len(targets):
            raise DebtInputError("unknown group target")
    unique = {str(user["id"]): user for user in recipients if user["id"] != creditor["id"]}
    if not unique:
        raise DebtInputError("no group recipients")
    return list(unique.values())


@router.message(F.contact, F.chat.type == ChatType.PRIVATE)
async def save_phone(message: Message, users: UserRepository) -> None:
    person = message.from_user
    contact = message.contact
    if person is None or contact is None or contact.user_id != person.id:
        await message.answer("⚠️ Отправьте, пожалуйста, свой номер через кнопку.")
        return
    from bot.services.debts import normalize_phone

    try:
        phone = normalize_phone(contact.phone_number)
    except DebtInputError:
        await message.answer("⚠️ Не удалось распознать номер телефона.")
        return
    if await users.find_by_telegram_id(person.id) is None:
        await message.answer("⚠️ Сначала отправьте /start.")
        return
    await users.set_phone(person.id, phone)
    await message.answer("✅ Номер сохранён. Теперь вас можно указать по номеру телефона.", reply_markup=MENU_KEYBOARD)


@router.message(F.text == "➕ Записать долг", F.chat.type == ChatType.PRIVATE)
async def ask_for_debt(message: Message, state: FSMContext) -> None:
    await state.set_state(DebtInput.waiting_for_record)
    await message.answer(
        "✍️ Запишите долг: `200грн Влад @vlad222` или `200грн Влад +380501234567`",
        parse_mode="Markdown",
        reply_markup=CANCEL_KEYBOARD,
    )


@router.message(Command("newdebt"), F.chat.type == ChatType.PRIVATE)
async def command_new_debt_private(message: Message, state: FSMContext) -> None:
    await ask_for_debt(message, state)


@router.message(DebtInput.waiting_for_record, F.text == "❌ Отмена")
async def cancel_debt_entry(message: Message, state: FSMContext) -> None:
    await state.clear()
    await restore_menu(message, "❌ Запись долга отменена.")


@router.message(DebtInput.waiting_for_record, F.text)
async def record_debt(message: Message, state: FSMContext, users: UserRepository, debts: DebtRepository) -> None:
    person = message.from_user
    if person is None or message.text is None:
        return
    creditor = await users.find_by_telegram_id(person.id)
    if creditor is None:
        await state.clear()
        await restore_menu(message, "⚠️ Сначала отправьте /start.")
        return
    try:
        result = await DebtService(users, debts).record_debt(creditor, message.text)
    except DebtInputError:
        await state.clear()
        await restore_menu(message, "⚠️ Неверный формат. Используйте @username или номер +380...")
        return
    await state.clear()
    if result.debt is None or result.debtor is None:
        await restore_menu(message, "⚠️ Человек не зарегистрирован в боте!")
        return
    debtor = result.debtor
    debt = result.debt
    recipient_label = f"@{debtor['username']}" if debtor.get("username") else debtor.get("phone", "пользователя")
    await message.answer(
        f"✅ Долг на {recipient_label} успешно записан",
        reply_markup=payment_keyboard(debt["id"]),
    )
    delivered = await notify_debtor(message, debtor, debt)
    if not delivered:
        await message.answer("⚠️ Долг записан, но уведомление должнику не доставлено.")
    await message.answer("🏠 Главное меню", reply_markup=MENU_KEYBOARD)


@router.message(F.text == "📋 Проверить мои долги", F.chat.type == ChatType.PRIVATE)
async def list_debts(message: Message, users: UserRepository, debts: DebtRepository) -> None:
    await send_debt_list(message, users, debts)


@router.message(Command("mydebts"))
async def command_my_debts(message: Message, users: UserRepository, debts: DebtRepository) -> None:
    await send_debt_list(message, users, debts, with_payment_button=message.chat.type == ChatType.PRIVATE)


async def send_sent_debts(message: Message, users: UserRepository, debts: DebtRepository) -> None:
    person = message.from_user
    if person is None:
        return
    creditor = await users.find_by_telegram_id(person.id)
    if creditor is None:
        await message.answer("⚠️ Сначала отправьте /start.")
        return
    unpaid = await debts.get_unpaid_for_creditor(creditor["id"])
    if not unpaid:
        await message.answer("🎉 У вас нет отправленных непогашенных долгов!")
        return
    debtors = await find_users_by_ids(users, [debt["debtor_id"] for debt in unpaid])
    for debt in unpaid:
        debtor = debtors.get(debt["debtor_id"])
        label = creditor_label(debtor) if debtor else "пользователю"
        await message.answer(
            f"📤 Ты отправил долг {debt['amount']} {debt['currency']} {label}",
            reply_markup=payment_keyboard(debt["id"]),
        )


@router.message(F.text == "📤 Посмотреть отправленные долги", F.chat.type == ChatType.PRIVATE)
async def list_sent_debts(message: Message, users: UserRepository, debts: DebtRepository) -> None:
    await send_sent_debts(message, users, debts)


async def get_creditor_for_reminder(message: Message, users: UserRepository) -> dict[str, object] | None:
    if message.from_user is None:
        return None
    return await users.find_by_telegram_id(message.from_user.id)


@router.message(F.text == "Напомнить", F.chat.type == ChatType.PRIVATE)
async def remind_now(message: Message, users: UserRepository, debts: DebtRepository) -> None:
    creditor = await get_creditor_for_reminder(message, users)
    if creditor is None:
        await message.answer("⚠️ Сначала отправьте /start.")
        return
    if not await debts.get_unpaid_for_creditor(creditor["id"]):
        await message.answer("🎉 У вас нет непогашенных долгов, о которых нужно напомнить.")
        return
    delivered = await send_reminders_for_creditor(message.bot, creditor, users, debts)
    await message.answer(f"✅ Напоминания отправлены: {delivered}.")


@router.message(F.text == "Напомнить через...", F.chat.type == ChatType.PRIVATE)
async def ask_reminder_delay(message: Message, users: UserRepository, debts: DebtRepository) -> None:
    creditor = await get_creditor_for_reminder(message, users)
    if creditor is None:
        await message.answer("⚠️ Сначала отправьте /start.")
        return
    if not await debts.get_unpaid_for_creditor(creditor["id"]):
        await message.answer("🎉 У вас нет непогашенных долгов, о которых нужно напомнить.")
        return
    await message.answer("Выберите через сколько напомнить про долги:", reply_markup=reminder_delay_keyboard())


@router.message(Command("newdebt"), F.chat.type.in_(GROUP_TYPES))
async def command_new_debt(
    message: Message,
    command: CommandObject,
    users: UserRepository,
    debts: DebtRepository,
    groups: GroupMemberRepository,
) -> None:
    person = message.from_user
    if person is None or not command.args:
        await message.answer("⚠️ Формат: /newdebt 200грн all или /newdebt 200грн @vasya123 @petya987")
        return
    if not claim_group_update(message, "newdebt"):
        return
    creditor = await users.find_by_telegram_id(person.id)
    if creditor is None:
        await message.answer("⚠️ Сначала зарегистрируйтесь через /start.")
        return
    try:
        parsed = parse_group_debt(command.args)
        recipients = await resolve_group_recipients(message, creditor, groups, users, parsed.targets, parsed.all_members)
    except DebtInputError:
        await message.answer("⚠️ Не найдены получатели. Используйте зарегистрированных участников группы.")
        return
    created, undelivered = await create_debts(message, creditor, recipients, [parsed.amount] * len(recipients), parsed.currency, debts)
    await send_group_confirmations(message, creditor, recipients, created)
    await message.answer(format_group_debt_summary(len(created), undelivered))


@router.message(Command("delegka"), F.chat.type.in_(GROUP_TYPES))
async def command_delegka(
    message: Message,
    command: CommandObject,
    users: UserRepository,
    debts: DebtRepository,
    groups: GroupMemberRepository,
) -> None:
    person = message.from_user
    if person is None or not command.args:
        await message.answer("⚠️ Формат: /delegka 1000грн all или /delegka 1000грн @vasya123 @vlad333")
        return
    if not claim_group_update(message, "delegka"):
        return
    creditor = await users.find_by_telegram_id(person.id)
    if creditor is None:
        await message.answer("⚠️ Сначала зарегистрируйтесь через /start.")
        return
    try:
        parsed = parse_group_debt(command.args)
        recipients = await resolve_group_recipients(message, creditor, groups, users, parsed.targets, parsed.all_members)
        shares = split_amount(parsed.amount, len(recipients))
    except DebtInputError:
        await message.answer("⚠️ Не найдены получатели. Используйте зарегистрированных участников группы.")
        return
    created, undelivered = await create_debts(message, creditor, recipients, shares, parsed.currency, debts)
    await send_group_confirmations(message, creditor, recipients, created)
    await message.answer(format_group_debt_summary(len(created), undelivered))


@router.message(Command("help"), F.chat.type.in_(GROUP_TYPES))
async def command_help(message: Message) -> None:
    await message.answer(GROUP_HELP_TEXT)


@router.callback_query(F.data.startswith("pay:"))
async def pay_debt(callback: CallbackQuery, users: UserRepository, debts: DebtRepository) -> None:
    if callback.from_user is None or callback.data is None:
        return
    try:
        debt_id = UUID(callback.data.removeprefix("pay:"))
    except ValueError:
        await callback.answer("⚠️ Некорректная кнопка.", show_alert=True)
        return
    creditor = await users.find_by_telegram_id(callback.from_user.id)
    if creditor is None:
        await callback.answer("⚠️ Сначала отправьте /start.", show_alert=True)
        return
    debt = await debts.mark_paid(debt_id, creditor["id"])
    if debt is None:
        await callback.answer("⚠️ Погасить долг может только тот, кто его записал, или он уже погашен.", show_alert=True)
        return
    await callback.answer("✅ Долг погашен!")
    if callback.message:
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except TelegramAPIError:
            logger.warning("payment_message_edit_failed", debt_id=str(debt_id))
        try:
            await callback.message.answer("✅ Долг отмечен как погашенный.")
        except TelegramAPIError:
            logger.warning("payment_confirmation_failed", debt_id=str(debt_id))
    debtor = await users.find_by_id(debt["debtor_id"])
    if debtor:
        try:
            await callback.bot.send_message(
                chat_id=int(debtor["telegram_id"]),
                text=f"✅ Ваш долг {debt['amount']} {debt['currency']} от {callback.from_user.full_name} @{callback.from_user.username or callback.from_user.id} успешно погашен!",
            )
        except TelegramAPIError:
            logger.warning("payment_notification_failed", debtor_telegram_id=debtor["telegram_id"])
    logger.info("debt_paid", debt_id=str(debt_id), creditor_telegram_id=callback.from_user.id)


@router.callback_query(F.data.startswith("remind:"))
async def schedule_debt_reminder(callback: CallbackQuery, users: UserRepository, debts: DebtRepository) -> None:
    if callback.data is None or callback.message is None or callback.message.chat.type != ChatType.PRIVATE:
        return
    try:
        delay = int(callback.data.removeprefix("remind:"))
    except ValueError:
        await callback.answer("⚠️ Некорректная кнопка.", show_alert=True)
        return
    delay_label = REMINDER_DELAYS.get(delay)
    if delay_label is None or callback.from_user is None:
        await callback.answer("⚠️ Некорректная кнопка.", show_alert=True)
        return
    creditor = await users.find_by_telegram_id(callback.from_user.id)
    if creditor is None:
        await callback.answer("⚠️ Сначала отправьте /start.", show_alert=True)
        return
    callback_id = getattr(callback, "id", None)
    if callback_id is not None and not remember_once(processed_reminder_callbacks, str(callback_id)):
        await callback.answer("✅ Напоминание уже запланировано.")
        return
    schedule_reminder(delay, callback.bot, creditor, users, debts)
    await callback.answer("✅ Напоминание запланировано.")
    await callback.message.answer(f"✅ Напоминание будет отправлено через {delay_label}.")
