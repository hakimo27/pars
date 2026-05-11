"""Распределение групп между crawler-аккаунтами.

План — список действий:
  - join: account A должен вступить в group G
  - leave: account A должен выйти из group G (overflow / disabled)

Текущая итерация: только join-предложения (leave из автоплана не делаем — слишком
рискованно без явного подтверждения).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

from datetime import datetime, timedelta

from sqlalchemy import and_, func, select

from account_manager import manager as acc_manager
from database import AsyncSessionLocal
from models import Account, AccountGroup, Group, JoinLog

logger = logging.getLogger(__name__)


@dataclass
class AccountSlot:
    account_id: int
    phone: str | None
    role: str
    status: str
    online: bool
    max_groups: int
    current: int
    capacity: int
    daily_quota: int
    joins_today: int
    quota_left: int
    active_from: int
    active_to: int
    active_now: bool
    warmup: bool

    def to_dict(self) -> dict:
        return {
            "account_id": self.account_id,
            "phone": self.phone,
            "role": self.role,
            "status": self.status,
            "online": self.online,
            "max_groups": self.max_groups,
            "current": self.current,
            "capacity": self.capacity,
            "daily_quota": self.daily_quota,
            "joins_today": self.joins_today,
            "quota_left": self.quota_left,
            "active_from": self.active_from,
            "active_to": self.active_to,
            "active_now": self.active_now,
            "warmup": self.warmup,
        }


@dataclass
class JoinAction:
    account_id: int
    chat_id: int
    title: str
    username: str | None

    def to_dict(self) -> dict:
        return {
            "action": "join",
            "account_id": self.account_id,
            "chat_id": self.chat_id,
            "title": self.title,
            "username": self.username,
        }


async def _load_account_slots(roles: tuple[str, ...] = ("crawler",)) -> list[AccountSlot]:
    online_ids = {svc.account_id for svc in acc_manager.all()}
    now_utc = datetime.utcnow()
    today_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
    async with AsyncSessionLocal() as s:
        accs = (await s.execute(
            select(Account).where(Account.enabled == True, Account.role.in_(roles))  # noqa: E712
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
    slots: list[AccountSlot] = []
    for a in accs:
        cur = int(counts.get(a.id, 0) or 0)
        cap = max(0, (a.max_groups or 0) - cur)
        warmup = bool(a.warmup_until and a.warmup_until > now_utc)
        quota = int(a.daily_quota or 0)
        if warmup:
            quota = max(1, quota // 2)
        joined_today = int(joins_today.get(a.id, 0) or 0)
        quota_left = max(0, quota - joined_today)
        af = int(a.active_from or 0)
        at = int(a.active_to or 23)
        h = now_utc.hour
        active_now = (af <= h <= at) if af <= at else (h >= af or h <= at)
        slots.append(AccountSlot(
            account_id=a.id, phone=a.phone, role=a.role or "crawler",
            status=a.status or "offline", online=a.id in online_ids,
            max_groups=a.max_groups or 0, current=cur, capacity=cap,
            daily_quota=quota, joins_today=joined_today, quota_left=quota_left,
            active_from=af, active_to=at, active_now=active_now, warmup=warmup,
        ))
    return slots


async def _load_unassigned_groups() -> list[Group]:
    """Группы (real chat_id < -10000), enabled=True, с username, в которые
    ни один crawler-аккаунт ещё не вступил."""
    async with AsyncSessionLocal() as s:
        crawler_ids = (await s.execute(
            select(Account.id).where(Account.enabled == True, Account.role == "crawler")  # noqa: E712
        )).scalars().all()
        if not crawler_ids:
            return []
        joined_chat_ids = set((await s.execute(
            select(AccountGroup.chat_id).where(AccountGroup.account_id.in_(crawler_ids))
        )).scalars().all())
        all_groups = (await s.execute(
            select(Group).where(
                Group.enabled == True,  # noqa: E712
                Group.username.is_not(None),
                Group.chat_type != "user",
            )
        )).scalars().all()
        # уже-присоединённые юзернеймы тоже скипаем (для stub-вариантов после join)
        joined_unames = set((await s.execute(
            select(Group.username).where(
                Group.chat_id.in_(joined_chat_ids), Group.username.is_not(None),
            )
        )).scalars().all()) if joined_chat_ids else set()
    return [g for g in all_groups
            if g.chat_id not in joined_chat_ids
            and g.username not in joined_unames]


async def compute_plan(
    only_online: bool = True,
    max_actions: int = 200,
    mode: str = "burst",  # burst | human | daily_spread
    use_reserves: bool = True,
) -> dict:
    crawlers = await _load_account_slots(("crawler",))
    reserves = await _load_account_slots(("reserve",)) if use_reserves else []

    def _eligible(s):
        if only_online and not s.online:
            return False
        if s.capacity <= 0:
            return False
        if mode in ("human", "daily_spread"):
            if not s.active_now or s.quota_left <= 0:
                return False
            if s.status not in ("online", "connecting"):
                return False
        return True

    primary = [s for s in crawlers if _eligible(s)]
    fallback = [s for s in reserves if _eligible(s)] if use_reserves else []
    used_reserves: set[int] = set()
    crawler_alive_count = sum(1 for s in crawlers if s.status not in ("banned",) and s.online)
    reserves_kick_in = (crawler_alive_count == 0) or (len(primary) == 0 and len(crawlers) > 0)

    pool = primary + (fallback if reserves_kick_in else [])
    pool.sort(key=lambda x: (x.current, x.account_id))

    groups = await _load_unassigned_groups()
    actions: list[JoinAction] = []

    if pool and groups:
        idx = 0
        local_cap = {s.account_id: s.capacity for s in pool}
        local_quota = {s.account_id: (s.quota_left if mode in ("human", "daily_spread") else 10**6) for s in pool}
        for g in groups:
            if len(actions) >= max_actions:
                break
            placed = False
            for _ in range(len(pool)):
                slot = pool[idx % len(pool)]
                idx += 1
                if local_cap[slot.account_id] > 0 and local_quota[slot.account_id] > 0:
                    actions.append(JoinAction(
                        account_id=slot.account_id,
                        chat_id=g.chat_id,
                        title=g.title or "",
                        username=g.username,
                    ))
                    local_cap[slot.account_id] -= 1
                    local_quota[slot.account_id] -= 1
                    slot.current += 1
                    if slot.role == "reserve":
                        used_reserves.add(slot.account_id)
                    placed = True
                    break
            if not placed:
                break

    all_slots = await _load_account_slots(("crawler", "reserve"))
    return {
        "generated_at": datetime.utcnow().isoformat(),
        "mode": mode,
        "reserves_active": list(used_reserves),
        "slots": [s.to_dict() for s in all_slots],
        "unassigned_groups": len(groups),
        "actions": [a.to_dict() for a in actions],
    }


async def apply_plan(
    min_delay: int = 45,
    max_delay: int = 90,
    max_per_account: int = 30,
    mode: str = "burst",
    use_reserves: bool = True,
) -> dict:
    """Сгенерировать план и запустить join_batch на каждый аккаунт.

    mode='burst'        — как сейчас, лимит = max_per_account
    mode='human'        — режим человечности: лимит = min(quota_left, max_per_account),
                          задержки больше (min*2..max*2), плюс паузы ~1ч каждые 5 join
    mode='daily_spread' — план растягивается на квоту дня (мини-пачки по 5-7 за раз)
    """
    plan = await compute_plan(
        only_online=True,
        max_actions=max_per_account * 50,
        mode=mode,
        use_reserves=use_reserves,
    )
    by_acc: dict[int, list[str]] = {}
    for a in plan["actions"]:
        by_acc.setdefault(a["account_id"], []).append("@" + a["username"] if a["username"] and not a["username"].startswith("+") else a["username"])

    # квоты по аккаунту от _load_account_slots — обрезать список targets под quota_left в human-mode
    quota_by_acc = {s["account_id"]: s["quota_left"] for s in plan["slots"]}
    started = []
    skipped = []
    if mode == "human":
        eff_min = max(60, min_delay * 2)
        eff_max = max(eff_min + 30, max_delay * 2)
    else:
        eff_min = max(20, min_delay)
        eff_max = max(min_delay + 10, max_delay)
    for acc_id, targets in by_acc.items():
        svc = acc_manager.get(acc_id)
        if not svc:
            skipped.append({"account_id": acc_id, "reason": "offline"})
            continue
        if svc.join_is_running():
            skipped.append({"account_id": acc_id, "reason": "already_running"})
            continue
        per_cap = max_per_account
        if mode in ("human", "daily_spread"):
            per_cap = min(per_cap, max(0, quota_by_acc.get(acc_id, max_per_account)))
        if per_cap <= 0:
            skipped.append({"account_id": acc_id, "reason": "quota_exhausted"})
            continue
        cap = max(1, min(per_cap, len(targets)))
        await svc.start_auto_join(
            targets[:cap],
            min_delay=eff_min,
            max_delay=eff_max,
            max_joins=cap,
            human_mode=(mode == "human"),
        )
        started.append({"account_id": acc_id, "queued": cap, "mode": mode})
    logger.info("balancer.apply: mode=%s started=%s skipped=%s", mode, started, skipped)
    return {
        "started": started,
        "skipped": skipped,
        "total_actions": len(plan["actions"]),
        "mode": mode,
        "reserves_active": plan.get("reserves_active", []),
    }
