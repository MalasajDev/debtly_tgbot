from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.enums import ChatType
from aiogram.types import Message

from bot.db.repositories import DebtRepository, GroupMemberRepository, UserRepository


class DatabaseMiddleware(BaseMiddleware):
    def __init__(self, users: UserRepository, debts: DebtRepository, groups: GroupMemberRepository) -> None:
        self._users = users
        self._debts = debts
        self._groups = groups

    async def __call__(self, handler: Callable[..., Awaitable[Any]], event: Any, data: dict[str, Any]) -> Any:
        data["users"] = self._users
        data["debts"] = self._debts
        data["groups"] = self._groups
        if isinstance(event, Message) and event.chat.type in {ChatType.GROUP, ChatType.SUPERGROUP} and event.from_user:
            user = await self._users.find_by_telegram_id(event.from_user.id)
            if user:
                await self._groups.upsert(event.chat.id, user["id"])
        return await handler(event, data)
