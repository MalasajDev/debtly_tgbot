from decimal import Decimal
from datetime import UTC, datetime
from uuid import UUID, uuid4

from asyncpg_lite import DatabaseManager


class UserRepository:
    def __init__(self, database: DatabaseManager) -> None:
        self._database = database

    async def upsert_user(
        self, telegram_id: int, name: str, username: str | None
    ) -> dict[str, object]:
        existing = await self._database.select_data(
            "users", {"telegram_id": telegram_id}, one_dict=True
        )
        normalized_username = username.lower() if username else None
        if existing:
            await self._database.update_data(
                "users",
                {"telegram_id": telegram_id},
                {"name": name, "username": normalized_username},
            )
            return {**existing, "name": name, "username": normalized_username}

        user = {"id": uuid4(), "telegram_id": telegram_id, "name": name, "username": normalized_username, "created_at": datetime.now(UTC)}
        await self._database.insert_data_with_update("users", user, "telegram_id", False)
        return user

    async def find_by_username(self, username: str) -> dict[str, object] | None:
        return await self._database.select_data(
            "users", {"username": username.lower()}, one_dict=True
        ) or None

    async def find_by_telegram_id(self, telegram_id: int) -> dict[str, object] | None:
        return await self._database.select_data("users", {"telegram_id": telegram_id}, one_dict=True) or None

    async def find_by_id(self, user_id: object) -> dict[str, object] | None:
        return await self._database.select_data("users", {"id": user_id}, one_dict=True) or None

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
        users: list[dict[str, object]] = []
        for target in targets:
            user = await (self.find_by_phone(target) if target.startswith("+") else self.find_by_username(target))
            if user is not None:
                users.append(user)
        return users


class GroupMemberRepository:
    def __init__(self, database: DatabaseManager) -> None:
        self._database = database

    async def upsert(self, chat_id: int, user_id: object) -> None:
        record = {"chat_id": chat_id, "user_id": user_id, "created_at": datetime.now(UTC)}
        from sqlalchemy.dialects.postgresql import insert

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

    async def get_unpaid_for_debtor(self, debtor_id: object) -> list[dict[str, object]]:
        rows = await self._database.select_data("debts", {"debtor_id": debtor_id, "is_paid": False})
        return list(rows)

    async def get_unpaid_for_creditor(self, creditor_id: object) -> list[dict[str, object]]:
        rows = await self._database.select_data("debts", {"creditor_id": creditor_id, "is_paid": False})
        return list(rows)

    async def get_unpaid_debt(self, debt_id: UUID) -> dict[str, object] | None:
        return await self._database.select_data("debts", {"id": debt_id, "is_paid": False}, one_dict=True) or None

    async def mark_paid(self, debt_id: UUID, creditor_id: object) -> dict[str, object] | None:
        debt = await self._database.select_data(
            "debts", {"id": debt_id, "creditor_id": creditor_id, "is_paid": False}, one_dict=True
        )
        if not debt:
            return None
        await self._database.update_data("debts", {"id": debt_id}, {"is_paid": True})
        return debt
