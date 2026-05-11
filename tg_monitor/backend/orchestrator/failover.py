"""Failover state machine.

Цикл:
  1. Подписка на WS-event `account_status` фиксирует degraded_at.
  2. Cron `failover_scan` каждые 30s проходит по аккаунтам с
     degraded_at != null. Если прошло >= failover_grace_sec и аккаунт
     всё ещё нездоровый — запускаем reassign.
  3. reassign_account: для каждой группы этого crawler-а считаем
     текущее покрытие; группы под min_redundancy переходят к новому
     healthy-crawler через scheduler.enqueue_join_actions (paced).
  4. Если auto_demote_on_ban_enabled и status='banned' — аккаунт
     переводится в enabled=False.
  5. Журнал в FailoverEvent.

Защиты:
  * semaphore failover_max_concurrent — не больше N параллельных reassign;
  * anti-flap: failover_anti_flap_min минут — не reassign того же aid повторно.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from database import AsyncSessionLocal
from events import emit
from models import Account, AccountGroup, FailoverEvent, Group

from . import settings as orch_settings
from . import scheduler as orch_scheduler

logger = logging.getLogger(__name__)


HEALTHY = ("online", "connecting")
DEGRADED = ("banned", "flood", "error")


# ---------------------------------------------------------------------------
# Журнал

async def _log_event(s: AsyncSession, *, account_id: int | None, kind: str, **details) -> FailoverEvent:
    ev = FailoverEvent(account_id=account_id, kind=kind, details_json=json.dumps(details))
    s.add(ev)
    await s.commit()
    await emit("failover_event", {
        "id": ev.id, "account_id": account_id, "kind": kind, "details": details,
    })
    return ev


# ---------------------------------------------------------------------------
# Hook from event-bus (вызывается из main.on_redis_event перехватчика)

async def on_account_status(msg_data: dict) -> None:
    """Подписчик WS-события 'account_status'. Фиксирует degraded_at когда
    статус впервые уходит в banned/flood/error и сбрасывает при возврате."""
    aid = int(msg_data.get("account_id") or 0)
    status = (msg_data.get("status") or "").lower()
    if not aid:
        return
    async with AsyncSessionLocal() as s:
        a = await s.get(Account, aid)
        if not a:
            return
        if status in DEGRADED:
            if a.degraded_at is None:
                a.degraded_at = datetime.utcnow()
                await s.commit()
        elif status in HEALTHY:
            if a.degraded_at is not None or a.failover_applied_at is not None:
                a.degraded_at = None
                a.failover_applied_at = None
                await s.commit()


# ---------------------------------------------------------------------------
# Reassign

async def _pick_healthy_replacement(
    s: AsyncSession, *, exclude_acc_ids: set[int], chat_id: int,
) -> Account | None:
    """Выбрать healthy-crawler с минимальной нагрузкой, не уже в группе."""
    cfg = await orch_settings.get_settings(s)
    iso = bool(cfg.get("warmup_isolation_enabled", True))
    target_pct = int(cfg.get("target_coverage_pct", 70))
    now = datetime.utcnow()

    # уже привязанные к группе
    in_group = set((await s.execute(
        select(AccountGroup.account_id).where(AccountGroup.chat_id == chat_id)
    )).scalars().all())

    candidates = (await s.execute(
        select(Account).where(
            Account.enabled == True,                              # noqa: E712
            Account.role == "crawler",
            Account.status == "online",
            Account.orchestrator_ignore == False,                 # noqa: E712
        )
    )).scalars().all()

    # вычислим load и slack
    aids = [a.id for a in candidates if a.id not in in_group and a.id not in exclude_acc_ids]
    if not aids:
        return None
    loads = dict((await s.execute(
        select(AccountGroup.account_id, func.count(AccountGroup.id))
        .where(AccountGroup.account_id.in_(aids))
        .group_by(AccountGroup.account_id)
    )).all())
    best: tuple[Account, int] | None = None
    for a in candidates:
        if a.id not in aids:
            continue
        if iso and a.warmup_until and a.warmup_until > now:
            continue
        if a.flood_until and a.flood_until > now:
            continue
        load = int(loads.get(a.id, 0) or 0)
        target = int((a.max_groups or 0) * target_pct / 100)
        if load >= target:
            continue
        score = load
        if best is None or score < best[1]:
            best = (a, score)
    return best[0] if best else None


async def reassign_account(account_id: int) -> dict:
    """Перенаправляем группы payload-аккаунта на healthy-crawler через paced-очередь."""
    async with AsyncSessionLocal() as s:
        cfg = await orch_settings.get_settings(s)
        if not cfg.get("auto_failover_enabled", True):
            return {"skipped": "failover_disabled"}

        a = await s.get(Account, account_id)
        if not a:
            return {"skipped": "not_found"}
        # anti-flap
        if a.failover_applied_at:
            cooldown = cfg.get("failover_anti_flap_min", 10)
            if datetime.utcnow() - a.failover_applied_at < timedelta(minutes=int(cooldown)):
                return {"skipped": "anti_flap"}

        # все группы этого аккаунта
        rows = (await s.execute(
            select(AccountGroup.chat_id, Group.title, Group.username, Group.enabled, Group.coverage_target)
            .join(Group, Group.chat_id == AccountGroup.chat_id)
            .where(AccountGroup.account_id == account_id)
        )).all()
        groups = [{"chat_id": r[0], "title": r[1], "username": r[2],
                   "enabled": r[3], "coverage_target": r[4]} for r in rows]

        redundancy = int(cfg.get("redundancy_factor", 2))
        min_red = int(cfg.get("min_redundancy", 1))

        actions: list[dict] = []
        already_pulled = {account_id}
        underprotected = 0
        for g in groups:
            if not g["enabled"] or not g["username"]:
                continue
            wanted = int(g["coverage_target"] or redundancy)
            # текущее healthy покрытие (исключая выпавший)
            cur = (await s.execute(
                select(func.count())
                .select_from(AccountGroup).join(Account, Account.id == AccountGroup.account_id)
                .where(
                    AccountGroup.chat_id == g["chat_id"],
                    AccountGroup.account_id != account_id,
                    Account.enabled == True,                       # noqa: E712
                    Account.role == "crawler",
                    Account.status == "online",
                )
            )).scalar_one() or 0
            cur = int(cur)
            if cur >= wanted:
                continue
            if cur < min_red:
                underprotected += 1
            need = wanted - cur
            for _ in range(need):
                cand = await _pick_healthy_replacement(s, exclude_acc_ids=already_pulled, chat_id=g["chat_id"])
                if not cand:
                    break
                already_pulled.add(cand.id)
                actions.append({
                    "chat_id": g["chat_id"],
                    "username": g["username"],
                    "account_id": cand.id,
                    "reason": "failover",
                })

        # Применяем (paced) — не дёргаем join_one тут синхронно
        queued = 0
        if actions:
            queued = await orch_scheduler.enqueue_join_actions(actions)

        # Demote (если включено)
        demoted = False
        if cfg.get("auto_demote_on_ban_enabled", True) and a.status == "banned":
            a.enabled = False
            demoted = True

        a.failover_applied_at = datetime.utcnow()
        await s.commit()

        await _log_event(
            s, account_id=account_id, kind="reassign",
            groups_total=len(groups), under_min_redundancy=underprotected,
            queued=queued, actions_planned=len(actions), demoted=demoted,
        )
        return {
            "ok": True, "account_id": account_id,
            "groups_total": len(groups), "actions_planned": len(actions),
            "queued": queued, "demoted": demoted,
            "under_min_redundancy": underprotected,
        }


# ---------------------------------------------------------------------------
# Cron-tick

_failover_sema: asyncio.Semaphore | None = None


async def failover_scan() -> dict:
    """Cron каждые 30s. Находит degraded > grace и стартует reassign под лимитом."""
    global _failover_sema
    async with AsyncSessionLocal() as s:
        cfg = await orch_settings.get_settings(s)
        if not cfg.get("auto_failover_enabled", True):
            return {"skipped": "disabled"}
        grace = int(cfg.get("failover_grace_sec", 120))
        max_par = int(cfg.get("failover_max_concurrent", 5))
        if _failover_sema is None or _failover_sema._value != max_par:  # type: ignore[attr-defined]
            _failover_sema = asyncio.Semaphore(max_par)

        threshold = datetime.utcnow() - timedelta(seconds=grace)
        rows = (await s.execute(
            select(Account).where(
                Account.degraded_at.is_not(None),
                Account.degraded_at <= threshold,
                Account.status.in_(DEGRADED),
            )
        )).scalars().all()
        candidates = [a.id for a in rows]

    if not candidates:
        return {"checked": 0, "reassigned": 0}

    async def _run(aid: int):
        async with _failover_sema:
            try:
                return await reassign_account(aid)
            except Exception as e:
                logger.exception("failover reassign failed aid=%s: %s", aid, e)
                return {"error": str(e), "account_id": aid}

    results = await asyncio.gather(*[_run(a) for a in candidates])
    return {"checked": len(candidates), "results": results}


# ---------------------------------------------------------------------------
# Журнал API helper

async def list_events(s: AsyncSession, *, limit: int = 100, kind: str | None = None,
                       account_id: int | None = None) -> list[dict]:
    q = select(FailoverEvent).order_by(FailoverEvent.id.desc()).limit(min(limit, 500))
    if kind:
        q = q.where(FailoverEvent.kind == kind)
    if account_id:
        q = q.where(FailoverEvent.account_id == account_id)
    rows = (await s.execute(q)).scalars().all()
    out = []
    for ev in rows:
        try:
            details = json.loads(ev.details_json or "{}")
        except Exception:
            details = {}
        out.append({
            "id": ev.id, "account_id": ev.account_id, "kind": ev.kind,
            "at": ev.at.isoformat() if ev.at else None,
            "details": details,
        })
    return out
