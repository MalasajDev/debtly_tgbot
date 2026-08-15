import pytest
from types import SimpleNamespace
from decimal import Decimal
from uuid import uuid4

from bot.db.repositories import UserRepository
from bot.config import Settings
import bot.handlers.debts as debt_handlers
import bot.handlers.start as start_handlers


class FakeDatabase:
    def __init__(self) -> None:
        self.updated: list[tuple[str, dict[str, object], dict[str, object]]] = []

    async def update_data(
        self, table: str, filters: dict[str, object], values: dict[str, object]
    ) -> None:
        self.updated.append((table, filters, values))


class FakeUsers:
    def __init__(self) -> None:
        self.upserts: list[tuple[int, str, str | None]] = []
        self.payment_details: list[tuple[int, str, str]] = []

    async def upsert_user(self, telegram_id: int, name: str, username: str | None) -> None:
        self.upserts.append((telegram_id, name, username))

    async def set_payment_details(self, telegram_id: int, display_name: str, card_number: str) -> None:
        self.payment_details.append((telegram_id, display_name, card_number))


class FakeMessage:
    def __init__(self, text: str | None = None) -> None:
        self.from_user = SimpleNamespace(id=42, first_name="Ілля", last_name=None, username="illya123")
        self.text = text
        self.answers: list[dict[str, object]] = []
        self.photos: list[dict[str, object]] = []

    async def answer(self, text: str, **kwargs: object) -> None:
        self.answers.append({"text": text, **kwargs})

    async def answer_photo(self, photo: object, **kwargs: object) -> None:
        self.photos.append({"photo": photo, **kwargs})


class FakeState:
    def __init__(self) -> None:
        self.state: object | None = None
        self.data: dict[str, object] = {}
        self.cleared = False

    async def set_state(self, state: object) -> None:
        self.state = state

    async def update_data(self, **kwargs: object) -> None:
        self.data.update(kwargs)

    async def get_data(self) -> dict[str, object]:
        return self.data

    async def clear(self) -> None:
        self.cleared = True


class FakeCallback:
    def __init__(self, message: FakeMessage) -> None:
        self.message = message
        self.answered = False

    async def answer(self) -> None:
        self.answered = True


@pytest.mark.asyncio
async def test_set_payment_details_updates_display_name_and_card() -> None:
    database = FakeDatabase()

    await UserRepository(database).set_payment_details(42, "Ілля", "4444 1111 2222 3333")

    assert database.updated == [
        (
            "users",
            {"telegram_id": 42},
            {"display_name": "Ілля", "card_number": "4444 1111 2222 3333"},
        )
    ]


@pytest.mark.asyncio
async def test_start_shows_registration_button_with_photo() -> None:
    message = FakeMessage()

    await start_handlers.start(message, FakeUsers(), Settings("token", "postgresql://db", "INFO", None))

    button = message.photos[0]["reply_markup"].inline_keyboard[0][0]
    assert button.text == "📝 Зарегистрироваться"
    assert button.callback_data == "register"


@pytest.mark.asyncio
async def test_registration_collects_name_and_card_then_returns_menu() -> None:
    state = FakeState()
    users = FakeUsers()
    prompt = FakeMessage()
    prompt.chat = SimpleNamespace(type="private")

    await start_handlers.begin_registration(FakeCallback(prompt), state)
    await start_handlers.receive_registration_name(FakeMessage("Ілля"), state)
    finish = FakeMessage("4444 1111 2222 3333")
    await start_handlers.receive_registration_card(finish, state, users)

    assert users.payment_details == [(42, "Ілля", "4444 1111 2222 3333")]
    assert state.cleared is True
    assert finish.answers[-1]["text"] == "✅ Данные сохранены!"


class FakeDebtUsers:
    def __init__(self, debtor: dict[str, object], creditors: list[dict[str, object]]) -> None:
        self.debtor = debtor
        self.creditors = {creditor["id"]: creditor for creditor in creditors}

    async def find_by_telegram_id(self, telegram_id: int) -> dict[str, object] | None:
        return self.debtor if self.debtor["telegram_id"] == telegram_id else None

    async def find_by_id(self, user_id: object) -> dict[str, object] | None:
        return self.creditors.get(user_id)


class FakeDebts:
    def __init__(self, unpaid: list[dict[str, object]]) -> None:
        self.unpaid = unpaid

    async def get_unpaid_for_debtor(self, debtor_id: object) -> list[dict[str, object]]:
        return [debt for debt in self.unpaid if debt["debtor_id"] == debtor_id]


class FakeDebtMessage(FakeMessage):
    def __init__(self, user_id: int) -> None:
        super().__init__()
        self.from_user = SimpleNamespace(id=user_id)
        self.chat = SimpleNamespace(type="private")


class FakeDebtCallback:
    def __init__(self, message: FakeDebtMessage, data: str) -> None:
        self.message = message
        self.from_user = message.from_user
        self.data = data
        self.answers: list[dict[str, object]] = []

    async def answer(self, text: str | None = None, **kwargs: object) -> None:
        self.answers.append({"text": text, **kwargs})


def payment_fixture() -> tuple[dict[str, object], list[dict[str, object]], list[dict[str, object]]]:
    creditor_a_id, creditor_b_id = uuid4(), uuid4()
    debtor = {"id": "debtor", "telegram_id": 10}
    creditors = [
        {"id": creditor_a_id, "display_name": "Ілля", "username": "illya123", "card_number": "4444 1111 2222 3333"},
        {"id": creditor_b_id, "display_name": "Анна", "username": None, "card_number": None},
    ]
    debts = [
        {"debtor_id": "debtor", "creditor_id": creditor_a_id, "amount": Decimal("200"), "currency": "грн"},
        {"debtor_id": "debtor", "creditor_id": creditor_a_id, "amount": Decimal("10"), "currency": "$"},
        {"debtor_id": "debtor", "creditor_id": creditor_b_id, "amount": Decimal("50"), "currency": "грн"},
    ]
    return debtor, creditors, debts


@pytest.mark.asyncio
async def test_private_debt_list_adds_pay_debts_button() -> None:
    debtor, creditors, unpaid = payment_fixture()
    message = FakeDebtMessage(10)

    await debt_handlers.send_debt_list(message, FakeDebtUsers(debtor, creditors), FakeDebts(unpaid))

    assert message.answers[-1]["reply_markup"].inline_keyboard[0][0].text == "💳 Оплатить долги"


@pytest.mark.asyncio
async def test_group_mydebts_list_has_no_payment_button() -> None:
    debtor, creditors, unpaid = payment_fixture()
    message = FakeDebtMessage(10)
    message.chat = SimpleNamespace(type="group")

    await debt_handlers.command_my_debts(message, FakeDebtUsers(debtor, creditors), FakeDebts(unpaid))

    assert message.answers[-1]["reply_markup"] is None


@pytest.mark.asyncio
async def test_pay_debts_sends_one_card_button_per_creditor() -> None:
    debtor, creditors, unpaid = payment_fixture()
    message = FakeDebtMessage(10)

    await debt_handlers.show_payment_creditors(
        FakeDebtCallback(message, "paydebts"), FakeDebtUsers(debtor, creditors), FakeDebts(unpaid)
    )

    assert len(message.answers) == 2
    assert all(
        answer["reply_markup"].inline_keyboard[0][0].text == "👀 Посмотреть карту"
        for answer in message.answers
    )


@pytest.mark.asyncio
async def test_view_card_returns_monospace_card_or_missing_card_message() -> None:
    debtor, creditors, unpaid = payment_fixture()
    message = FakeDebtMessage(10)
    users = FakeDebtUsers(debtor, creditors)
    debts = FakeDebts(unpaid)

    await debt_handlers.show_creditor_card(
        FakeDebtCallback(message, f"card:{creditors[0]['id']}"), users, debts
    )
    await debt_handlers.show_creditor_card(
        FakeDebtCallback(message, f"card:{creditors[1]['id']}"), users, debts
    )

    assert message.answers[0]["text"] == "💳 Карта Ілля @illya123:\n\n<code>4444 1111 2222 3333</code>"
    assert message.answers[0]["parse_mode"] == "HTML"
    assert message.answers[1]["text"] == "⚠️ Человек не указал свою карту"


class FakeSentDebtUsers:
    def __init__(self) -> None:
        self.creditor = {"id": "creditor", "telegram_id": 10}
        self.debtors = {
            "kostya": {"id": "kostya", "display_name": "Костя", "username": "the_sato"},
            "anna": {"id": "anna", "display_name": "Анна", "username": None},
        }

    async def find_by_telegram_id(self, telegram_id: int) -> dict[str, object] | None:
        return self.creditor if telegram_id == 10 else None

    async def find_by_id(self, user_id: object) -> dict[str, object] | None:
        return self.debtors.get(user_id)


class FakeCreditorDebts:
    def __init__(self, debts: list[dict[str, object]]) -> None:
        self.debts = debts

    async def get_unpaid_for_creditor(self, creditor_id: object) -> list[dict[str, object]]:
        assert creditor_id == "creditor"
        return self.debts


@pytest.mark.asyncio
async def test_sent_debts_sends_one_settlement_message_per_unpaid_debt() -> None:
    message = FakeDebtMessage(10)
    debts = FakeCreditorDebts(
        [
            {"id": uuid4(), "debtor_id": "kostya", "amount": Decimal("100"), "currency": "грн"},
            {"id": uuid4(), "debtor_id": "anna", "amount": Decimal("50"), "currency": "грн"},
        ]
    )

    await debt_handlers.send_sent_debts(message, FakeSentDebtUsers(), debts)

    assert [answer["text"] for answer in message.answers] == [
        "📤 Ты отправил долг 100 грн Костя @the_sato",
        "📤 Ты отправил долг 50 грн Анна",
    ]
    assert all(
        answer["reply_markup"].inline_keyboard[0][0].text == "✅ Долг погашен!"
        for answer in message.answers
    )


@pytest.mark.asyncio
async def test_sent_debts_reports_empty_result() -> None:
    message = FakeDebtMessage(10)

    await debt_handlers.send_sent_debts(message, FakeSentDebtUsers(), FakeCreditorDebts([]))

    assert message.answers == [{"text": "🎉 У вас нет отправленных непогашенных долгов!"}]
