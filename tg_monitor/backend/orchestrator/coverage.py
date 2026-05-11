"""Coverage planner — кто из crawlers покрывает какие группы.

Принципы:
  * каждая enabled-группа должна быть покрыта `redundancy_factor` живыми
    crawler-аккаунтами (или `Group.coverage_target`, если задан per-group);
  * каждый crawler загружен не больше `target_coverage_pct` от max_groups
    (даёт запас 30% на failover-перетасовки);
  * warming-боты исключаются (если warmup_isolation_enabled);
  * orchestrator_ignore=True — никогда не назначаем планом;
  * flood_until > now — на cooldown, в план не берём.

Возвращает план (диктаторов): что прибавить / что забрать. Применение
делегируется scheduler-у (paced) или ручному admin-эндпоинту (burst).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from account_manager import manager as acc_manager
from database import AsyncSessionLocal
from models import Account, AccountGroup, Group, JoinLog, WarmupSession

from . import settings as orch_settings

logger = logging.getLogger(__name__)


HEALTHY_STATUSES = ("online", "connecting")


@dataclass
class CrawlerSlot:
    account_id: int
    phone: str | None
    role: str
    status: str
    online: bool
    max_groups: int
    load: int
    target_capacity: int
    slack: int
    daily_quota: int
    joins_today: int
    quota_left: int
    flood_until: datetime | None
    warming: bool
    ignored: bool

    def to_dict(self) -> dict:
        return {
            "account_id": self.account_id, "phone": self.phone, "role": self.role,
            "status": self.status, "online": self.online,
            "max_groups": self.max_groups, "load": self.load,
            "target_capacity": self.target_capacity, "slack": self.slack,
            "daily_quota": self.daily_quota, "joins_today": self.joins_today,
            "quota_left": self.quota_left,
            "flood_until": self.flood_until.isoformat() if self.flood_until else None,
            "warming": self.warming, "ignored": self.ignored,
            "utilization_pct": round(self.load / self.max_groups * 100) if self.max_groups else 0,
        }


@dataclass
class GroupCoverage:
    chat_id: int
    title: str
    username: str | None
    enabled: bool
    wanted: int                     # сколько надо покрыть (override или factor)
    current: int                    # сколько здоровых crawler покрывают сейчас
    covered_by: list[int] = field(default_factory=list)   # account_ids (включая degraded — для UI)
    last_covered_at: datetime | None = None

    @property
    def gap(self) -> int:
        return max(0, self.wanted - self.current)

    def to_dict(self) -> dict:
        return {
            "chat_id": self.chat_id, "title": self.title, "username": self.username,
            "enabled": self.enabled, "wanted": self.wanted,
            "current": self.current, "gap": self.gap,
            "covered_by": self.covered_by,
            "last_covered_at": self.last_covered_at.isoformat() if self.last_covered_at else None,
        }


@dataclass
class CoverageAction:
    kind: str                       # "add" | (на будущее: "remove")
    chat_id: int
    title: str
    username: str | None
    account_id: int
    reason: str                     # gap | rebalance | failover

    def to_dict(self) -> dict:
        return {
            "action": self.kind,
            "chat_id": self.chat_id, "title": self.title, "username": self.username,
            "account_id": self.account_id, "reason": self.reason,
        }


# ---------------------------------------------------------------------------
# Сбор состояния парка / групп

async def _load_crawler_slots(s: AsyncSession, cfg: dict[str, Any]) -> list[CrawlerSlot]:
    online_ids = {svc.account_id for svc in acc_manager.all()}
    now = datetime.utcnow()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    accs = (await s.execute(
        select(Account).where(
            Account.enabled == True,                          # noqa: E712
            Account.role == "crawler",
        )
    )).scalars().all()
    if not accs:
        return []

    ids = [a.id for a in accs]
    counts = dict((await s.execute(
        select(AccountGroup.account_id, func.count(AccountGroup.id))
        .where(AccountGroup.account_id.in_(ids))
        .group_by(AccountGroup.account_id)
    )).all())
    joins_today = dict((await s.execute(
        select(JoinLog.account_id, func.count(JoinLog.id))
        .where(JoinLog.account_id.in_(ids), JoinLog.joined_at >= today_start, JoinLog.ok == True)  # noqa: E712
        .group_by(JoinLog.account_id)
    )).all())

    target_pct = int(cfg.get("target_coverage_pct", 70))
    iso = bool(cfg.get("warmup_isolation_enabled", True))

    slots: list[CrawlerSlot] = []
    for a in accs:
        load = int(counts.get(a.id, 0) or 0)
        max_g = int(a.max_groups or 0)
        target_capacity = int(max_g * target_pct / 100) if max_g else 0
        slack = max(0, target_capacity - load)
        warming = bool(iso and a.warmup_until and a.warmup_until > now)
        flood_until = a.flood_until if a.flood_until and a.flood_until > now else None
        slots.append(CrawlerSlot(
            account_id=a.id, phone=a.phone, role=a.role or "crawler",
            status=a.status or "offline", online=a.id in online_ids,
            max_groups=max_g, load=load,
            target_capacity=target_capacity, slack=slack,
            daily_quota=int(a.daily_quota or 0),
            joins_today=int(joins_today.get(a.id, 0) or 0),
            quota_left=max(0, int(a.daily_quota or 0) - int(joins_today.get(a.id, 0) or 0)),
            flood_until=flood_until,
            warming=warming,
            ignored=bool(a.orchestrator_ignore),
        ))
    return slots


async def _load_groups_with_coverage(s: AsyncSession, cfg: dict[str, Any]) -> list[GroupCoverage]:
    """enabled real-groups + кто из crawler сейчас в каждой."""
    redundancy = int(cfg.get("redundancy_factor", 2))

    gs = (await s.execute(
        select(Group).where(
            Group.enabled == True,                                # noqa: E712
            Group.username.is_not(None),
            Group.chat_type != "user",
        )
    )).scalars().all()
    if not gs:
        return []

    chat_ids = [g.chat_id for g in gs]

    # crawler-membership
    rows = (await s.execute(
        select(AccountGroup.chat_id, AccountGroup.account_id, Account.status)
        .join(Account, Account.id == AccountGroup.account_id)
        .where(
            AccountGroup.chat_id.in_(chat_ids),
            Account.enabled == True,                              # noqa: E712
            Account.role == "crawler",
        )
    )).all()

    by_chat: dict[int, list[tuple[int, str]]] = {}
    for cid, aid, st in rows:
        by_chat.setdefault(cid, []).append((aid, st or "offline"))

    out: list[GroupCoverage] = []
    for g in gs:
        members = by_chat.get(g.chat_id, [])
        healthy = [aid for aid, st in members if st in HEALTHY_STATUSES]
        wanted = int(g.coverage_target or redundancy)
        out.append(GroupCoverage(
            chat_id=g.chat_id, title=g.title or "", username=g.username,
            enabled=bool(g.enabled), wanted=wanted, current=len(healthy),
            covered_by=[aid for aid, _ in members],
            last_covered_at=g.last_covered_at,
        ))
    return out


# ---------------------------------------------------------------------------
# План

def _eligible_for_planner(s: CrawlerSlot) -> bool:
    if s.ignored or s.warming:
        return False
    if s.flood_until is not None:
        return False
    if s.status not in HEALTHY_STATUSES:
        return False
    if not s.online:
        return False
    return True


async def compute_plan(
    *,
    use_quota: bool = True,
    max_actions: int = 1000,
    s: AsyncSession | None = None,
) -> dict[str, Any]:
    """Главный планер. Использует actual capacity / coverage снимок и
    возвращает actions (kind='add'). Не применяет!"""
    own_session = s is None
    if own_session:
        s = AsyncSessionLocal()
        await s.__aenter__()
    try:
        cfg = await orch_settings.get_settings(s)
        slots = await _load_crawler_slots(s, cfg)
        groups = await _load_groups_with_coverage(s, cfg)

        eligible = [x for x in slots if _eligible_for_planner(x)]
        # ключ сортировки кандидатов: меньшая нагрузка первой, среди равных — у кого
        # больше slack (target_capacity - load), затем по id для стабильности
        eligible.sort(key=lambda x: (x.load, -x.slack, x.account_id))

        # текущая привязка чтобы не дублировать
        already: dict[int, set[int]] = {}
        for g in groups:
            already[g.chat_id] = set(g.covered_by)

        # сортируем группы: у кого критическая нехватка — первыми;
        # потом по «давно не покрывалась» (None=∞ старо) → по chat_id
        groups_to_fix = [g for g in groups if g.gap > 0]
        groups_to_fix.sort(key=lambda g: (
            -g.gap,
            (g.last_covered_at or datetime.min),
            g.chat_id,
        ))

        local_load = {x.account_id: x.load for x in eligible}
        local_target = {x.account_id: x.target_capacity for x in eligible}
        local_quota = {x.account_id: (x.quota_left if use_quota else 10**6) for x in eligible}

        actions: list[CoverageAction] = []
        for g in groups_to_fix:
            if len(actions) >= max_actions:
                break
            need = g.gap
            for cand in eligible:
                if need <= 0:
                    break
                if cand.account_id in already[g.chat_id]:
                    continue
                if local_load[cand.account_id] >= local_target[cand.account_id]:
                    continue
                if local_quota[cand.account_id] <= 0:
                    continue
                actions.append(CoverageAction(
                    kind="add", chat_id=g.chat_id, title=g.title, username=g.username,
                    account_id=cand.account_id, reason="gap",
                ))
                already[g.chat_id].add(cand.account_id)
                local_load[cand.account_id] += 1
                local_quota[cand.account_id] -= 1
                need -= 1
            # пересортировать только если нагрузки сильно разъехались — экономим O(n log n)
            eligible.sort(key=lambda x: (local_load[x.account_id], -local_target[x.account_id], x.account_id))

        # сводка
        total_groups = len(groups)
        covered = sum(1 for g in groups if g.current >= g.wanted)
        under = sum(1 for g in groups if g.current < int(cfg.get("min_redundancy", 1)))
        # утилизация: load/max_groups усреднённо по eligible
        if eligible:
            util = sum(local_load[x.account_id] for x in eligible) / max(1, sum(x.max_groups for x in eligible))
        else:
            util = 0.0

        bottleneck = None
        if not eligible:
            bottleneck = "no_accounts"
        elif all(local_load[x.account_id] >= local_target[x.account_id] for x in eligible):
            bottleneck = "at_capacity"

        return {
            "generated_at": datetime.utcnow().isoformat(),
            "config": {k: cfg[k] for k in (
                "target_coverage_pct", "redundancy_factor", "min_redundancy",
                "warmup_isolation_enabled", "auto_join_enabled",
            )},
            "fleet_utilization_pct": round(util * 100),
            "totals": {
                "total_groups": total_groups,
                "fully_covered": covered,
                "under_min_redundancy": under,
                "uncovered": sum(1 for g in groups if g.current == 0),
            },
            "bottleneck": bottleneck,
            "slots": [x.to_dict() for x in slots],
            "groups": [g.to_dict() for g in groups],
            "actions": [a.to_dict() for a in actions],
        }
    finally:
        if own_session:
            await s.__aexit__(None, None, None)


# ---------------------------------------------------------------------------
# Применение

async def apply_plan(plan: dict[str, Any], *, mode: str = "paced") -> dict[str, Any]:
    """mode='paced' — кладём в join_queue (scheduler разнесёт по сессиям),
    mode='burst'  — синхронный join_batch на каждом аккаунте.
    """
    actions = plan.get("actions") or []
    if not actions:
        return {"ok": True, "queued": 0, "started": [], "skipped": [], "mode": mode}

    if mode == "paced":
        from .scheduler import enqueue_join_actions
        queued = await enqueue_join_actions(actions)
        return {"ok": True, "queued": queued, "started": [], "skipped": [], "mode": mode}

    # burst — мгновенно через svc.start_auto_join
    by_acc: dict[int, list[str]] = {}
    for a in actions:
        uname = a.get("username")
        if not uname:
            continue
        by_acc.setdefault(int(a["account_id"]), []).append("@" + uname if not uname.startswith("@") else uname)

    started, skipped = [], []
    for aid, targets in by_acc.items():
        svc = acc_manager.get(aid)
        if not svc:
            skipped.append({"account_id": aid, "reason": "offline"})
            continue
        if svc.join_is_running():
            skipped.append({"account_id": aid, "reason": "already_running"})
            continue
        await svc.start_auto_join(
            targets, min_delay=45, max_delay=90, max_joins=len(targets), human_mode=False,
        )
        started.append({"account_id": aid, "queued": len(targets)})
    return {"ok": True, "started": started, "skipped": skipped, "queued": 0, "mode": mode}


# ---------------------------------------------------------------------------
# Cron-tick

async def coverage_tick() -> dict[str, Any]:
    """Вызывается из worker.py с интервалом из настроек.

    Считает план и, если auto_join_enabled — кладёт в paced-очередь.
    Иначе только эмитит coverage_alert (без действий).

    Активные часы: план мы СЧИТАЕМ всегда (для UI и алертов), но
    `apply_plan` пропускаем вне окна — иначе ночью к 9 утра наберётся
    хвост из тысяч задач, и сразу после прогрева аккаунт получит залп.
    """
    from events import emit
    async with AsyncSessionLocal() as s:
        cfg = await orch_settings.get_settings(s)
    plan = await compute_plan()
    auto = bool(cfg.get("auto_join_enabled", True))
    in_window = orch_settings.in_active_hours(cfg)
    respect_hours = bool(cfg.get("respect_active_hours_for_coverage", True))
    applied = None
    if auto and plan["actions"] and (in_window or not respect_hours):
        applied = await apply_plan(plan, mode="paced")
    elif auto and plan["actions"] and respect_hours and not in_window:
        applied = {"skipped": "outside_active_hours", "actions_pending": len(plan["actions"])}
    # тревога если есть группы под min_redundancy
    if plan["totals"]["under_min_redundancy"] > 0:
        await emit("coverage_alert", {
            "under_min_redundancy": plan["totals"]["under_min_redundancy"],
            "uncovered": plan["totals"]["uncovered"],
            "bottleneck": plan["bottleneck"],
        })
    await emit("orchestrator_status", {
        "fleet_utilization_pct": plan["fleet_utilization_pct"],
        "totals": plan["totals"],
        "bottleneck": plan["bottleneck"],
        "in_active_hours": in_window,
    })
    return {"plan_summary": plan["totals"], "auto_join": auto, "applied": applied,
            "in_active_hours": in_window,
            "fleet_utilization_pct": plan["fleet_utilization_pct"]}
