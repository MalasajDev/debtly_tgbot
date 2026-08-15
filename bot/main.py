import asyncio
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand

from bot.config import load_settings
from bot.db.database import close_database, create_database
from bot.db.repositories import DebtRepository, GroupMemberRepository, UserRepository
from bot.handlers.debts import router as debts_router
from bot.handlers.start import router as start_router
from bot.logging_config import configure_logging
from bot.middlewares.database import DatabaseMiddleware


def bot_commands() -> list[BotCommand]:
    return [
        BotCommand(command="start", description="Регистрация и главное меню"),
        BotCommand(command="newdebt", description="200грн all — записать долг всем известным участникам группы"),
        BotCommand(command="mydebts", description="Показать ваши непогашенные долги"),
        BotCommand(command="delegka", description="1000грн all — разделить сумму между всеми известными участниками"),
        BotCommand(command="help", description="Помощь по командам"),
        BotCommand(command="privacy", description="Политика конфиденциальности"),
    ]


async def main() -> None:
    settings = load_settings(Path("settings.toml"))
    configure_logging(settings.log_level)
    database = await create_database(settings.database_url)
    dispatcher = Dispatcher(storage=MemoryStorage())
    middleware = DatabaseMiddleware(UserRepository(database), DebtRepository(database), GroupMemberRepository(database))
    dispatcher.message.middleware(middleware)
    dispatcher.callback_query.middleware(middleware)
    dispatcher.include_routers(start_router, debts_router)
    bot = Bot(settings.bot_token)
    try:
        await bot.set_my_commands(bot_commands())
        await dispatcher.start_polling(bot, settings=settings)
    finally:
        await bot.session.close()
        await close_database(database)


if __name__ == "__main__":
    asyncio.run(main())
