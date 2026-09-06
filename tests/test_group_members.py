from contextlib import asynccontextmanager
from datetime import UTC, datetime

import pytest
from aiogram.enums import ChatType
from aiogram.types import Chat, Message, User

import bot.db.database as database_module
from bot.middlewares.database import DatabaseMiddleware


@pytest.mark.asyncio
async def test_group_members_table_has_id_and_chat_user_fields(monkeypatch) -> None:
    created_tables: dict[str, list[dict[str, object]]] = {}

    class Connection:
        async def execute(self, statement: object) -> None:
            return None

    class Engine:
        @asynccontextmanager
        async def begin(self):
            yield Connection()

    class FakeDatabase:
        def __init__(self, **kwargs: object) -> None:
            self.engine = Engine()

        async def connect(self) -> None:
            return None

        async def create_table(self, name: str, columns: list[dict[str, object]]) -> None:
            created_tables[name] = columns

    monkeypatch.setattr(database_module, "SupabaseDatabaseManager", FakeDatabase)

    await database_module.create_database("postgresql://localhost/debts")

    columns = {column["name"]: column for column in created_tables["group_members"]}
    assert set(columns) == {"id", "chat_id", "user_id", "created_at"}
    assert columns["id"]["options"]["primary_key"] is True


@pytest.mark.asyncio
async def test_first_group_message_registers_user_and_membership() -> None:
    class Users:
        def __init__(self) -> None:
            self.upserts: list[tuple[object, ...]] = []

        async def find_by_telegram_id(self, telegram_id: int) -> None:
            return None

        async def upsert_user(self, telegram_id: int, name: str, username: str | None):
            self.upserts.append((telegram_id, name, username))
            return {"id": "user-id"}

    class Groups:
        def __init__(self) -> None:
            self.upserts: list[tuple[object, ...]] = []

        async def upsert(self, chat_id: int, user_id: object) -> None:
            self.upserts.append((chat_id, user_id))

    users = Users()
    groups = Groups()
    middleware = DatabaseMiddleware(users, object(), groups)
    event = Message(
        message_id=1,
        date=datetime.now(UTC),
        chat=Chat(id=-100, type=ChatType.GROUP, title="Group"),
        from_user=User(id=42, is_bot=False, first_name="Test", last_name="User", username="tester"),
    )

    async def handler(event: object, data: dict[str, object]) -> None:
        return None

    await middleware(handler, event, {})

    assert users.upserts == [(42, "Test User", "tester")]
    assert groups.upserts == [(-100, "user-id")]
