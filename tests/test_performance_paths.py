from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import asyncio
import pytest
from aiogram.enums import ChatType
from aiogram.types import Chat, Message, User

from bot.handlers.debts import create_debts, find_users_by_ids
from bot.middlewares.database import DatabaseMiddleware


class BatchUsers:
    def __init__(self) -> None:
        self.calls = 0

    async def find_by_ids(self, user_ids: list[object]) -> dict[object, dict[str, object]]:
        self.calls += 1
        return {user_id: {"id": user_id} for user_id in user_ids}

    async def find_by_id(self, user_id: object) -> None:
        raise AssertionError("batch lookup must avoid per-user queries")


@pytest.mark.asyncio
async def test_user_batch_lookup_uses_one_repository_call() -> None:
    users = BatchUsers()

    found = await find_users_by_ids(users, ["a", "b", "a"])

    assert set(found) == {"a", "b"}
    assert users.calls == 1


class BatchDebts:
    def __init__(self) -> None:
        self.calls = 0

    async def create_many(
        self,
        debtor_ids: list[object],
        creditor_id: object,
        amounts: list[Decimal],
        currency: str,
    ) -> list[dict[str, object]]:
        self.calls += 1
        return [
            {"id": index, "amount": amount, "currency": currency}
            for index, amount in enumerate(amounts)
        ]

    async def create_debt(self, *args: object) -> None:
        raise AssertionError("batch insert must avoid per-debt writes")


class ConcurrentBot:
    def __init__(self) -> None:
        self.active = 0
        self.max_active = 0

    async def send_message(self, **kwargs: object) -> None:
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        await asyncio.sleep(0)
        self.active -= 1


@pytest.mark.asyncio
async def test_group_debts_use_batch_insert_and_concurrent_delivery() -> None:
    bot = ConcurrentBot()
    message = SimpleNamespace(
        bot=bot,
        from_user=SimpleNamespace(full_name="Creditor", username="creditor"),
    )
    recipients = [
        {"id": "a", "telegram_id": 1},
        {"id": "b", "telegram_id": 2},
    ]
    debts = BatchDebts()

    created, undelivered = await create_debts(
        message,
        {"id": "creditor"},
        recipients,
        [Decimal("10"), Decimal("20")],
        "UAH",
        debts,
    )

    assert len(created) == 2
    assert undelivered == 0
    assert debts.calls == 1
    assert bot.max_active == 2


class CachedUsers:
    def __init__(self) -> None:
        self.calls = 0

    async def find_by_telegram_id(self, telegram_id: int) -> dict[str, object]:
        self.calls += 1
        return {"id": "user-id"}


class CachedGroups:
    def __init__(self) -> None:
        self.calls = 0

    async def upsert(self, chat_id: int, user_id: object) -> None:
        self.calls += 1


@pytest.mark.asyncio
async def test_group_event_identity_and_membership_are_cached() -> None:
    users = CachedUsers()
    groups = CachedGroups()
    middleware = DatabaseMiddleware(users, object(), groups)
    event = Message(
        message_id=1,
        date=datetime.now(UTC),
        chat=Chat(id=-100, type=ChatType.GROUP, title="Group"),
        from_user=User(id=42, is_bot=False, first_name="User"),
    )

    async def handler(event: object, data: dict[str, object]) -> None:
        return None

    await middleware(handler, event, {})
    await middleware(handler, event, {})

    assert users.calls == 1
    assert groups.calls == 1
