from dataclasses import dataclass
from pathlib import Path

import pytest

import bot.handlers.start as start_handlers
import bot.main as bot_main
from bot.config import Settings
from bot.keyboards import registration_keyboard


@dataclass
class FakeUser:
    id: int
    first_name: str
    last_name: str | None
    username: str | None


class FakeUsers:
    def __init__(self) -> None:
        self.upserts: list[tuple[int, str, str | None]] = []

    async def upsert_user(self, telegram_id: int, name: str, username: str | None) -> None:
        self.upserts.append((telegram_id, name, username))


class FakeMessage:
    def __init__(self, person: FakeUser | None = None) -> None:
        self.from_user = person
        self.photos: list[dict[str, object]] = []
        self.answers: list[dict[str, object]] = []

    async def answer_photo(self, photo: object, **kwargs: object) -> None:
        self.photos.append({"photo": photo, **kwargs})

    async def answer(self, text: str, **kwargs: object) -> None:
        self.answers.append({"text": text, **kwargs})


def test_registration_keyboard_adds_telegraph_policy_button() -> None:
    keyboard = registration_keyboard("https://telegra.ph/Debtly-Privacy-Policy")

    button = keyboard.inline_keyboard[1][0]

    assert button.text == "🔒 Политика конфиденциальности"
    assert button.url == "https://telegra.ph/Debtly-Privacy-Policy"


@pytest.mark.asyncio
async def test_start_sends_photo_and_registration_keyboard() -> None:
    message = FakeMessage(FakeUser(10, "Ilya", None, "illya"))
    users = FakeUsers()
    settings = Settings("token", "postgresql://db", "INFO", None)

    await start_handlers.start(message, users, settings)

    assert users.upserts == [(10, "Ilya", "illya")]
    assert message.photos[0]["caption"] == start_handlers.START_CAPTION
    assert message.photos[0]["reply_markup"].inline_keyboard[0][0].callback_data == "register"


@pytest.mark.asyncio
async def test_privacy_command_sends_policy_text() -> None:
    message = FakeMessage()

    await start_handlers.privacy(message)

    assert "Политика конфиденциальности Debtly" in message.answers[0]["text"]


def test_bot_command_list_exposes_privacy_command() -> None:
    commands = {command.command: command.description for command in bot_main.bot_commands()}

    assert commands["privacy"] == "Политика конфиденциальности"


def test_readme_documents_telegraph_policy_publication() -> None:
    readme = Path("README.md").read_text(encoding="utf-8")

    assert "telegra.ph" in readme
    assert "privacy_policy_url" in readme
