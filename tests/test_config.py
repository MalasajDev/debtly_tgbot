from pathlib import Path
import importlib

from bot.config import load_settings


def test_load_settings_reads_bot_database_and_log_level(tmp_path: Path) -> None:
    settings_file = tmp_path / "settings.toml"
    settings_file.write_text(
        '[bot]\ntoken = "test-token"\n\n[database]\nurl = "postgresql://localhost/debts"\n\n[logging]\nlevel = "DEBUG"\n',
        encoding="utf-8",
    )

    settings = load_settings(settings_file)

    assert settings.bot_token == "test-token"
    assert settings.database_url == "postgresql://localhost/debts"
    assert settings.log_level == "DEBUG"


def test_load_settings_reads_optional_privacy_policy_url(tmp_path: Path) -> None:
    settings_file = tmp_path / "settings.toml"
    settings_file.write_text(
        '[bot]\ntoken = "test-token"\nprivacy_policy_url = "https://telegra.ph/Debtly-Privacy-Policy"\n\n'
        '[database]\nurl = "postgresql://localhost/debts"\n',
        encoding="utf-8",
    )

    settings = load_settings(settings_file)

    assert settings.privacy_policy_url == "https://telegra.ph/Debtly-Privacy-Policy"


def test_load_settings_reads_render_environment_without_toml(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("BOT_TOKEN", "render-token")
    monkeypatch.setenv("DATABASE_URL", "postgresql://render/debts")
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    monkeypatch.setenv("PRIVACY_POLICY_URL", "https://telegra.ph/Debtly-Privacy-Policy")

    settings = load_settings(tmp_path / "missing-settings.toml")

    assert settings.bot_token == "render-token"
    assert settings.database_url == "postgresql://render/debts"
    assert settings.log_level == "WARNING"
    assert settings.privacy_policy_url == "https://telegra.ph/Debtly-Privacy-Policy"


def test_root_entrypoint_exposes_bot_main() -> None:
    entrypoint = importlib.import_module("main")

    assert callable(entrypoint.main)
