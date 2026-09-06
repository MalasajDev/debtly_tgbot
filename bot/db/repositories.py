from decimal import Decimal
from datetime import UTC, datetime
from uuid import UUID, uuid4

from asyncpg_lite import DatabaseManager
from sqlalchemy import or_, select, update
from sqlalchemy.dialects.postgresql import insert


class UserRepository:
    def __init__(self, database: DatabaseManager) -> None:
        self._database = database

    async def upsert_user(
        self, telegram_id: int, name: str, username: str | None
    ) -> dict[str, object]:
        normalized_username = username.lower() if username else None
        user = {"id": uuid4(), "telegram_id": telegram_id, "name": name, "username": normalized_username, "created_at": datetime.now(UTC)}
        table = await self._database.get_table("users")
        statement = insert(table).values(user)
        statement = statement.on_conflict_do_update(
            index_elements=["telegram_id"],
            set_={"name": statement.excluded.name, "username": statement.excluded.username},
        ).returning(table)
        async with self._database.session() as session:
            async with session.begin():
                result = await session.execute(statement)
                return dict(result.mappings().one())

    async def find_by_username(self, username: str) -> dict[str, object] | None:
        return await self._database.select_data(
            "users", {"username": username.lower()}, one_dict=True
        ) or None

    async def find_by_telegram_id(self, telegram_id: int) -> dict[str, object] | None:
        return await self._database.select_data("users", {"telegram_id": telegram_id}, one_dict=True) or None

    async def find_by_id(self, user_id: object) -> dict[str, object] | None:
        return await self._database.select_data("users", {"id": user_id}, one_dict=True) or None

    async def find_by_ids(self, user_ids: list[object]) -> dict[object, dict[str, object]]:
        unique_ids = list(dict.fromkeys(user_ids))
        if not unique_ids:
            return {}
        table = await self._database.get_table("users")
        statement = select(table).where(table.c.id.in_(unique_ids))
        async with self._database.session() as session:
            async with session.begin():
                rows = (await session.execute(statement)).mappings().all()
        return {row["id"]: dict(row) for row in rows}

    async def set_phone(self, telegram_id: int, phone: str) -> None:
        await self._database.update_data("users", {"telegram_id": telegram_id}, {"phone": phone})

    async def set_payment_details(self, telegram_id: int, display_name: str, card_number: str) -> None:
        await self._database.update_data(
            "users",
            {"telegram_id": telegram_id},
            {"display_name": display_name, "card_number": card_number},
        )

    async def find_by_phone(self, phone: str) -> dict[str, object] | None:
        return await self._database.select_data("users", {"phone": phone}, one_dict=True) or None

    async def find_targets(self, targets: tuple[str, ...]) -> list[dict[str, object]]:
        if not targets:
            return []
        phones = [target for target in targets if target.startswith("+")]
        usernames = [target.lower() for target in targets if not target.startswith("+")]
        table = await self._database.get_table("users")
        conditions = []
        if phones:
            conditions.append(table.c.phone.in_(phones))
        if usernames:
            conditions.append(table.c.username.in_(usernames))
        statement = select(table).where(or_(*conditions))
        async with self._database.session() as session:
            async with session.begin():
                rows = [dict(row) for row in (await session.execute(statement)).mappings().all()]
        by_target: dict[str, dict[str, object]] = {}
        for row in rows:
            if row.get("phone"):
                by_target[str(row["phone"])] = row
            if row.get("username"):
                by_target[str(row["username"]).lower()] = row
        return [by_target[target.lower()] for target in targets if target.lower() in by_target]


class GroupMemberRepository:
    def __init__(self, database: DatabaseManager) -> None:
        self._database = database

    async def upsert(self, chat_id: int, user_id: object) -> None:
        record = {"id": uuid4(), "chat_id": chat_id, "user_id": user_id, "created_at": datetime.now(UTC)}
        table = await self._database.get_table("group_members")
        statement = insert(table).values(record).on_conflict_do_nothing(
            index_elements=["chat_id", "user_id"]
        )
        async with self._database.session() as session:
            async with session.begin():
                await session.execute(statement)

    async def get_members(self, chat_id: int, excluded_user_id: object) -> list[dict[str, object]]:
        rows = await self._database.select_data("group_members", {"chat_id": chat_id})
        return [row for row in rows if row["user_id"] != excluded_user_id]


class DebtRepository:
    def __init__(self, database: DatabaseManager) -> None:
        self._database = database

    async def create_debt(
        self, debtor_id: object, creditor_id: object, amount: Decimal, currency: str
    ) -> dict[str, object]:
        debt = {"id": uuid4(), "debtor_id": debtor_id, "creditor_id": creditor_id, "amount": amount, "currency": currency, "is_paid": False, "created_at": datetime.now(UTC)}
        await self._database.insert_data_with_update("debts", debt, "id", False)
        return debt

    async def create_many(
        self,
        debtor_ids: list[object],
        creditor_id: object,
        amounts: list[Decimal],
        currency: str,
    ) -> list[dict[str, object]]:
        created_at = datetime.now(UTC)
        records = [
            {
                "id": uuid4(),
                "debtor_id": debtor_id,
                "creditor_id": creditor_id,
                "amount": amount,
                "currency": currency,
                "is_paid": False,
                "created_at": created_at,
            }
            for debtor_id, amount in zip(debtor_ids, amounts, strict=True)
        ]
        await self._database.insert_data_with_update("debts", records, "id", False)
        return records

    async def get_unpaid_for_debtor(self, debtor_id: object) -> list[dict[str, object]]:
        rows = await self._database.select_data("debts", {"debtor_id": debtor_id, "is_paid": False})
        return list(rows)

    async def get_unpaid_for_creditor(self, creditor_id: object) -> list[dict[str, object]]:
        rows = await self._database.select_data("debts", {"creditor_id": creditor_id, "is_paid": False})
        return list(rows)

    async def get_unpaid_debt(self, debt_id: UUID) -> dict[str, object] | None:
        return await self._database.select_data("debts", {"id": debt_id, "is_paid": False}, one_dict=True) or None

    async def mark_paid(self, debt_id: UUID, creditor_id: object) -> dict[str, object] | None:
        table = await self._database.get_table("debts")
        statement = (
            update(table)
            .where(
                table.c.id == debt_id,
                table.c.creditor_id == creditor_id,
                table.c.is_paid.is_(False),
            )
            .values(is_paid=True)
            .returning(table)
        )
        async with self._database.session() as session:
            async with session.begin():
                row = (await session.execute(statement)).mappings().first()
        return dict(row) if row else None
