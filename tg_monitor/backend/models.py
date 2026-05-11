from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    phone: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    username: Mapped[str | None] = mapped_column(String(128), nullable=True)
    first_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    dc_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    session_path: Mapped[str] = mapped_column(String(512))
    source: Mapped[str] = mapped_column(String(32), default="session")  # session|tdata|legacy
    proxy: Mapped[str | None] = mapped_column(String(512), nullable=True)  # legacy
    proxy_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("proxies.id", ondelete="SET NULL"), nullable=True, index=True)
    # формат: socks5://user:pass@host:port  или  socks5://host:port  или  mtproxy://host:port?secret=...
    note: Mapped[str | None] = mapped_column(String(512), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    role: Mapped[str] = mapped_column(String(16), default="crawler")  # crawler|outreach|personal|reserve
    max_groups: Mapped[int] = mapped_column(Integer, default=300)
    daily_quota: Mapped[int] = mapped_column(Integer, default=20)
    active_from: Mapped[int] = mapped_column(Integer, default=9)   # UTC hour
    active_to: Mapped[int] = mapped_column(Integer, default=23)    # UTC hour
    warmup_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="offline")  # offline|connecting|online|flood|banned|error
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # ---- orchestrator state ----
    degraded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)        # когда статус ушёл в banned/flood/error
    failover_applied_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True) # последний reassign
    flood_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)         # cooldown после FloodWait
    orchestrator_ignore: Mapped[bool] = mapped_column(Boolean, default=False)             # ручной opt-out из планов
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class AccountGroup(Base):
    __tablename__ = "account_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(Integer, ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    chat_id: Mapped[int] = mapped_column(BigInteger, index=True)
    joined_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    __table_args__ = (UniqueConstraint("account_id", "chat_id", name="uq_acc_group"),)


class Group(Base):
    __tablename__ = "groups"

    chat_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    title: Mapped[str] = mapped_column(String(512), default="")
    username: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    chat_type: Mapped[str] = mapped_column(String(32), default="group")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    muted: Mapped[bool] = mapped_column(Boolean, default=False)
    message_count: Mapped[int] = mapped_column(Integer, default=0)
    last_activity: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # comma-separated tags: "москва,новостройки,услуги"
    tags: Mapped[str] = mapped_column(String(1024), default="")
    region: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    city: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    category: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    client_only: Mapped[bool] = mapped_column(Boolean, default=False)
    coverage_target: Mapped[int | None] = mapped_column(Integer, nullable=True)  # per-group override redundancy_factor
    last_covered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # для приоритизации в planner
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Keyword(Base):
    __tablename__ = "keywords"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    word: Mapped[str] = mapped_column(String(256))
    is_regex: Mapped[bool] = mapped_column(Boolean, default=False)
    is_blacklist: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    __table_args__ = (UniqueConstraint("word", "is_blacklist", name="uq_word_type"),)


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True, index=True)
    tg_message_id: Mapped[int] = mapped_column(BigInteger, index=True)
    chat_id: Mapped[int] = mapped_column(BigInteger, index=True)
    chat_title: Mapped[str] = mapped_column(String(512), default="")
    chat_username: Mapped[str | None] = mapped_column(String(128), nullable=True)
    chat_type: Mapped[str] = mapped_column(String(32), default="group")
    sender_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    sender_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    text: Mapped[str] = mapped_column(Text, default="")
    keyword: Mapped[str | None] = mapped_column(String(256), nullable=True, index=True)
    link: Mapped[str | None] = mapped_column(String(512), nullable=True)
    is_outgoing: Mapped[bool] = mapped_column(Boolean, default=False)
    reply_to_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    media_type: Mapped[str | None] = mapped_column(String(32), nullable=True)  # photo|video|document|voice|sticker
    media_path: Mapped[str | None] = mapped_column(String(512), nullable=True)  # локальный путь к скачанному файлу
    date: Mapped[datetime] = mapped_column(DateTime, index=True, server_default=func.now())

    __table_args__ = (UniqueConstraint("chat_id", "tg_message_id", name="uq_msg"),)


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


class Proxy(Base):
    __tablename__ = "proxies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    url: Mapped[str] = mapped_column(String(512), unique=True)
    label: Mapped[str | None] = mapped_column(String(128), nullable=True)
    type: Mapped[str] = mapped_column(String(16), default="socks5")
    country: Mapped[str | None] = mapped_column(String(8), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="unknown")  # unknown|checking|alive|dead|timeout
    last_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_check: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    note: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class JoinLog(Base):
    __tablename__ = "join_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(Integer, ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    chat_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    target: Mapped[str] = mapped_column(String(256))  # @username or invite hash
    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    joined_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)


class Pool(Base):
    __tablename__ = "pools"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)  # first_name|last_name|username|photo
    name: Mapped[str] = mapped_column(String(128), default="")
    note: Mapped[str | None] = mapped_column(String(512), nullable=True)
    hide_phone: Mapped[bool] = mapped_column(Boolean, default=True)  # удобно держать тут флаг
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class PoolEntry(Base):
    __tablename__ = "pool_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pool_id: Mapped[int] = mapped_column(Integer, ForeignKey("pools.id", ondelete="CASCADE"), index=True)
    value: Mapped[str] = mapped_column(Text)  # для текста — сама строка; для photo — путь к файлу
    used_by_account_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True, index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class ChatList(Base):
    __tablename__ = "chat_lists"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(256))
    description: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    tenant_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)  # NULL = public/system
    is_public: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class ChatListMember(Base):
    __tablename__ = "chat_list_members"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    list_id: Mapped[int] = mapped_column(Integer, ForeignKey("chat_lists.id", ondelete="CASCADE"), index=True)
    chat_id: Mapped[int] = mapped_column(BigInteger, index=True)
    added_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    __table_args__ = (UniqueConstraint("list_id", "chat_id", name="uq_list_chat"),)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(32), default="admin")  # admin|user
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_login: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class DiscoveryQuery(Base):
    __tablename__ = "discovery_queries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    term: Mapped[str] = mapped_column(String(256))           # фактический поисковый запрос
    region: Mapped[str | None] = mapped_column(String(64), nullable=True)
    city: Mapped[str | None] = mapped_column(String(128), nullable=True)
    category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_found: Mapped[int] = mapped_column(Integer, default=0)
    total_found: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    __table_args__ = (UniqueConstraint("term", name="uq_disc_term"),)


class DiscoveryResult(Base):
    __tablename__ = "discovery_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    query_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("discovery_queries.id", ondelete="SET NULL"), nullable=True, index=True)
    chat_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    username: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(512), default="")
    about: Mapped[str | None] = mapped_column(Text, nullable=True)
    chat_type: Mapped[str] = mapped_column(String(32), default="channel")  # channel|supergroup|group
    members_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    region: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    city: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    category: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    score: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)  # pending|approved|rejected|imported
    found_via: Mapped[str | None] = mapped_column(String(256), nullable=True)
    discovered_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)

    __table_args__ = (UniqueConstraint("username", name="uq_disc_username"),)


class Lead(Base):
    """Лид — действенный сигнал, выделенный из Message по keyword.

    Lead — это product-сущность: им управляет менеджер (claim, статус, заметка),
    тогда как Message — сырой поток. Один Message = максимум один Lead
    (поэтому unique по message_id).
    """
    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)  # под будущий multi-tenancy
    message_id: Mapped[int] = mapped_column(Integer, ForeignKey("messages.id", ondelete="CASCADE"), index=True)
    account_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True, index=True)
    chat_id: Mapped[int] = mapped_column(BigInteger, index=True)
    chat_title: Mapped[str] = mapped_column(String(512), default="")
    chat_username: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sender_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    sender_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    text: Mapped[str] = mapped_column(Text, default="")
    keyword: Mapped[str] = mapped_column(String(256), index=True)
    link: Mapped[str | None] = mapped_column(String(512), nullable=True)
    score: Mapped[int] = mapped_column(Integer, default=0, index=True)            # 0..100
    status: Mapped[str] = mapped_column(String(16), default="new", index=True)    # new|claimed|done|rejected
    claimed_by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    __table_args__ = (UniqueConstraint("message_id", name="uq_lead_message"),)


# ---------------------------------------------------------------------------
# Warmup: прогрев аккаунтов
# ---------------------------------------------------------------------------

class WarmupSession(Base):
    """Активная программа прогрева для одного аккаунта.

    Один аккаунт = одна активная сессия (enforced по unique account_id).
    Фазы:
      lurk (дни 1-3):    join 2-4 chats, set bio/photo, read dialogs
      engage (4-7):      read messages, react emojis, view channels
      active (8-14):     send DM, post in group, вёт

    status: planned|running|paused|completed|failed|cancelled
    """
    __tablename__ = "warmup_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    account_id: Mapped[int] = mapped_column(Integer, ForeignKey("accounts.id", ondelete="CASCADE"), index=True)

    program: Mapped[str] = mapped_column(String(32), default="standard_14d")  # standard_14d|fast_7d|careful_21d
    status: Mapped[str] = mapped_column(String(16), default="planned", index=True)
    current_phase: Mapped[str] = mapped_column(String(16), default="lurk")  # lurk|engage|active
    current_day: Mapped[int] = mapped_column(Integer, default=1)
    total_days: Mapped[int] = mapped_column(Integer, default=14)

    # per-day квоты: берутся из конфига program, хранятся копией на случай изменения
    plan_json: Mapped[str] = mapped_column(Text, default="{}")   # JSON — план расписания по дням
    stats_json: Mapped[str] = mapped_column(Text, default="{}")  # JSON — счётчики выполненных действий

    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_action_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    next_action_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)

    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    __table_args__ = (UniqueConstraint("account_id", name="uq_warmup_account"),)


class WarmupAction(Base):
    """Журнал действий, выполненных в рамках прогрева.

    Хранит: что делали, когда, к чему (chat/peer), результат.
    Используется UI для показа прогресса и для защиты от дублей.
    """
    __tablename__ = "warmup_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(Integer, ForeignKey("warmup_sessions.id", ondelete="CASCADE"), index=True)
    account_id: Mapped[int] = mapped_column(Integer, index=True)
    day: Mapped[int] = mapped_column(Integer, default=1)
    phase: Mapped[str] = mapped_column(String(16), default="lurk")
    action: Mapped[str] = mapped_column(String(32), index=True)
    # join|leave|read_dialog|react|view|set_bio|set_photo|set_username|send_dm|post|typing|contact_save
    target: Mapped[str | None] = mapped_column(String(256), nullable=True)  # @username / chat_id / emoji / etc.
    ok: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)


class FailoverEvent(Base):
    """Журнал решений оркестратора: reassign, promote, demote, reserve_activate."""
    __tablename__ = "failover_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    # reassign|promote|demote|reserve_activate|coverage_alert|cooldown_set
    at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    details_json: Mapped[str] = mapped_column(Text, default="{}")


class DiscoverySessionPlan(Base):
    """Прегенерированные на день paced-сессии discovery.

    Каждая запись = одна будущая сессия (≈4 запроса), запланированная
    на конкретное время через jitter в active-окне.
    """
    __tablename__ = "discovery_session_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    day: Mapped[str] = mapped_column(String(10), index=True)  # YYYY-MM-DD
    session_idx: Mapped[int] = mapped_column(Integer, default=0)
    fires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    # pending|running|done|skipped|failed
    account_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    queries_count: Mapped[int] = mapped_column(Integer, default=4)
    scanned: Mapped[int] = mapped_column(Integer, default=0)
    found: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
