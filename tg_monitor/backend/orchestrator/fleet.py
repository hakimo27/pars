"""Fleet — аудит резерва, общая сводка по парку.

`audit_reserves` периодически проверяет соотношение healthy/total.
Если упало ниже `reserve_activate_threshold` — стартует warmup `fast_7d`
у нескольких reserve-аккаунтов. По его завершении они автоматически
промоутятся в crawler (см. warmup_engine._on_complete).

Решение через warmup, а не прямой promote — критично: непрогретый
reserve, мгновенно поднятый в production, получает бан в день 1.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from database import AsyncSessionLocal
from events import emit
from models import Account, WarmupSession

from . import settings as orch_settings
from . import failover as orch_failover

logger = logging.getLogger(__name__)


HEALTHY = ("online", "connecting")


async def fleet_snapshot(s: AsyncSession) -> dict[str, Any]:
    """Сводка по парку — для UI и для решений audit_reserves."""
    cfg = await orch_settings.get_settings(s)
    rows = (await s.execute(
        select(Account).where(Account.enabled == True)            # noqa: E712
    )).scalars().all()
    by_role: dict[str, dict[str, int]] = {}
    healthy_crawlers = 0
    total_crawlers = 0
    warming = 0
    flood = 0
    ignored = 0
    now = datetime.utcnow()
    for a in rows:
        rk = a.role or "crawler"
        b = by_role.setdefault(rk, {"total": 0, "healthy": 0, "warming": 0, "flood": 0, "banned": 0})
        b["total"] += 1
        if a.status in HEALTHY:
            b["healthy"] += 1
        if a.warmup_until and a.warmup_until > now:
            b["warming"] += 1
            warming += 1
        if a.flood_until and a.flood_until > now:
            b["flood"] += 1
            flood += 1
        if a.status == "banned":
            b["banned"] += 1
        if a.orchestrator_ignore:
            ignored += 1
        if rk == "crawler":
            total_crawlers += 1
            if a.status in HEALTHY and not a.orchestrator_ignore \
               and not (a.warmup_until and a.warmup_until > now) \
               and not (a.flood_until and a.flood_until > now):
                healthy_crawlers += 1
    ratio = healthy_crawlers / max(1, total_crawlers)
    return {
        "by_role": by_role,
        "totals": {
            "all": len(rows),
            "warming": warming,
            "flood_cooldown": flood,
            "orchestrator_ignored": ignored,
            "healthy_crawlers": healthy_crawlers,
            "total_crawlers": total_crawlers,
        },
        "healthy_ratio": round(ratio, 3),
        "config": {
            "reserve_activate_threshold": cfg["reserve_activate_threshold"],
            "reserve_pool_size_pct": cfg["reserve_pool_size_pct"],
            "auto_promote_enabled": cfg["auto_promote_enabled"],
        },
    }


async def audit_reserves() -> dict[str, Any]:
    """Cron каждые ~10 мин. Если healthy/total_crawlers ниже порога —
    стартует warmup fast_7d у части reserve-аккаунтов, чтобы парк
    через неделю восстановился.

    Лимит: за один тик стартуем не больше N резервов
    (= max(1, total_crawlers - healthy_crawlers)).
    """
    async with AsyncSessionLocal() as s:
        cfg = await orch_settings.get_settings(s)
        snap = await fleet_snapshot(s)
        threshold = float(cfg.get("reserve_activate_threshold", 0.6))
        ratio = snap["healthy_ratio"]
        if ratio >= threshold:
            return {"skipped": "healthy_above_threshold", "ratio": ratio}

        deficit = max(1, snap["totals"]["total_crawlers"] - snap["totals"]["healthy_crawlers"])

        # candidates: enabled reserves, не warming, не на flood
        now = datetime.utcnow()
        cand = (await s.execute(
            select(Account).where(
                Account.enabled == True,                            # noqa: E712
                Account.role == "reserve",
                Account.orchestrator_ignore == False,               # noqa: E712
            )
        )).scalars().all()
        cand = [a for a in cand
                if not (a.warmup_until and a.warmup_until > now)
                and not (a.flood_until and a.flood_until > now)]
        if not cand:
            await orch_failover._log_event(
                s, account_id=None, kind="reserve_activate",
                ratio=ratio, deficit=deficit, started=0,
                hint="no eligible reserve accounts",
            )
            return {"skipped": "no_eligible_reserves", "deficit": deficit}

        # сколько стартанём за этот тик
        to_start = cand[:deficit]

        from warmup_engine import start_session
        started: list[int] = []
        for a in to_start:
            try:
                r = await start_session(s, a.id, program="fast_7d")
                if r.get("ok") and not r.get("existing"):
                    started.append(a.id)
            except Exception as e:
                logger.warning("audit_reserves: start_session failed aid=%s: %s", a.id, e)

        await orch_failover._log_event(
            s, account_id=None, kind="reserve_activate",
            ratio=ratio, deficit=deficit, started=len(started),
            account_ids=started, program="fast_7d",
        )
        if started:
            await emit("orchestrator_status", {
                "kind": "reserve_activated", "ratio": ratio,
                "started_account_ids": started,
            })
        return {"ok": True, "ratio": ratio, "deficit": deficit, "started": started}
