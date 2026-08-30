import asyncio
import contextlib
import os
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand

from bot.config import load_settings
from bot.db.database import close_database, create_database
from bot.db.repositories import DebtRepository, GroupMemberRepository, UserRepository
from bot.handlers.debts import cancel_reminders, router as debts_router
from bot.handlers.start import router as start_router
from bot.logging_config import configure_logging
from bot.middlewares.database import DatabaseMiddleware


async def health_check_handler(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
) -> None:
    """Return a tiny HTTP response for Render and uptime monitors."""
    try:
        await asyncio.wait_for(reader.read(4096), timeout=5)
        writer.write(
            b"HTTP/1.1 200 OK\r\n"
            b"Content-Type: text/plain; charset=utf-8\r\n"
            b"Content-Length: 2\r\n"
            b"Connection: close\r\n\r\nOK"
        )
        await writer.drain()
    finally:
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()


async def start_health_server() -> asyncio.AbstractServer:
    port = int(os.getenv("PORT", "8080"))
    return await asyncio.start_server(health_check_handler, host="0.0.0.0", port=port)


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
    health_server = await start_health_server()
    try:
        await bot.set_my_commands(bot_commands())
        await dispatcher.start_polling(bot, settings=settings)
    finally:
        health_server.close()
        await health_server.wait_closed()
        await cancel_reminders()
        await bot.session.close()
        await close_database(database)


if __name__ == "__main__":
    asyncio.run(main())
