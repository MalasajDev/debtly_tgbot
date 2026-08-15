import pytest

from bot.handlers.debts import GROUP_HELP_TEXT, format_reminder_text, send_reminders_for_creditor
from bot.keyboards import reminder_delay_keyboard


def test_format_reminder_text_for_one_debt() -> None:
    text = format_reminder_text(
        {"name": "Наталья", "username": "nataliya"},
        [{"amount": "200", "currency": "грн"}],
    )

    assert text == "Наталья напоминает вам про долг: 200 грн"


def test_format_reminder_text_for_many_debts() -> None:
    text = format_reminder_text(
        {"name": "Наталия", "username": None},
        [{"amount": "200", "currency": "грн"}, {"amount": "10", "currency": "$"}],
    )

    assert text == "Наталия напоминает про долги:\n• 200 грн\n• 10 $"


def test_reminder_delay_keyboard_has_two_rows_of_two_buttons() -> None:
    keyboard = reminder_delay_keyboard()

    assert [[button.text for button in row] for row in keyboard.inline_keyboard] == [
        ["30 минут", "1 час"],
        ["1 день", "3 дня"],
    ]
    assert [[button.callback_data for button in row] for row in keyboard.inline_keyboard] == [
        ["remind:1800", "remind:3600"],
        ["remind:86400", "remind:259200"],
    ]


def test_group_help_lists_supported_commands() -> None:
    assert "/newdebt 200грн all" in GROUP_HELP_TEXT
    assert "/mydebts" in GROUP_HELP_TEXT
    assert "/delegka 1000грн all" in GROUP_HELP_TEXT


class FakeUsers:
    def __init__(self, debtors: dict[str, dict[str, object]]) -> None:
        self.debtors = debtors

    async def find_by_id(self, user_id: str) -> dict[str, object] | None:
        return self.debtors.get(user_id)


class FakeDebts:
    def __init__(self, unpaid: list[dict[str, object]]) -> None:
        self.unpaid = unpaid

    async def get_unpaid_for_creditor(self, creditor_id: str) -> list[dict[str, object]]:
        assert creditor_id == "creditor"
        return self.unpaid


class FakeBot:
    def __init__(self) -> None:
        self.messages: list[dict[str, object]] = []

    async def send_message(self, **message: object) -> None:
        self.messages.append(message)


@pytest.mark.asyncio
async def test_send_reminders_groups_debts_by_debtor() -> None:
    bot = FakeBot()
    users = FakeUsers(
        {
            "debtor-1": {"telegram_id": 10},
            "debtor-2": {"telegram_id": 20},
        }
    )
    debts = FakeDebts(
        [
            {"debtor_id": "debtor-1", "amount": "200", "currency": "грн"},
            {"debtor_id": "debtor-1", "amount": "10", "currency": "$"},
            {"debtor_id": "debtor-2", "amount": "5", "currency": "€"},
        ]
    )

    delivered = await send_reminders_for_creditor(
        bot, {"id": "creditor", "name": "Наталья"}, users, debts
    )

    assert delivered == 2
    assert bot.messages == [
        {"chat_id": 10, "text": "Наталья напоминает про долги:\n• 200 грн\n• 10 $"},
        {"chat_id": 20, "text": "Наталья напоминает вам про долг: 5 €"},
    ]


@pytest.mark.asyncio
async def test_send_reminders_returns_zero_when_no_unpaid_debts() -> None:
    delivered = await send_reminders_for_creditor(
        FakeBot(), {"id": "creditor", "name": "Наталья"}, FakeUsers({}), FakeDebts([])
    )

    assert delivered == 0
