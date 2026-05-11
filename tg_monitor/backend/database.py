from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from config import settings


class Base(DeclarativeBase):
    pass


engine = create_async_engine(settings.database_url, echo=False, future=True)
AsyncSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def init_db():
    import models  # noqa: F401

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_run_lightweight_migrations)


def _run_lightweight_migrations(sync_conn):
    """SQLite не поддерживает ALTER TABLE через create_all() —
    добавляем недостающие колонки вручную, идемпотентно.
    """
    if not sync_conn.dialect.name.startswith("sqlite"):
        return  # Postgres сами через alembic, миграции тут не нужны
    from sqlalchemy import inspect, text
    insp = inspect(sync_conn)
    if "accounts" not in insp.get_table_names():
        return
    cols = {c["name"] for c in insp.get_columns("accounts")}
    if "proxy_id" not in cols:
        sync_conn.execute(text("ALTER TABLE accounts ADD COLUMN proxy_id INTEGER"))
    if "role" not in cols:
        sync_conn.execute(text("ALTER TABLE accounts ADD COLUMN role VARCHAR(16) DEFAULT 'crawler'"))
    if "max_groups" not in cols:
        sync_conn.execute(text("ALTER TABLE accounts ADD COLUMN max_groups INTEGER DEFAULT 300"))
    if "daily_quota" not in cols:
        sync_conn.execute(text("ALTER TABLE accounts ADD COLUMN daily_quota INTEGER DEFAULT 20"))
    if "active_from" not in cols:
        sync_conn.execute(text("ALTER TABLE accounts ADD COLUMN active_from INTEGER DEFAULT 9"))
    if "active_to" not in cols:
        sync_conn.execute(text("ALTER TABLE accounts ADD COLUMN active_to INTEGER DEFAULT 23"))
    if "warmup_until" not in cols:
        sync_conn.execute(text("ALTER TABLE accounts ADD COLUMN warmup_until DATETIME"))
    # ---- orchestrator state ----
    for col, ddl in [
        ("degraded_at",          "ALTER TABLE accounts ADD COLUMN degraded_at DATETIME"),
        ("failover_applied_at",  "ALTER TABLE accounts ADD COLUMN failover_applied_at DATETIME"),
        ("flood_until",          "ALTER TABLE accounts ADD COLUMN flood_until DATETIME"),
        ("orchestrator_ignore",  "ALTER TABLE accounts ADD COLUMN orchestrator_ignore INTEGER DEFAULT 0"),
    ]:
        if col not in cols:
            sync_conn.execute(text(ddl))
    if "groups" in insp.get_table_names():
        gcols = {c["name"] for c in insp.get_columns("groups")}
        if "region" not in gcols:
            sync_conn.execute(text("ALTER TABLE groups ADD COLUMN region VARCHAR(64)"))
        if "city" not in gcols:
            sync_conn.execute(text("ALTER TABLE groups ADD COLUMN city VARCHAR(128)"))
        if "category" not in gcols:
            sync_conn.execute(text("ALTER TABLE groups ADD COLUMN category VARCHAR(64)"))
        if "client_only" not in gcols:
            sync_conn.execute(text("ALTER TABLE groups ADD COLUMN client_only INTEGER DEFAULT 0"))
        if "coverage_target" not in gcols:
            sync_conn.execute(text("ALTER TABLE groups ADD COLUMN coverage_target INTEGER"))
        if "last_covered_at" not in gcols:
            sync_conn.execute(text("ALTER TABLE groups ADD COLUMN last_covered_at DATETIME"))
    if "messages" in insp.get_table_names():
        mcols = {c["name"] for c in insp.get_columns("messages")}
        if "is_outgoing" not in mcols:
            sync_conn.execute(text("ALTER TABLE messages ADD COLUMN is_outgoing INTEGER DEFAULT 0"))
        if "reply_to_id" not in mcols:
            sync_conn.execute(text("ALTER TABLE messages ADD COLUMN reply_to_id INTEGER"))
        if "media_type" not in mcols:
            sync_conn.execute(text("ALTER TABLE messages ADD COLUMN media_type VARCHAR(32)"))
        if "media_path" not in mcols:
            sync_conn.execute(text("ALTER TABLE messages ADD COLUMN media_path VARCHAR(512)"))
    # на будущее: если добавляем ещё колонки — дописывай тут


async def get_session() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        yield session
