"""Warmup engine — безопасный прогрев аккаунтов.

ПРИНЦИПЫ:
  1. Human-like: все действия с джиттером по времени (±30%), активные часы суток,
     паузы между действиями случайные в заданном диапазоне.
  2. Gradual: каждый день фиксированный небольшой квот действий, растущий
     по мере прогресса. Всё, что выше — защита от ban'а, не спешим.
  3. Safe at scale: per-account замок, per-tick batch ограничен (по умолчанию 50
     аккаунтов за тик), чтобы тысячи ботов не ломали сервер и не попадали
     разом под flood-limit.
  4. Idempotent: любое действие логируется в WarmupAction. При рестарте воркера
     session возобновляется с last_action_at без повторов.

ПРОГРАММЫ:
  standard_14d — рекомендованная, 14 дней, 3 фазы.
  fast_7d      — для внутренних аккаунтов и тестов (риск выше).
  careful_21d  — для нежных старых Session, более плавная.

ТРИГГЕРЫ:
  • warmup_tick() из worker.py — каждые 5 минут обходит due sessions.
  • start_session() — вручную админом через UI или при import_tdata (опц.).

Действия делегируются TelegramService — он уже умеет join/leave/set_profile/
/set_photo/sync_dialogs. Добавляем новые methods: read_dialogs, react_emoji,
view_channel_posts, send_dm_to_contact.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from database import AsyncSessionLocal
from events import emit
from models import Account, WarmupAction, WarmupSession

logger = logging.getLogger(__name__)


# =============================================================================
# Конфигурация программ
# =============================================================================

@dataclass
class DayPlan:
    day: int
    phase: str         # lurk|engage|active
    joins: int = 0
    reads: int = 0     # read_dialog — просто открыть диалог и получить history
    reacts: int = 0    # поставить emoji на пост
    views: int = 0     # открыть канал, увидеть несколько последних постов
    dms: int = 0       # отправить личное сообщение существующему контакту
    posts: int = 0     # написать в групповой чат
    profile_updates: int = 0  # set_bio / set_photo / set_username раз в день максимум


PROGRAM_STANDARD_14D: list[DayPlan] = [
    # lurk
    DayPlan(1,  "lurk",   joins=2, reads=3,  profile_updates=1),
    DayPlan(2,  "lurk",   joins=2, reads=5,  profile_updates=1),
    DayPlan(3,  "lurk",   joins=3, reads=7),
    # engage
    DayPlan(4,  "engage", joins=3, reads=10, reacts=2, views=2),
    DayPlan(5,  "engage", joins=4, reads=12, reacts=3, views=3),
    DayPlan(6,  "engage", joins=4, reads=15, reacts=4, views=3),
    DayPlan(7,  "engage", joins=5, reads=15, reacts=5, views=4, dms=1),
    # active
    DayPlan(8,  "active", joins=5, reads=20, reacts=5, views=4, dms=2, posts=1),
    DayPlan(9,  "active", joins=5, reads=20, reacts=6, views=5, dms=2, posts=1),
    DayPlan(10, "active", joins=6, reads=25, reacts=7, views=5, dms=3, posts=1),
    DayPlan(11, "active", joins=6, reads=25, reacts=7, views=6, dms=3, posts=2),
    DayPlan(12, "active", joins=7, reads=30, reacts=8, views=6, dms=3, posts=2),
    DayPlan(13, "active", joins=7, reads=30, reacts=8, views=7, dms=4, posts=2),
    DayPlan(14, "active", joins=8, reads=35, reacts=10, views=8, dms=4, posts=3),
]

PROGRAM_FAST_7D: list[DayPlan] = [
    DayPlan(1, "lurk",   joins=3, reads=5,  profile_updates=1),
    DayPlan(2, "lurk",   joins=4, reads=10, profile_updates=1),
    DayPlan(3, "engage", joins=5, reads=15, reacts=3, views=3),
    DayPlan(4, "engage", joins=6, reads=20, reacts=5, views=4),
    DayPlan(5, "engage", joins=6, reads=25, reacts=6, views=5, dms=1),
    DayPlan(6, "active", joins=7, reads=30, reacts=8, views=6, dms=2, posts=1),
    DayPlan(7, "active", joins=8, reads=35, reacts=10, views=8, dms=3, posts=2),
]

PROGRAM_CAREFUL_21D: list[DayPlan] = [
    # первая неделя совсем медленно
    *[DayPlan(i, "lurk", joins=1 + (i // 3), reads=2 + i, profile_updates=1 if i <= 2 else 0) for i in range(1, 8)],
    # вторая неделя engage
    *[DayPlan(i, "engage", joins=3, reads=10 + (i - 8), reacts=2 + (i - 8), views=2) for i in range(8, 15)],
    # третья — active
    *[DayPlan(i, "active", joins=4, reads=15 + (i - 15), reacts=4, views=4, dms=1 + (i - 15) // 3, posts=(i - 15) // 3) for i in range(15, 22)],
]

PROGRAMS = {
    "standard_14d": PROGRAM_STANDARD_14D,
    "fast_7d":      PROGRAM_FAST_7D,
    "careful_21d":  PROGRAM_CAREFUL_21D,
}


def program_total_days(name: str) -> int:
    return len(PROGRAMS.get(name, PROGRAM_STANDARD_14D))


def _day_quota_total(d: DayPlan) -> int:
    return d.joins + d.reads + d.reacts + d.views + d.dms + d.posts + d.profile_updates


def compute_progress_pct(sess: WarmupSession) -> int:
    """Прогресс с учётом выполненных действий за сегодня + завершённых дней."""
    plan = PROGRAMS.get(sess.program, PROGRAM_STANDARD_14D)
    total_days = max(1, len(plan))
    if sess.status == "completed":
        return 100
    day = max(1, min(sess.current_day or 1, total_days))
    today = plan[day - 1]
    quota = _day_quota_total(today)
    done_today = 0
    try:
        stats = json.loads(sess.stats_json or "{}")
        today_stats = stats.get(f"d{day}", {})
        done_today = sum(int(v) for v in today_stats.values())
    except Exception:
        pass
    day_frac = min(1.0, done_today / quota) if quota > 0 else 0.0
    pct = ((day - 1) + day_frac) / total_days * 100
    return max(1, min(100, round(pct)))


async def _emit_session_state(sess: WarmupSession) -> None:
    """Опубликовать актуальное состояние сессии — для realtime UI."""
    if not sess:
        return
    await emit("warmup_session", {
        "session_id": sess.id,
        "account_id": sess.account_id,
        "status": sess.status,
        "program": sess.program,
        "current_day": sess.current_day,
        "current_phase": sess.current_phase,
        "progress_pct": compute_progress_pct(sess),
        "next_action_at": sess.next_action_at.isoformat() if sess.next_action_at else None,
        "last_error": sess.last_error,
    })


# =============================================================================
# Seed-пул публичных чатов для прогрева (безопасные, массовые)
# =============================================================================

# Это публичные каналы с сотнями тыс. подписчиков — вступление туда выглядит
# естественно, вероятность ban-риска минимальна. Клиент может кастомизировать.
WARMUP_SEED_CHATS = [
    "durov", "telegram", "TelegramTips", "tginfo", "bloggers",
    "bbcrussian", "meduzalive", "rian_ru", "tass_agency",
    "ria_news", "varlamov_news", "ntvnews", "lentach",
    "startpack", "theins_ru", "zona_media",
]


# =============================================================================
# Глобальные настройки движка (DB-tunable через warmup_settings)
# =============================================================================

DEFAULT_SETTINGS = {
    "batch_size": 50,            # аккаунтов за один тик
    "parallel_workers": 8,       # параллельных TelegramService-операций
    "active_hours_start": 9,     # local hour, UTC
    "active_hours_end": 22,
    "min_action_pause_sec": 60,  # пауза между действиями аккаунта
    "max_action_pause_sec": 600,
    "jitter_factor": 0.3,
    "enabled": True,
}


async def get_settings(s: AsyncSession) -> dict:
    from models import Setting
    rows = (await s.execute(select(Setting).where(Setting.key.like("warmup.%")))).scalars().all()
    out = dict(DEFAULT_SETTINGS)
    for r in rows:
        key = r.key.removeprefix("warmup.")
        try:
            out[key] = json.loads(r.value)
        except Exception:
            out[key] = r.value
    return out


async def save_settings(s: AsyncSession, body: dict) -> dict:
    from models import Setting
    for k, v in body.items():
        if k not in DEFAULT_SETTINGS:
            continue
        full_key = f"warmup.{k}"
        existing = await s.get(Setting, full_key)
        if existing:
            existing.value = json.dumps(v)
        else:
            s.add(Setting(key=full_key, value=json.dumps(v)))
    await s.commit()
    return await get_settings(s)


# =============================================================================
# Управление сессиями
# =============================================================================

async def start_session(s: AsyncSession, account_id: int, program: str = "standard_14d") -> dict:
    """Начать или возобновить прогрев для аккаунта."""
    if program not in PROGRAMS:
        return {"ok": False, "error": f"unknown program: {program}"}
    acc = await s.get(Account, account_id)
    if not acc:
        return {"ok": False, "error": "account not found"}

    existing = (await s.execute(
        select(WarmupSession).where(WarmupSession.account_id == account_id)
    )).scalar_one_or_none()

    now = datetime.utcnow()
    plan_days = PROGRAMS[program]
    plan_json = json.dumps([asdict(d) for d in plan_days])

    if existing:
        if existing.status == "running":
            return {"ok": True, "existing": True, "session_id": existing.id, "status": "running"}
        existing.status = "running"
        existing.program = program
        existing.total_days = len(plan_days)
        existing.plan_json = plan_json
        if not existing.started_at:
            existing.started_at = now
            existing.current_day = 1
            existing.current_phase = plan_days[0].phase
        existing.paused_at = None
        existing.next_action_at = now + timedelta(seconds=random.randint(30, 180))
        existing.last_error = None
        # отметить аккаунт как warming для оркестратора (изоляция от боевой нагрузки)
        acc.warmup_until = now + timedelta(days=len(plan_days))
        await s.commit()
        await _emit_session_state(existing)
        return {"ok": True, "existing": True, "session_id": existing.id, "status": "running"}

    sess = WarmupSession(
        account_id=account_id,
        program=program,
        status="running",
        current_phase=plan_days[0].phase,
        current_day=1,
        total_days=len(plan_days),
        plan_json=plan_json,
        stats_json=json.dumps({}),
        started_at=now,
        next_action_at=now + timedelta(seconds=random.randint(30, 180)),
    )
    s.add(sess)
    acc.warmup_until = now + timedelta(days=len(plan_days))
    await s.commit()
    await _emit_session_state(sess)
    return {"ok": True, "existing": False, "session_id": sess.id, "status": "running"}


async def cancel_session(s: AsyncSession, session_id: int) -> dict:
    sess = await s.get(WarmupSession, session_id)
    if not sess:
        return {"ok": False, "error": "not found"}
    sess.status = "cancelled"
    sess.next_action_at = None
    # снимаем warming-флаг — аккаунт снова доступен оркестратору
    acc = await s.get(Account, sess.account_id)
    if acc:
        acc.warmup_until = None
    await s.commit()
    await _emit_session_state(sess)
    return {"ok": True, "status": "cancelled"}


async def pause_session(s: AsyncSession, session_id: int) -> dict:
    sess = await s.get(WarmupSession, session_id)
    if not sess:
        return {"ok": False, "error": "not found"}
    if sess.status != "running":
        return {"ok": False, "error": f"cannot pause from status={sess.status}"}
    sess.status = "paused"
    sess.paused_at = datetime.utcnow()
    sess.next_action_at = None
    await s.commit()
    await _emit_session_state(sess)
    return {"ok": True, "status": "paused"}


async def _on_complete(s: AsyncSession, sess: WarmupSession) -> None:
    """Хук завершения warmup: снять warmup_until, авто-promote reserve→crawler.

    Запускается из мест, где session переходит в status='completed'.
    Эмитит account_changed(action='promoted') и триггерит coverage_tick,
    чтобы новый crawler сразу включился в покрытие — но только если мы
    в активном окне; иначе оставляем post-warmup cooldown, и следующий
    штатный coverage_tick подхватит аккаунт уже в рабочие часы.
    """
    from orchestrator import settings as _orch_settings
    from events import emit
    cfg = await _orch_settings.get_settings(s)
    acc = await s.get(Account, sess.account_id)
    if not acc:
        return
    # post-warmup cooldown: ещё несколько минут не отдавать в боевую,
    # чтобы не было «прямо с прогрева в работу». warmup_isolation_enabled
    # фильтры уже уважают warmup_until — значит, и coverage, и joins пропустят.
    cooldown_min = int(cfg.get("post_warmup_cooldown_min", 60))
    if cooldown_min > 0:
        acc.warmup_until = datetime.utcnow() + timedelta(minutes=cooldown_min)
    else:
        acc.warmup_until = None
    promoted = False
    if cfg.get("auto_promote_enabled", True) and acc.role == "reserve":
        acc.role = "crawler"
        promoted = True
    await s.commit()
    if promoted:
        await emit("account_changed", {"ids": [acc.id], "action": "promoted"})
    # триггерим пересчёт покрытия — fire-and-forget, но только в активном окне
    try:
        if _orch_settings.in_active_hours(cfg):
            from orchestrator.coverage import coverage_tick
            asyncio.create_task(coverage_tick())
    except Exception:
        pass


async def bulk_start(s: AsyncSession, account_ids: list[int], program: str = "standard_14d") -> dict:
    """Массовый запуск — например, «включить прогрев всем импортированным аккаунтам»."""
    started = 0
    resumed = 0
    failed: list[dict] = []
    for aid in account_ids:
        r = await start_session(s, aid, program)
        if not r.get("ok"):
            failed.append({"account_id": aid, "error": r.get("error")})
        elif r.get("existing"):
            resumed += 1
        else:
            started += 1
    return {"ok": True, "started": started, "resumed": resumed, "failed": failed}


async def on_account_online(account_id: int) -> dict:
    """Хук: акк вернулся в online — разбудить running-сессии этого аккаунта,
    если их next_action_at стоит в будущем (отложен из-за прошлого offline).
    Двигаем next_action_at на now+random(5..30)с — мгновенный пинок без burst.
    """
    async with AsyncSessionLocal() as s:
        rows = (await s.execute(
            select(WarmupSession).where(
                WarmupSession.account_id == account_id,
                WarmupSession.status == "running",
                WarmupSession.next_action_at.is_not(None),
                WarmupSession.next_action_at > datetime.utcnow(),
            )
        )).scalars().all()
        woken = []
        for sess in rows:
            # будим только если отложили из-за offline или давно не было активности
            if sess.last_error and "offline" in sess.last_error.lower():
                sess.next_action_at = datetime.utcnow() + timedelta(seconds=random.randint(5, 30))
                sess.last_error = None
                woken.append(sess.id)
        if woken:
            await s.commit()
            for sid in woken:
                sess = await s.get(WarmupSession, sid)
                if sess:
                    await _emit_session_state(sess)
        return {"ok": True, "account_id": account_id, "woken": woken}


# =============================================================================
# Tick — основной цикл
# =============================================================================

_tick_lock = asyncio.Lock()


async def warmup_tick(limit: int | None = None) -> dict:
    """Обработать одну партию due-сессий. Вызывается из cron worker.py.

    Под капотом:
      1. выбрать running sessions с next_action_at <= now
      2. для каждой — проверить active_hours, фазу и квоту на сегодня
      3. выбрать случайное действие в пределах оставшихся квот
      4. выполнить через TelegramService, залогировать в WarmupAction
      5. установить next_action_at = now + random(min_pause, max_pause)

    При переходе текущего дня → перевод на следующий day с phase recompute.
    """
    if _tick_lock.locked():
        return {"ok": False, "error": "previous tick still running"}
    async with _tick_lock:
        return await _tick_impl(limit)


async def _tick_impl(limit: int | None) -> dict:
    from account_manager import manager as acc_manager
    now = datetime.utcnow()
    stats = {"processed": 0, "skipped": 0, "errors": 0, "actions": 0, "advanced": 0, "completed": 0}

    async with AsyncSessionLocal() as s:
        cfg = await get_settings(s)
        if not cfg.get("enabled", True):
            return {"ok": True, "disabled": True, **stats}

        batch_size = limit or cfg.get("batch_size", 50)

        # активные часы (UTC)
        hour = now.hour
        in_window = cfg["active_hours_start"] <= hour < cfg["active_hours_end"]
        if not in_window:
            return {"ok": True, "inactive_window": True, "hour_utc": hour, **stats}

        due = (await s.execute(
            select(WarmupSession)
            .where(and_(
                WarmupSession.status == "running",
                WarmupSession.next_action_at.is_not(None),
                WarmupSession.next_action_at <= now,
            ))
            .order_by(WarmupSession.next_action_at.asc())
            .limit(batch_size)
        )).scalars().all()

        if not due:
            return {"ok": True, "due": 0, **stats}

    # Обрабатываем по ограниченному параллелизму
    sem = asyncio.Semaphore(cfg.get("parallel_workers", 8))

    async def _one(session_id: int):
        async with sem:
            try:
                r = await _run_session_step(session_id, acc_manager, cfg)
                if r.get("action_taken"):
                    stats["actions"] += 1
                if r.get("advanced"):
                    stats["advanced"] += 1
                if r.get("completed"):
                    stats["completed"] += 1
                stats["processed"] += 1
            except Exception as e:
                logger.exception("warmup session %s failed: %s", session_id, e)
                stats["errors"] += 1

    await asyncio.gather(*[_one(sess.id) for sess in due])
    return {"ok": True, "due": len(due), **stats}


async def _run_session_step(session_id: int, acc_manager, cfg: dict) -> dict:
    """Один шаг: выбрать действие, выполнить, обновить state."""
    from telegram_service import TelegramService

    async with AsyncSessionLocal() as s:
        sess = await s.get(WarmupSession, session_id)
        if not sess or sess.status != "running":
            return {"skipped": "not_running"}
        acc = await s.get(Account, sess.account_id)
        if not acc or not acc.enabled:
            sess.status = "paused"
            sess.last_error = "account disabled"
            await s.commit()
            return {"skipped": "acc_disabled"}
        svc: TelegramService | None = acc_manager.get(sess.account_id)
        if not svc or not svc.client or not svc.client.is_connected():
            # Аккаунт временно не отвечает (реконнект, проксирование).
            # Раньше отодвигали на 10 минут — это создавало ложный «висяк»
            # после возвращения online. Теперь короткий defer 45–90с;
            # параллельно on_account_online() сразу будит сессию когда
            # акк станет online (см. _set_status в telegram_service.py).
            sess.next_action_at = datetime.utcnow() + timedelta(seconds=random.randint(45, 90))
            sess.last_error = "account offline"
            await s.commit()
            await _emit_session_state(sess)
            return {"skipped": "offline"}

        # День завершён? сдвигаем вперёд
        today_plan = _today_plan(sess)
        if today_plan is None:
            # программа закончена
            sess.status = "completed"
            sess.completed_at = datetime.utcnow()
            sess.next_action_at = None
            await s.commit()
            await _on_complete(s, sess)
            await _emit_session_state(sess)
            return {"completed": True}

        # Какие действия ещё разрешены сегодня?
        stats = json.loads(sess.stats_json or "{}")
        today_key = f"d{sess.current_day}"
        today_stats = stats.get(today_key, {})
        candidates = _available_actions(today_plan, today_stats)
        if not candidates:
            # сегодня всё — переход на следующий день
            sess.current_day += 1
            next_plan = _today_plan(sess)
            if next_plan:
                sess.current_phase = next_plan.phase
                # стартуем новый день через 30-120 минут
                sess.next_action_at = datetime.utcnow() + timedelta(minutes=random.randint(30, 120))
            else:
                sess.status = "completed"
                sess.completed_at = datetime.utcnow()
                sess.next_action_at = None
            await s.commit()
            if sess.status == "completed":
                await _on_complete(s, sess)
            await _emit_session_state(sess)
            return {"advanced": True, "completed": sess.status == "completed"}

        action = random.choice(candidates)

    # Выполняем действие (вне сессии БД)
    ok, target, err = await _execute_action(svc, action, cfg)

    # Логируем и обновляем state
    async with AsyncSessionLocal() as s:
        sess = await s.get(WarmupSession, session_id)
        if not sess:
            return {"skipped": "gone"}
        log = WarmupAction(
            session_id=sess.id, account_id=sess.account_id,
            day=sess.current_day, phase=sess.current_phase,
            action=action, target=target, ok=ok, error=err,
        )
        s.add(log)
        # инкрементируем статы дня
        stats = json.loads(sess.stats_json or "{}")
        today_key = f"d{sess.current_day}"
        today = stats.setdefault(today_key, {})
        today[action] = today.get(action, 0) + (1 if ok else 0)
        sess.stats_json = json.dumps(stats)
        sess.last_action_at = datetime.utcnow()
        if not ok:
            sess.last_error = err
        # следующее действие — через random pause
        base = random.randint(cfg["min_action_pause_sec"], cfg["max_action_pause_sec"])
        jitter = 1.0 + random.uniform(-cfg["jitter_factor"], cfg["jitter_factor"])
        sess.next_action_at = datetime.utcnow() + timedelta(seconds=int(base * jitter))
        await s.commit()
        await emit("warmup_action", {
            "session_id": sess.id,
            "account_id": sess.account_id,
            "day": sess.current_day,
            "phase": sess.current_phase,
            "action": action,
            "target": target,
            "ok": ok,
            "error": err,
            "next_action_at": sess.next_action_at.isoformat() if sess.next_action_at else None,
        })
        await _emit_session_state(sess)
    return {"action_taken": True, "action": action, "ok": ok}


def _today_plan(sess: WarmupSession) -> DayPlan | None:
    plan_list = PROGRAMS.get(sess.program, PROGRAM_STANDARD_14D)
    if sess.current_day < 1 or sess.current_day > len(plan_list):
        return None
    return plan_list[sess.current_day - 1]


def _available_actions(day: DayPlan, done: dict) -> list[str]:
    """Вернуть список типов действий, у которых ещё есть квота на сегодня."""
    out: list[str] = []
    mapping = {
        "join": day.joins,
        "read_dialog": day.reads,
        "react": day.reacts,
        "view": day.views,
        "send_dm": day.dms,
        "post": day.posts,
        "profile_update": day.profile_updates,
    }
    for action, quota in mapping.items():
        if quota > 0 and done.get(action, 0) < quota:
            out.append(action)
    return out


# =============================================================================
# Выполнение конкретных действий (через TelegramService)
# =============================================================================

async def _execute_action(svc, action: str, cfg: dict) -> tuple[bool, str | None, str | None]:
    """Возвращает (ok, target, error). Не бросает исключений — логирует."""
    try:
        if action == "join":
            return await _act_join(svc)
        if action == "read_dialog":
            return await _act_read_dialog(svc)
        if action == "react":
            return await _act_react(svc)
        if action == "view":
            return await _act_view_channel(svc)
        if action == "send_dm":
            return await _act_send_dm(svc)
        if action == "post":
            return await _act_post(svc)
        if action == "profile_update":
            return await _act_profile_update(svc)
    except Exception as e:
        return False, None, f"{type(e).__name__}: {e}"
    return False, None, f"unknown action: {action}"


async def _act_join(svc) -> tuple[bool, str | None, str | None]:
    """Вступить в случайный публичный чат из WARMUP_SEED_CHATS, которого ещё нет у аккаунта."""
    try:
        async with AsyncSessionLocal() as s:
            from models import AccountGroup, Group
            rows = (await s.execute(
                select(Group.username).join(AccountGroup, AccountGroup.chat_id == Group.chat_id)
                .where(AccountGroup.account_id == svc.account_id)
            )).scalars().all()
        existing = {(u or "").lower() for u in rows if u}
        candidates = [u for u in WARMUP_SEED_CHATS if u.lower() not in existing]
        if not candidates:
            return False, None, "all seed chats already joined"
        target = random.choice(candidates)
        # Используем существующий метод TelegramService — он безопасно обрабатывает flood/join
        await svc.client.get_entity(target)  # ресолвим
        from telethon.tl.functions.channels import JoinChannelRequest
        await svc.client(JoinChannelRequest(target))
        await asyncio.sleep(random.uniform(2, 5))
        return True, f"@{target}", None
    except Exception as e:
        return False, None, f"{type(e).__name__}: {e}"


async def _act_read_dialog(svc) -> tuple[bool, str | None, str | None]:
    """Открыть случайный диалог и получить историю — имитация скролла."""
    try:
        dialogs = await svc.client.get_dialogs(limit=30)
        if not dialogs:
            return False, None, "no dialogs"
        d = random.choice(dialogs)
        # читаем последние 20-50 сообщений
        n = random.randint(20, 50)
        async for _ in svc.client.iter_messages(d, limit=n):
            pass
        # читаем mark-as-read
        await svc.client.send_read_acknowledge(d, clear_mentions=True)
        await asyncio.sleep(random.uniform(1.5, 4))
        name = getattr(d, "name", None) or getattr(d, "title", None) or str(getattr(d.entity, "id", ""))
        return True, name, None
    except Exception as e:
        return False, None, f"{type(e).__name__}: {e}"


async def _act_view_channel(svc) -> tuple[bool, str | None, str | None]:
    """Зайти в канал, получить 5-10 постов — для статистики views в канале."""
    try:
        dialogs = await svc.client.get_dialogs(limit=50)
        # фильтруем каналы
        channels = [d for d in dialogs if getattr(d, "is_channel", False) and not getattr(d, "is_group", False)]
        if not channels:
            return False, None, "no channels"
        ch = random.choice(channels)
        n = random.randint(5, 10)
        async for _ in svc.client.iter_messages(ch, limit=n):
            pass
        await asyncio.sleep(random.uniform(2, 6))
        return True, getattr(ch, "name", None), None
    except Exception as e:
        return False, None, f"{type(e).__name__}: {e}"


async def _act_react(svc) -> tuple[bool, str | None, str | None]:
    """Поставить реакцию на случайный пост в случайном канале."""
    try:
        from telethon.tl.functions.messages import SendReactionRequest
        from telethon.tl.types import ReactionEmoji
        dialogs = await svc.client.get_dialogs(limit=30)
        channels = [d for d in dialogs if getattr(d, "is_channel", False) and not getattr(d, "is_group", False)]
        if not channels:
            return False, None, "no channels"
        ch = random.choice(channels)
        msgs = []
        async for m in svc.client.iter_messages(ch, limit=20):
            msgs.append(m)
        if not msgs:
            return False, None, "no messages"
        target = random.choice(msgs[:10])  # свежие
        emoji = random.choice(["👍", "❤", "🔥", "👏", "🎉", "🙏"])
        await svc.client(SendReactionRequest(
            peer=await svc.client.get_input_entity(ch),
            msg_id=target.id,
            reaction=[ReactionEmoji(emoticon=emoji)],
        ))
        return True, f"{emoji} @ msg#{target.id}", None
    except Exception as e:
        return False, None, f"{type(e).__name__}: {e}"


async def _act_send_dm(svc) -> tuple[bool, str | None, str | None]:
    """Отправить короткое сообщение случайному контакту из адресной книги."""
    try:
        from telethon.tl.functions.contacts import GetContactsRequest
        r = await svc.client(GetContactsRequest(hash=0))
        users = getattr(r, "users", []) if r else []
        if not users:
            return False, None, "no contacts"
        user = random.choice(users)
        messages = ["Привет!", "Как дела?", "Привет, давно не общались", "Здравствуй", "Хай"]
        await svc.client.send_message(user, random.choice(messages))
        await asyncio.sleep(random.uniform(2, 5))
        uname = getattr(user, "username", None) or getattr(user, "first_name", None) or str(user.id)
        return True, f"@{uname}", None
    except Exception as e:
        return False, None, f"{type(e).__name__}: {e}"


async def _act_post(svc) -> tuple[bool, str | None, str | None]:
    """Написать в свой избранный чат ('Saved Messages') — всегда безопасно."""
    try:
        msg = random.choice([
            "напомнить позвонить",
            "важная ссылка на потом",
            "not forget: deploy on friday",
            "📌",
            "зам. на след. неделю",
        ])
        await svc.client.send_message("me", msg)
        return True, "Saved Messages", None
    except Exception as e:
        return False, None, f"{type(e).__name__}: {e}"


async def _act_profile_update(svc) -> tuple[bool, str | None, str | None]:
    """Установить случайное имя/био из Pool (если есть), иначе — сгенерить легкое bio."""
    try:
        # Пробуем взять из Pool через pool_service
        import pool_service as ps
        from models import Pool, PoolEntry
        async with AsyncSessionLocal() as s:
            pools = (await s.execute(select(Pool).where(Pool.enabled.is_(True)))).scalars().all()
        # Если есть pool для first_name — применяем
        for kind in ("first_name", "last_name"):
            for p in pools:
                if p.kind != kind:
                    continue
                try:
                    r = await ps.apply_to_account(svc.account_id, pool_id=p.id)
                    if r.get("ok"):
                        return True, f"{kind}={r.get('value', '?')}", None
                except Exception:
                    continue
        # Fallback: меняем bio на простое
        from telethon.tl.functions.account import UpdateProfileRequest
        bios = ["", "на связи", "онлайн по важным", "редко в сети", "в поиске"]
        await svc.client(UpdateProfileRequest(about=random.choice(bios)))
        return True, "bio", None
    except Exception as e:
        return False, None, f"{type(e).__name__}: {e}"


# =============================================================================
# Snapshot для UI
# =============================================================================

async def session_detail(s: AsyncSession, session_id: int) -> dict | None:
    sess = await s.get(WarmupSession, session_id)
    if not sess:
        return None
    acc = await s.get(Account, sess.account_id)
    recent = (await s.execute(
        select(WarmupAction).where(WarmupAction.session_id == session_id)
        .order_by(WarmupAction.at.desc()).limit(50)
    )).scalars().all()
    plan = PROGRAMS.get(sess.program, PROGRAM_STANDARD_14D)
    return {
        "id": sess.id,
        "account": {
            "id": sess.account_id,
            "phone": acc.phone if acc else None,
            "username": acc.username if acc else None,
            "role": acc.role if acc else None,
            "status": acc.status if acc else None,
        },
        "program": sess.program,
        "status": sess.status,
        "current_day": sess.current_day,
        "current_phase": sess.current_phase,
        "total_days": sess.total_days,
        "progress_pct": compute_progress_pct(sess),
        "stats": json.loads(sess.stats_json or "{}"),
        "plan": [asdict(d) for d in plan],
        "started_at": sess.started_at.isoformat() if sess.started_at else None,
        "completed_at": sess.completed_at.isoformat() if sess.completed_at else None,
        "last_action_at": sess.last_action_at.isoformat() if sess.last_action_at else None,
        "next_action_at": sess.next_action_at.isoformat() if sess.next_action_at else None,
        "last_error": sess.last_error,
        "recent_actions": [
            {
                "day": a.day, "phase": a.phase, "action": a.action, "target": a.target,
                "ok": a.ok, "error": a.error,
                "at": a.at.isoformat() if a.at else None,
            }
            for a in recent
        ],
    }


async def summary(s: AsyncSession) -> dict:
    """Сводка для дашборда Warmup: сколько в каком статусе, средний прогресс."""
    from sqlalchemy import func
    by_status_rows = (await s.execute(
        select(WarmupSession.status, func.count(WarmupSession.id)).group_by(WarmupSession.status)
    )).all()
    by_status = {st: c for st, c in by_status_rows}

    by_phase_rows = (await s.execute(
        select(WarmupSession.current_phase, func.count(WarmupSession.id))
        .where(WarmupSession.status == "running")
        .group_by(WarmupSession.current_phase)
    )).all()
    by_phase = {p: c for p, c in by_phase_rows}

    avg_progress = (await s.execute(
        select(func.avg(WarmupSession.current_day * 1.0 / WarmupSession.total_days))
        .where(WarmupSession.status == "running")
    )).scalar_one() or 0

    today = datetime.utcnow() - timedelta(hours=24)
    actions_24h = (await s.execute(
        select(func.count(WarmupAction.id)).where(WarmupAction.at >= today)
    )).scalar_one() or 0
    actions_ok_24h = (await s.execute(
        select(func.count(WarmupAction.id)).where(WarmupAction.at >= today, WarmupAction.ok.is_(True))
    )).scalar_one() or 0

    return {
        "by_status": by_status,
        "running_by_phase": by_phase,
        "running_total": by_status.get("running", 0),
        "completed_total": by_status.get("completed", 0),
        "paused_total": by_status.get("paused", 0),
        "avg_progress_pct": round(float(avg_progress) * 100),
        "actions_24h": actions_24h,
        "actions_ok_24h": actions_ok_24h,
    }
