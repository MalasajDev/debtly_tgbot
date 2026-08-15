import bot.db.database as database


def test_build_database_url_preserves_supabase_host_and_enables_tls() -> None:
    url, connect_args = database.build_database_url(
        "postgresql://postgres.example:secret@db.example.supabase.co:5432/postgres?sslmode=require"
    )

    assert url == "postgresql+asyncpg://postgres.example:secret@db.example.supabase.co:5432/postgres"
    assert connect_args == {"ssl": "require"}


def test_build_database_url_leaves_local_postgres_without_tls() -> None:
    url, connect_args = database.build_database_url("postgresql+asyncpg://user:password@localhost:5432/debts")

    assert url == "postgresql+asyncpg://user:password@localhost:5432/debts"
    assert connect_args == {}


def test_build_database_url_enables_tls_for_supabase_session_pooler() -> None:
    _, connect_args = database.build_database_url(
        "postgresql://postgres.project:secret@aws-0-us-east-1.pooler.supabase.com:5432/postgres"
    )

    assert connect_args == {"ssl": "require"}
