from asyncpg_lite import DatabaseManager
from sqlalchemy import BigInteger, Boolean, DateTime, Numeric, String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def build_database_url(database_url: str) -> tuple[str, dict[str, str]]:
    """Convert a PostgreSQL URL to asyncpg format without losing Supabase TLS settings."""
    parsed = urlsplit(database_url)
    if parsed.scheme not in {"postgresql", "postgresql+asyncpg"}:
        raise ValueError("database URL must use PostgreSQL")
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    requires_tls = query.pop("sslmode", "").lower() in {"require", "verify-ca", "verify-full"}
    requires_tls = requires_tls or query.pop("ssl", "").lower() in {"require", "true", "1"}
    requires_tls = requires_tls or (parsed.hostname or "").endswith((".supabase.co", ".supabase.com"))
    url = urlunsplit(("postgresql+asyncpg", parsed.netloc, parsed.path, urlencode(query), parsed.fragment))
    return url, {"ssl": "require"} if requires_tls else {}


class SupabaseDatabaseManager(DatabaseManager):
    async def connect(self) -> None:
        if not self.db_url:
            raise ValueError("database URL is required")
        database_url, connect_args = build_database_url(self.db_url)
        self.engine = create_async_engine(database_url, echo=self.echo, connect_args=connect_args)
        self.session = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=self.expire_on_commit)
        self._session_instance = self.session()
        self.logger.info("Connect with PostgreSQL success!")


async def create_database(database_url: str) -> DatabaseManager:
    database = SupabaseDatabaseManager(
        deletion_password="unused-by-bot",
        db_url=database_url,
    )
    await database.connect()
    await database.create_table(
        "users",
        [
            {"name": "id", "type": UUID(as_uuid=True), "options": {"primary_key": True}},
            {"name": "telegram_id", "type": BigInteger, "options": {"unique": True, "nullable": False}},
            {"name": "name", "type": String(255), "options": {"nullable": False}},
            {"name": "username", "type": String(32), "options": {"unique": True, "nullable": True}},
            {"name": "phone", "type": String(16), "options": {"unique": True, "nullable": True}},
            {"name": "display_name", "type": String(255), "options": {"nullable": True}},
            {"name": "card_number", "type": String(64), "options": {"nullable": True}},
            {"name": "created_at", "type": DateTime(timezone=True), "options": {"nullable": False}},
        ],
    )
    await database.create_table(
        "debts",
        [
            {"name": "id", "type": UUID(as_uuid=True), "options": {"primary_key": True}},
            {"name": "debtor_id", "type": UUID(as_uuid=True), "options": {"nullable": False, "index": True}},
            {"name": "creditor_id", "type": UUID(as_uuid=True), "options": {"nullable": False, "index": True}},
            {"name": "amount", "type": Numeric(12, 2), "options": {"nullable": False}},
            {"name": "currency", "type": String(16), "options": {"nullable": False}},
            {"name": "is_paid", "type": Boolean, "options": {"nullable": False}},
            {"name": "created_at", "type": DateTime(timezone=True), "options": {"nullable": False}},
        ],
    )
    await database.create_table(
        "group_members",
        [
            {"name": "chat_id", "type": BigInteger, "options": {"primary_key": True}},
            {"name": "user_id", "type": UUID(as_uuid=True), "options": {"primary_key": True}},
            {"name": "created_at", "type": DateTime(timezone=True), "options": {"nullable": False}},
        ],
    )
    async with database.engine.begin() as connection:
        await connection.execute(
            text("ALTER TABLE users ADD COLUMN IF NOT EXISTS phone VARCHAR(16) UNIQUE")
        )
        await connection.execute(
            text("ALTER TABLE users ADD COLUMN IF NOT EXISTS display_name VARCHAR(255)")
        )
        await connection.execute(
            text("ALTER TABLE users ADD COLUMN IF NOT EXISTS card_number VARCHAR(64)")
        )
        await connection.execute(
            text(
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'debts_debtor_id_fkey') THEN
                        ALTER TABLE debts ADD CONSTRAINT debts_debtor_id_fkey
                        FOREIGN KEY (debtor_id) REFERENCES users(id);
                    END IF;
                    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'debts_creditor_id_fkey') THEN
                        ALTER TABLE debts ADD CONSTRAINT debts_creditor_id_fkey
                        FOREIGN KEY (creditor_id) REFERENCES users(id);
                    END IF;
                    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'group_members_user_id_fkey') THEN
                        ALTER TABLE group_members ADD CONSTRAINT group_members_user_id_fkey
                        FOREIGN KEY (user_id) REFERENCES users(id);
                    END IF;
                END $$;
                """
            )
        )
        await connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_debts_unpaid_debtor "
                "ON debts (debtor_id) WHERE is_paid = FALSE"
            )
        )
        await connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_debts_unpaid_creditor "
                "ON debts (creditor_id) WHERE is_paid = FALSE"
            )
        )
    return database


async def close_database(database: DatabaseManager) -> None:
    await database.disconnect()
