from decimal import Decimal

import pytest

from bot.services.debts import DebtInputError, normalize_phone, parse_group_debt, split_amount


def test_normalize_phone_returns_e164_number() -> None:
    assert normalize_phone("+380 (50) 123-45-67") == "+380501234567"


@pytest.mark.parametrize("phone", ["0501234567", "+38050", "+3805012345678901"])
def test_normalize_phone_rejects_invalid_number(phone: str) -> None:
    with pytest.raises(DebtInputError):
        normalize_phone(phone)


def test_parse_group_debt_supports_all_and_explicit_targets() -> None:
    all_debt = parse_group_debt("200грн all")
    selected_debt = parse_group_debt("200грн @vasya123 +380501234567")

    assert all_debt.all_members is True
    assert all_debt.targets == ()
    assert selected_debt.all_members is False
    assert selected_debt.targets == ("vasya123", "+380501234567")


def test_split_amount_preserves_every_minor_unit() -> None:
    shares = split_amount(Decimal("1000.00"), 3)

    assert shares == [Decimal("333.34"), Decimal("333.33"), Decimal("333.33")]
    assert sum(shares) == Decimal("1000.00")


def test_split_amount_rejects_zero_recipients() -> None:
    with pytest.raises(DebtInputError):
        split_amount(Decimal("10.00"), 0)
