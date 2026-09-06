from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re


class DebtInputError(ValueError):
    """Raised when a debt record does not match the required format."""


@dataclass(frozen=True, slots=True)
class ParsedDebt:
    amount: Decimal
    currency: str
    recipient_name: str
    username: str


@dataclass(frozen=True, slots=True)
class ParsedGroupDebt:
    amount: Decimal
    currency: str
    all_members: bool
    targets: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RecordDebtResult:
    debtor: dict[str, object] | None
    debt: dict[str, object] | None


DEBT_INPUT_PATTERN = re.compile(
    r"^\s*(?P<amount>\d+(?:[.,]\d+)?)\s*(?P<currency>[^\s@\d]+)\s+"
    r"(?P<name>.+?)\s+(?P<target>@[A-Za-z0-9_]{5,32}|\+\d[\d\s()\-]{8,20})\s*$"
)

PHONE_PATTERN = re.compile(r"^\+[1-9]\d{9,14}$")
GROUP_DEBT_PATTERN = re.compile(
    r"^\s*(?P<amount>\d+(?:[.,]\d+)?)\s*(?P<currency>[^\s@+\d]+)(?:\s+(?P<targets>.+?))?\s*$"
)

MAX_DEBT_AMOUNT = Decimal("9999999999.99")
MAX_CURRENCY_LENGTH = 16


def validate_debt_values(amount: Decimal, currency: str) -> None:
    if amount <= 0 or amount > MAX_DEBT_AMOUNT:
        raise DebtInputError("amount is outside database limits")
    if amount != amount.quantize(Decimal("0.01")):
        raise DebtInputError("amount must have at most two decimal places")
    if not currency or len(currency) > MAX_CURRENCY_LENGTH:
        raise DebtInputError("currency is outside database limits")


def parse_debt_input(text: str) -> ParsedDebt:
    match = DEBT_INPUT_PATTERN.fullmatch(text)
    if match is None:
        raise DebtInputError("invalid debt format")

    try:
        amount = Decimal(match["amount"].replace(",", "."))
    except InvalidOperation as error:
        raise DebtInputError("invalid amount") from error

    validate_debt_values(amount, match["currency"])

    target = match["target"]
    identifier = normalize_phone(target) if target.startswith("+") else target[1:].lower()
    return ParsedDebt(
        amount=amount,
        currency=match["currency"],
        recipient_name=match["name"],
        username=identifier,
    )


def normalize_phone(value: str) -> str:
    normalized = re.sub(r"[\s()\-]", "", value)
    if normalized and normalized[0].isdigit():
        normalized = f"+{normalized}"
    if PHONE_PATTERN.fullmatch(normalized) is None:
        raise DebtInputError("invalid phone")
    return normalized


def parse_group_debt(text: str) -> ParsedGroupDebt:
    match = GROUP_DEBT_PATTERN.fullmatch(text)
    if match is None:
        raise DebtInputError("invalid group debt format")
    amount = Decimal(match["amount"].replace(",", "."))
    validate_debt_values(amount, match["currency"])
    if match["targets"] is None:
        return ParsedGroupDebt(amount, match["currency"], True, ())
    raw_targets = match["targets"].split()
    if raw_targets == ["all"]:
        return ParsedGroupDebt(amount, match["currency"], True, ())
    targets: list[str] = []
    for target in raw_targets:
        if target.startswith("@") and re.fullmatch(r"@[A-Za-z0-9_]{5,32}", target):
            targets.append(target[1:].lower())
        elif target.startswith("+"):
            targets.append(normalize_phone(target))
        else:
            raise DebtInputError("invalid target")
    if not targets or len(set(targets)) != len(targets):
        raise DebtInputError("targets must be unique")
    return ParsedGroupDebt(amount, match["currency"], False, tuple(targets))


def split_amount(amount: Decimal, recipients_count: int) -> list[Decimal]:
    if recipients_count <= 0:
        raise DebtInputError("recipients count must be positive")
    minor_units = int((amount * 100).quantize(Decimal("1")))
    base, remainder = divmod(minor_units, recipients_count)
    if base <= 0:
        raise DebtInputError("amount is too small for every recipient")
    return [Decimal(base + (index < remainder)) / 100 for index in range(recipients_count)]


class DebtService:
    def __init__(self, users: object, debts: object) -> None:
        self._users = users
        self._debts = debts

    async def record_debt(
        self, creditor: dict[str, object], text: str
    ) -> RecordDebtResult:
        parsed = parse_debt_input(text)
        debtor = await (
            self._users.find_by_phone(parsed.username)
            if parsed.username.startswith("+")
            else self._users.find_by_username(parsed.username)
        )
        if debtor is None:
            return RecordDebtResult(debtor=None, debt=None)

        debt = await self._debts.create_debt(
            debtor_id=debtor["id"],
            creditor_id=creditor["id"],
            amount=parsed.amount,
            currency=parsed.currency,
        )
        return RecordDebtResult(debtor=debtor, debt=debt)
