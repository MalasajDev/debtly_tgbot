from decimal import Decimal

import pytest

from bot.services.debts import DebtInputError, DebtService, parse_debt_input


def test_parse_debt_input_extracts_record_fields() -> None:
    debt = parse_debt_input("200грн Влад @vlad222")

    assert debt.amount == Decimal("200")
    assert debt.currency == "грн"
    assert debt.recipient_name == "Влад"
    assert debt.username == "vlad222"


def test_parse_debt_input_accepts_phone_recipient() -> None:
    debt = parse_debt_input("200грн Влад +380 (50) 123-45-67")

    assert debt.username == "+380501234567"


@pytest.mark.parametrize(
    "value",
    ["0грн Влад @vlad222", "200грн Влад", "двести грн Влад @vlad222"],
)
def test_parse_debt_input_rejects_invalid_records(value: str) -> None:
    with pytest.raises(DebtInputError):
        parse_debt_input(value)


class FakeUsers:
    def __init__(self, user: dict[str, object] | None) -> None:
        self.user = user

    async def find_by_username(self, username: str) -> dict[str, object] | None:
        return self.user


class FakeDebts:
    def __init__(self) -> None:
        self.created: list[dict[str, object]] = []

    async def create_debt(self, **debt: object) -> dict[str, object]:
        self.created.append(debt)
        return {"id": "debt-id", **debt}


@pytest.mark.asyncio
async def test_record_debt_does_not_create_for_unregistered_username() -> None:
    debts = FakeDebts()
    service = DebtService(FakeUsers(None), debts)

    result = await service.record_debt(
        creditor={"id": "creditor-id", "telegram_id": 10},
        text="200грн Влад @vlad222",
    )

    assert result.debt is None
    assert result.debtor is None
    assert debts.created == []


@pytest.mark.asyncio
async def test_record_debt_creates_unpaid_debt_for_registered_user() -> None:
    debts = FakeDebts()
    debtor = {"id": "debtor-id", "telegram_id": 20, "username": "vlad222"}
    service = DebtService(FakeUsers(debtor), debts)

    result = await service.record_debt(
        creditor={"id": "creditor-id", "telegram_id": 10},
        text="200грн Влад @vlad222",
    )

    assert result.debtor == debtor
    assert result.debt is not None
    assert debts.created == [
        {
            "debtor_id": "debtor-id",
            "creditor_id": "creditor-id",
            "amount": Decimal("200"),
            "currency": "грн",
        }
    ]
