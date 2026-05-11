"""Warmup API: сессии, запуск/пауза/отмена, массовое включение, статистика."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import warmup_engine as we
from auth import current_user
from database import get_session
from models import Account, WarmupAction, WarmupSession

router = APIRouter(prefix="/warmup", tags=["warmup"], dependencies=[Depends(current_user)])


class StartIn(BaseModel):
    account_id: int
    program: str = "standard_14d"


class BulkStartIn(BaseModel):
    account_ids: list[int]
    program: str = "standard_14d"


class SettingsIn(BaseModel):
    batch_size: int | None = None
    parallel_workers: int | None = None
    active_hours_start: int | None = None
    active_hours_end: int | None = None
    min_action_pause_sec: int | None = None
    max_action_pause_sec: int | None = None
    jitter_factor: float | None = None
    enabled: bool | None = None


@router.get("/summary")
async def summary(s: Annotated[AsyncSession, Depends(get_session)]):
    return await we.summary(s)


@router.get("/programs")
async def programs():
    """Список доступных программ прогрева с превью дневных квот."""
    out = []
    for name, days in we.PROGRAMS.items():
        out.append({
            "name": name,
            "total_days": len(days),
            "phases": {
                "lurk": sum(1 for d in days if d.phase == "lurk"),
                "engage": sum(1 for d in days if d.phase == "engage"),
                "active": sum(1 for d in days if d.phase == "active"),
            },
            "total_actions": sum(d.joins + d.reads + d.reacts + d.views + d.dms + d.posts + d.profile_updates for d in days),
        })
    return {"programs": out}


@router.get("/sessions")
async def list_sessions(
    s: Annotated[AsyncSession, Depends(get_session)],
    status: str | None = None,
    limit: int = Query(200, le=1000),
    offset: int = 0,
):
    stmt = select(WarmupSession).order_by(WarmupSession.updated_at.desc())
    if status:
        stmt = stmt.where(WarmupSession.status == status)
    rows = (await s.execute(stmt.limit(limit).offset(offset))).scalars().all()

    acc_ids = [r.account_id for r in rows]
    acc_map: dict[int, Account] = {}
    if acc_ids:
        accs = (await s.execute(select(Account).where(Account.id.in_(acc_ids)))).scalars().all()
        acc_map = {a.id: a for a in accs}

    out = []
    for r in rows:
        a = acc_map.get(r.account_id)
        out.append({
            "id": r.id,
            "account_id": r.account_id,
            "phone": a.phone if a else None,
            "username": a.username if a else None,
            "role": a.role if a else None,
            "acc_status": a.status if a else None,
            "program": r.program,
            "status": r.status,
            "current_day": r.current_day,
            "total_days": r.total_days,
            "current_phase": r.current_phase,
            "progress_pct": we.compute_progress_pct(r),
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "last_action_at": r.last_action_at.isoformat() if r.last_action_at else None,
            "next_action_at": r.next_action_at.isoformat() if r.next_action_at else None,
            "last_error": r.last_error,
        })
    return out


@router.get("/sessions/{session_id}")
async def session_detail(session_id: int, s: Annotated[AsyncSession, Depends(get_session)]):
    r = await we.session_detail(s, session_id)
    if not r:
        raise HTTPException(404, "session not found")
    return r


@router.post("/sessions/_start")
async def start(body: StartIn, s: Annotated[AsyncSession, Depends(get_session)]):
    r = await we.start_session(s, body.account_id, body.program)
    if not r.get("ok"):
        raise HTTPException(400, r.get("error", "failed"))
    return r


@router.post("/sessions/_bulk_start")
async def bulk_start(body: BulkStartIn, s: Annotated[AsyncSession, Depends(get_session)]):
    return await we.bulk_start(s, body.account_ids, body.program)


@router.post("/sessions/{session_id}/pause")
async def pause(session_id: int, s: Annotated[AsyncSession, Depends(get_session)]):
    r = await we.pause_session(s, session_id)
    if not r.get("ok"):
        raise HTTPException(400, r.get("error", "failed"))
    return r


@router.post("/sessions/{session_id}/resume")
async def resume(session_id: int, s: Annotated[AsyncSession, Depends(get_session)]):
    sess = await s.get(WarmupSession, session_id)
    if not sess:
        raise HTTPException(404, "not found")
    if sess.status not in ("paused", "failed"):
        raise HTTPException(400, f"cannot resume from status={sess.status}")
    return await we.start_session(s, sess.account_id, sess.program)


@router.post("/sessions/{session_id}/cancel")
async def cancel(session_id: int, s: Annotated[AsyncSession, Depends(get_session)]):
    r = await we.cancel_session(s, session_id)
    if not r.get("ok"):
        raise HTTPException(400, r.get("error", "failed"))
    return r


@router.post("/_tick")
async def manual_tick(limit: int = Query(20, le=200)):
    """Ручной прогон тика — для теста из UI.
    В проде тик запускается кроном worker.py каждые 5 минут."""
    return await we.warmup_tick(limit=limit)


@router.get("/settings")
async def get_settings_(s: Annotated[AsyncSession, Depends(get_session)]):
    return await we.get_settings(s)


@router.put("/settings")
async def put_settings(body: SettingsIn, s: Annotated[AsyncSession, Depends(get_session)]):
    # нормализация
    payload = {k: v for k, v in body.model_dump().items() if v is not None}
    if "active_hours_start" in payload and not (0 <= payload["active_hours_start"] <= 23):
        raise HTTPException(400, "active_hours_start must be 0..23")
    if "active_hours_end" in payload and not (0 <= payload["active_hours_end"] <= 24):
        raise HTTPException(400, "active_hours_end must be 0..24")
    if "jitter_factor" in payload and not (0 <= payload["jitter_factor"] <= 1):
        raise HTTPException(400, "jitter_factor must be 0..1")
    return await we.save_settings(s, payload)
