from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.enums import ChatType
from aiogram.types import Message

from bot.db.repositories import DebtRepository, GroupMemberRepository, UserRepository

USER_CACHE_LIMIT = 4096
MEMBERSHIP_CACHE_LIMIT = 16384


class DatabaseMiddleware(BaseMiddleware):
    def __init__(self, users: UserRepository, debts: DebtRepository, groups: GroupMemberRepository) -> None:
        self._users = users
        self._debts = debts
        self._groups = groups
        self._user_ids: dict[int, object] = {}
        self._memberships: dict[tuple[int, object], None] = {}

    @staticmethod
    def _remember(cache: dict[Any, Any], key: Any, value: Any, limit: int) -> None:
        if key not in cache and len(cache) >= limit:
            cache.pop(next(iter(cache)))
        cache[key] = value

    async def __call__(self, handler: Callable[..., Awaitable[Any]], event: Any, data: dict[str, Any]) -> Any:
        data["users"] = self._users
        data["debts"] = self._debts
        data["groups"] = self._groups
        if isinstance(event, Message) and event.chat.type in {ChatType.GROUP, ChatType.SUPERGROUP} and event.from_user:
            telegram_id = event.from_user.id
            user_id = self._user_ids.get(telegram_id)
            if user_id is None:
                user = await self._users.find_by_telegram_id(telegram_id)
                if user is None:
                    name = " ".join(
                        filter(None, [event.from_user.first_name, event.from_user.last_name])
                    )
                    user = await self._users.upsert_user(
                        telegram_id,
                        name or event.from_user.full_name,
                        event.from_user.username,
                    )
                user_id = user["id"]
                self._remember(self._user_ids, telegram_id, user_id, USER_CACHE_LIMIT)
            membership = (event.chat.id, user_id)
            if user_id is not None and membership not in self._memberships:
                await self._groups.upsert(event.chat.id, user_id)
                self._remember(self._memberships, membership, None, MEMBERSHIP_CACHE_LIMIT)
        return await handler(event, data)
