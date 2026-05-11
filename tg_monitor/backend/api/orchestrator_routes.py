"""Orchestrator API: настройки, текущая сводка, план покрытия, журнал."""
from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import current_user
from database import get_session
from models import Account, DiscoverySessionPlan, WarmupSession

from orchestrator import settings as orch_settings
from orchestrator import coverage as orch_coverage
from orchestrator import failover as orch_failover
from orchestrator import fleet as orch_fleet
from orchestrator import scheduler as orch_scheduler

router = APIRouter(prefix="/orchestrator", tags=["orchestrator"], dependencies=[Depends(current_user)])


@router.get("/settings")
async def get_settings(s: Annotated[AsyncSession, Depends(get_session)]):
    return await orch_settings.get_settings(s)


@router.put("/settings")
async def put_settings(payload: dict[str, Any], s: Annotated[AsyncSession, Depends(get_session)]):
    try:
        cfg = await orch_settings.save_settings(s, payload)
    except ValueError as e:
        raise HTTPException(400, str(e))
    from events import emit
    await emit("orchestrator_settings_changed", {})
    return cfg


@router.get("/status")
async def status(s: Annotated[AsyncSession, Depends(get_session)]):
    fleet = await orch_fleet.fleet_snapshot(s)
    plan = await orch_coverage.compute_plan(s=s)
    return {
        "fleet": fleet,
        "coverage": {
            "fleet_utilization_pct": plan["fleet_utilization_pct"],
            "totals": plan["totals"],
            "bottleneck": plan["bottleneck"],
        },
    }


@router.post("/coverage/preview")
async def coverage_preview(s: Annotated[AsyncSession, Depends(get_session)]):
    return await orch_coverage.compute_plan(s=s)


class ApplyIn(BaseModel):
    mode: str = "paced"   # paced | burst


@router.post("/coverage/apply")
async def coverage_apply(body: ApplyIn, s: Annotated[AsyncSession, Depends(get_session)]):
    if body.mode not in ("paced", "burst"):
        raise HTTPException(400, "mode must be paced|burst")
    plan = await orch_coverage.compute_plan(s=s)
    res = await orch_coverage.apply_plan(plan, mode=body.mode)
    return {"plan_summary": plan["totals"], "apply": res}


@router.post("/coverage/_tick")
async def coverage_tick_now():
    return await orch_coverage.coverage_tick()


@router.post("/scheduler/_join_session")
async def join_session_now():
    return await orch_scheduler.join_session_worker()


@router.post("/scheduler/_discovery_session")
async def discovery_session_now():
    return await orch_scheduler.discovery_session_scheduler()


@router.post("/failover/_scan")
async def failover_scan_now():
    return await orch_failover.failover_scan()


class ReassignIn(BaseModel):
    account_id: int


@router.post("/failover/reassign")
async def failover_reassign(body: ReassignIn):
    return await orch_failover.reassign_account(body.account_id)


@router.get("/journal")
async def journal(
    s: Annotated[AsyncSession, Depends(get_session)],
    limit: int = Query(100, ge=1, le=500),
    kind: str | None = None,
    account_id: int | None = None,
):
    return await orch_failover.list_events(s, limit=limit, kind=kind, account_id=account_id)


@router.post("/audit/_reserves")
async def audit_reserves_now():
    return await orch_fleet.audit_reserves()


@router.get("/autopilot/timeline")
async def autopilot_timeline(s: Annotated[AsyncSession, Depends(get_session)]):
    """Единая сводка «что оркестратор делает прямо сейчас и что сделает дальше».

    Возвращает: сегодняшний план discovery-сессий, next-due, размер join-очереди,
    статус активного окна, недавние завершённые сессии, активные warmup-сессии.
    UI использует это чтобы нарисовать таймлайн автопилота без кнопок.
    """
    cfg = await orch_settings.get_settings(s)
    now = datetime.utcnow()
    today = now.strftime("%Y-%m-%d")
    yesterday = (now - timedelta(days=1)).strftime("%Y-%m-%d")

    # Сегодняшний план — все сессии (pending/running/done/failed/skipped)
    today_rows = (await s.execute(
        select(DiscoverySessionPlan)
        .where(DiscoverySessionPlan.day == today)
        .order_by(DiscoverySessionPlan.fires_at.asc())
    )).scalars().all()
    # Если сегодняшнего плана нет — показываем вчерашний (для истории после полуночи)
    shown_day = today
    rows = today_rows
    if not rows:
        rows = (await s.execute(
            select(DiscoverySessionPlan)
            .where(DiscoverySessionPlan.day == yesterday)
            .order_by(DiscoverySessionPlan.fires_at.asc())
        )).scalars().all()
        if rows:
            shown_day = yesterday

    # Ids аккаунтов, использованных в сессиях — подтянем phone для UI
    aids = [r.account_id for r in rows if r.account_id]
    acc_map: dict[int, str] = {}
    if aids:
        accs = (await s.execute(
            select(Account.id, Account.phone).where(Account.id.in_(aids))
        )).all()
        acc_map = {int(aid): (phone or f"#{aid}") for aid, phone in accs}

    sessions = []
    for r in rows:
        sessions.append({
            "id": r.id,
            "session_idx": r.session_idx,
            "fires_at": r.fires_at.isoformat() if r.fires_at else None,
            "status": r.status,
            "account_id": r.account_id,
            "account_phone": acc_map.get(r.account_id) if r.account_id else None,
            "queries_count": r.queries_count,
            "scanned": r.scanned or 0,
            "found": r.found or 0,
            "error": (r.error or "")[:200] if r.error else None,
        })

    # Следующая due-сессия (первый pending с fires_at <= now) и ближайшая будущая
    next_due = next((x for x in sessions if x["status"] == "pending" and x["fires_at"] and x["fires_at"] <= now.isoformat()), None)
    next_future = next((x for x in sessions if x["status"] == "pending" and x["fires_at"] and x["fires_at"] > now.isoformat()), None)

    # Активные warmup-сессии (чтобы показать: «двое в прогреве, никто не в бою»)
    active_warmups = (await s.execute(
        select(func.count(WarmupSession.id)).where(WarmupSession.status == "running")
    )).scalar_one() or 0

    q_size = await orch_scheduler.queue_size()
    in_window = orch_settings.in_active_hours(cfg)

    totals = {
        "planned": len(sessions),
        "pending": sum(1 for x in sessions if x["status"] == "pending"),
        "running": sum(1 for x in sessions if x["status"] == "running"),
        "done": sum(1 for x in sessions if x["status"] == "done"),
        "failed": sum(1 for x in sessions if x["status"] in ("failed", "skipped")),
        "scanned": sum(x["scanned"] for x in sessions),
        "found": sum(x["found"] for x in sessions),
    }

    return {
        "now_utc": now.isoformat(),
        "day": shown_day,
        "in_active_hours": in_window,
        "active_hour_from": int(cfg.get("discovery_active_hour_from", 9)),
        "active_hour_to": int(cfg.get("discovery_active_hour_to", 22)),
        "autopilot_enabled": bool(cfg.get("discovery_autopilot_enabled", True)),
        "auto_join_enabled": bool(cfg.get("auto_join_enabled", True)),
        "sessions_per_day": int(cfg.get("discovery_sessions_per_day", 6)),
        "queries_per_session": int(cfg.get("discovery_queries_per_session", 4)),
        "join_queue_size": q_size,
        "active_warmup_sessions": int(active_warmups),
        "totals": totals,
        "next_due": next_due,
        "next_future": next_future,
        "sessions": sessions,
    }
