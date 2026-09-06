import asyncio
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError

import bot.handlers.debts as debt_handlers
import bot.handlers.start as start_handlers
from bot.services.debts import DebtInputError, parse_debt_input, parse_group_debt, split_amount


class SimulatedTelegramFailure(TelegramAPIError):
    def __init__(self, message: str = "simulated Telegram failure") -> None:
        Exception.__init__(self, message)


class FakeState:
    def __init__(self, data: dict[str, object] | None = None) -> None:
        self.data = data or {}
        self.states: list[object] = []
        self.cleared = False

    async def set_state(self, state: object) -> None:
        self.states.append(state)

    async def update_data(self, **values: object) -> None:
        self.data.update(values)

    async def get_data(self) -> dict[str, object]:
        return self.data

    async def clear(self) -> None:
        self.cleared = True


class AnswerMessage:
    def __init__(self, text: str, user_id: int = 100, chat_type: str = ChatType.PRIVATE) -> None:
        self.text = text
        self.from_user = SimpleNamespace(
            id=user_id,
            full_name="Test User",
            first_name="Test",
            last_name="User",
            username="test_user",
        )
        self.chat = SimpleNamespace(id=-100, type=chat_type)
        self.answers: list[dict[str, object]] = []

    async def answer(self, text: str, **kwargs: object) -> None:
        self.answers.append({"text": text, **kwargs})


@pytest.mark.parametrize(
    "parser,value",
    [
        (parse_debt_input, "10000000000грн Получатель @target1"),
        (parse_group_debt, "10000000000грн all"),
        (parse_debt_input, f"1{'€' * 17} Получатель @target1"),
        (parse_group_debt, f"1{'€' * 17} all"),
    ],
)
def test_input_rejects_values_that_do_not_fit_database_schema(parser, value: str) -> None:
    """Accepted input must fit Numeric(12,2) and String(16), not crash at INSERT."""
    with pytest.raises(DebtInputError):
        parser(value)


def test_delegka_rejects_amount_that_would_create_zero_value_debts() -> None:
    """Every recorded share must remain a positive debt."""
    with pytest.raises(DebtInputError):
        split_amount(Decimal("0.01"), 2)


@pytest.mark.asyncio
async def test_registration_rejects_display_name_longer_than_database_column() -> None:
    state = FakeState()
    message = AnswerMessage("N" * 256)

    await start_handlers.receive_registration_name(message, state)

    assert not state.states
    assert "255" in message.answers[-1]["text"]


@pytest.mark.asyncio
async def test_registration_rejects_card_longer_than_database_column() -> None:
    class Users:
        def __init__(self) -> None:
            self.calls: list[tuple[object, ...]] = []

        async def set_payment_details(self, *args: object) -> None:
            self.calls.append(args)

    users = Users()
    state = FakeState({"display_name": "Test"})
    message = AnswerMessage("1" * 65)

    await start_handlers.receive_registration_card(message, state, users)

    assert users.calls == []
    assert state.cleared is False
    assert "64" in message.answers[-1]["text"]


@pytest.mark.asyncio
async def test_private_debt_reports_when_debtor_notification_failed() -> None:
    debtor_id = uuid4()

    class Users:
        async def find_by_telegram_id(self, telegram_id: int) -> dict[str, object]:
            return {"id": uuid4(), "telegram_id": telegram_id}

        async def find_by_username(self, username: str) -> dict[str, object]:
            return {"id": debtor_id, "telegram_id": 200, "username": username}

    class Debts:
        async def create_debt(self, **values: object) -> dict[str, object]:
            return {"id": uuid4(), **values}

    class FailingBot:
        async def send_message(self, **kwargs: object) -> None:
            raise SimulatedTelegramFailure()

    message = AnswerMessage("10грн Получатель @target1")
    message.bot = FailingBot()

    await debt_handlers.record_debt(message, FakeState(), Users(), Debts())

    assert any("не достав" in str(answer["text"]).lower() for answer in message.answers)


class GroupUsers:
    def __init__(self) -> None:
        self.creditor_id = uuid4()
        self.recipient_id = uuid4()

    async def find_by_telegram_id(self, telegram_id: int) -> dict[str, object]:
        return {"id": self.creditor_id, "telegram_id": telegram_id}

    async def find_targets(self, targets: tuple[str, ...]) -> list[dict[str, object]]:
        return [{"id": self.recipient_id, "telegram_id": 200, "username": targets[0]}]


class GroupDebts:
    def __init__(self) -> None:
        self.create_many_calls = 0

    async def create_many(
        self,
        debtor_ids: list[object],
        creditor_id: object,
        amounts: list[Decimal],
        currency: str,
    ) -> list[dict[str, object]]:
        self.create_many_calls += 1
        return [
            {"id": uuid4(), "debtor_id": debtor_id, "amount": amount, "currency": currency}
            for debtor_id, amount in zip(debtor_ids, amounts, strict=True)
        ]


class GroupsUnused:
    async def get_members(self, *args: object) -> list[dict[str, object]]:
        raise AssertionError("explicit target must not query all members")


class GroupBot:
    def __init__(self, failing_chat_id: int | None = None) -> None:
        self.failing_chat_id = failing_chat_id
        self.messages: list[dict[str, object]] = []

    async def send_message(self, **kwargs: object) -> None:
        if kwargs["chat_id"] == self.failing_chat_id:
            raise SimulatedTelegramFailure()
        self.messages.append(kwargs)


@pytest.mark.asyncio
async def test_group_debt_still_reports_committed_result_when_creditor_dm_fails() -> None:
    users = GroupUsers()
    debts = GroupDebts()
    message = AnswerMessage("", user_id=100, chat_type=ChatType.GROUP)
    message.bot = GroupBot(failing_chat_id=100)

    await debt_handlers.command_new_debt(
        message,
        SimpleNamespace(args="10грн @target1"),
        users,
        debts,
        GroupsUnused(),
    )

    assert any(str(answer["text"]).startswith("✅ Записано долгов: 1") for answer in message.answers)


@pytest.mark.asyncio
async def test_duplicate_group_update_does_not_create_duplicate_debts() -> None:
    users = GroupUsers()
    debts = GroupDebts()
    message = AnswerMessage("", user_id=100, chat_type=ChatType.GROUP)
    message.message_id = 777
    message.bot = GroupBot()
    command = SimpleNamespace(args="10грн @target1")

    await asyncio.gather(
        debt_handlers.command_new_debt(message, command, users, debts, GroupsUnused()),
        debt_handlers.command_new_debt(message, command, users, debts, GroupsUnused()),
    )

    assert debts.create_many_calls == 1


@pytest.mark.asyncio
async def test_debt_list_is_split_before_telegram_message_limit() -> None:
    creditor_id = uuid4()

    class Users:
        async def find_by_telegram_id(self, telegram_id: int) -> dict[str, object]:
            return {"id": "debtor", "telegram_id": telegram_id}

        async def find_by_ids(self, user_ids: list[object]) -> dict[object, dict[str, object]]:
            return {creditor_id: {"id": creditor_id, "username": "creditor"}}

    class Debts:
        async def get_unpaid_for_debtor(self, debtor_id: object) -> list[dict[str, object]]:
            return [
                {"creditor_id": creditor_id, "amount": Decimal("1234567890.12"), "currency": "грн"}
                for _ in range(300)
            ]

    class LimitedMessage(AnswerMessage):
        async def answer(self, text: str, **kwargs: object) -> None:
            if len(text) > 4096:
                raise SimulatedTelegramFailure("message is too long")
            await super().answer(text, **kwargs)

    message = LimitedMessage("")

    await debt_handlers.send_debt_list(message, Users(), Debts())

    assert len(message.answers) > 1
    assert all(len(str(answer["text"])) <= 4096 for answer in message.answers)


@pytest.mark.asyncio
async def test_reminder_is_split_before_telegram_message_limit() -> None:
    class Users:
        async def find_by_ids(self, user_ids: list[object]) -> dict[object, dict[str, object]]:
            return {"debtor": {"id": "debtor", "telegram_id": 200}}

    class Debts:
        async def get_unpaid_for_creditor(self, creditor_id: object) -> list[dict[str, object]]:
            return [
                {"debtor_id": "debtor", "amount": Decimal("1234567890.12"), "currency": "грн"}
                for _ in range(300)
            ]

    class LimitedBot:
        def __init__(self) -> None:
            self.messages: list[dict[str, object]] = []

        async def send_message(self, **kwargs: object) -> None:
            if len(str(kwargs["text"])) > 4096:
                raise SimulatedTelegramFailure("message is too long")
            self.messages.append(kwargs)

    bot = LimitedBot()
    delivered = await debt_handlers.send_reminders_for_creditor(
        bot,
        {"id": "creditor", "name": "Creditor"},
        Users(),
        Debts(),
    )

    assert delivered == 1
    assert len(bot.messages) > 1


@pytest.mark.asyncio
async def test_payment_completion_survives_stale_message_edit_failure() -> None:
    debt_id = uuid4()
    debtor_id = uuid4()

    class Users:
        async def find_by_telegram_id(self, telegram_id: int) -> dict[str, object]:
            return {"id": "creditor", "telegram_id": telegram_id}

        async def find_by_id(self, user_id: object) -> dict[str, object]:
            assert user_id == debtor_id
            return {"id": debtor_id, "telegram_id": 200}

    class Debts:
        async def mark_paid(self, requested_id: object, creditor_id: object) -> dict[str, object]:
            assert requested_id == debt_id
            return {
                "id": debt_id,
                "debtor_id": debtor_id,
                "amount": Decimal("10"),
                "currency": "грн",
            }

    class StaleMessage:
        async def edit_reply_markup(self, **kwargs: object) -> None:
            raise SimulatedTelegramFailure("message cannot be edited")

        async def answer(self, *args: object, **kwargs: object) -> None:
            return None

    bot = GroupBot()
    callback = SimpleNamespace(
        data=f"pay:{debt_id}",
        from_user=SimpleNamespace(id=100, full_name="Creditor", username="creditor"),
        message=StaleMessage(),
        bot=bot,
        answer=lambda *args, **kwargs: _async_none(),
    )

    await debt_handlers.pay_debt(callback, Users(), Debts())

    assert [message["chat_id"] for message in bot.messages] == [200]


async def _async_none() -> None:
    return None


@pytest.mark.asyncio
async def test_duplicate_reminder_callback_is_idempotent(monkeypatch: pytest.MonkeyPatch) -> None:
    scheduled: list[int] = []

    def fake_schedule(delay: int, *args: object) -> None:
        scheduled.append(delay)

    monkeypatch.setattr(debt_handlers, "schedule_reminder", fake_schedule)

    class Users:
        async def find_by_telegram_id(self, telegram_id: int) -> dict[str, object]:
            return {"id": "creditor", "telegram_id": telegram_id}

    class CallbackMessage:
        chat = SimpleNamespace(type=ChatType.PRIVATE)

        async def answer(self, *args: object, **kwargs: object) -> None:
            return None

    callback = SimpleNamespace(
        id="same-callback-query-id",
        data="remind:1800",
        message=CallbackMessage(),
        from_user=SimpleNamespace(id=100),
        bot=object(),
        answer=lambda *args, **kwargs: _async_none(),
    )

    await debt_handlers.schedule_debt_reminder(callback, Users(), object())
    await debt_handlers.schedule_debt_reminder(callback, Users(), object())

    assert scheduled == [1800]
