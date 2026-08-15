from decimal import Decimal
from uuid import uuid4

import pytest

import bot.handlers.debts as debt_handlers
import bot.main as bot_main
from bot.services.debts import normalize_phone, parse_group_debt


def test_normalize_phone_accepts_e164_digits_without_plus() -> None:
    assert normalize_phone("380 (50) 123-45-67") == "+380501234567"


def test_parse_group_debt_uses_all_members_when_targets_are_omitted() -> None:
    debt = parse_group_debt("1000грн")

    assert debt.amount == Decimal("1000")
    assert debt.currency == "грн"
    assert debt.all_members is True
    assert debt.targets == ()


def test_bot_command_list_exposes_group_debt_commands() -> None:
    commands = {command.command: command.description for command in bot_main.bot_commands()}

    assert commands["newdebt"] == "200грн all — записать долг всем известным участникам группы"
    assert commands["delegka"] == "1000грн all — разделить сумму между всеми известными участниками"
    assert commands["mydebts"] == "Показать ваши непогашенные долги"


class FakeMessage:
    def __init__(self) -> None:
        self.answers: list[dict[str, object]] = []
        self.bot = FakeBot()

    async def answer(self, text: str, **kwargs: object) -> None:
        self.answers.append({"text": text, **kwargs})


class FakeBot:
    def __init__(self) -> None:
        self.messages: list[dict[str, object]] = []

    async def send_message(self, **kwargs: object) -> None:
        self.messages.append(kwargs)


@pytest.mark.asyncio
async def test_group_debt_creation_sends_creditor_private_confirmation_for_each_debt() -> None:
    message = FakeMessage()
    debts = [
        {"id": uuid4(), "amount": Decimal("200"), "currency": "грн"},
        {"id": uuid4(), "amount": Decimal("300"), "currency": "грн"},
    ]
    recipients = [{"username": "vnchernysh"}, {"username": None, "phone": "+380501234567"}]

    await debt_handlers.send_group_confirmations(message, {"telegram_id": 10}, recipients, debts)

    assert message.answers == []
    assert [sent["text"] for sent in message.bot.messages] == [
        "✅ Долг на @vnchernysh успешно записан",
        "✅ Долг на +380501234567 успешно записан",
    ]
    assert all(sent["chat_id"] == 10 for sent in message.bot.messages)
    assert all(sent["reply_markup"].inline_keyboard[0][0].text == "✅ Долг погашен!" for sent in message.bot.messages)


def test_group_summary_reports_recorded_debts_and_delivery_count() -> None:
    assert debt_handlers.format_group_debt_summary(1, 0) == "✅ Записано долгов: 1. Не доставлено уведомлений: 0."
