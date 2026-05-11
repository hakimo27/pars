"""Lead-роуты: список, claim, статус, заметки, бэкфилл из Message."""
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import current_user
from database import get_session
from events import emit
from models import Lead, Message, User as UserModel

router = APIRouter(prefix="/leads", tags=["leads"], dependencies=[Depends(current_user)])


VALID_STATUSES = ("new", "claimed", "done", "rejected")
VALID_BULK_ACTIONS = ("claim", "release", "done", "reject", "new", "delete", "note")


class LeadPatch(BaseModel):
    status: str | None = None
    note: str | None = None


class LeadBulk(BaseModel):
    ids: list[int]
    action: str                # claim|release|done|reject|new|delete|note
    note: str | None = None    # для action=note


def _lead_dict(l: Lead, claimed_by_username: str | None = None) -> dict:
    return {
        "id": l.id,
        "message_id": l.message_id,
        "account_id": l.account_id,
        "chat_id": l.chat_id,
        "chat_title": l.chat_title,
        "chat_username": l.chat_username,
        "sender_id": l.sender_id,
        "sender_name": l.sender_name,
        "text": l.text,
        "keyword": l.keyword,
        "link": l.link,
        "score": l.score,
        "status": l.status,
        "claimed_by_user_id": l.claimed_by_user_id,
        "claimed_by_username": claimed_by_username,
        "claimed_at": l.claimed_at.isoformat() if l.claimed_at else None,
        "note": l.note,
        "created_at": l.created_at.isoformat() if l.created_at else None,
        "updated_at": l.updated_at.isoformat() if l.updated_at else None,
    }


@router.get("")
async def list_leads(
    s: Annotated[AsyncSession, Depends(get_session)],
    status: str | None = Query(None, description="new|claimed|done|rejected; null = все"),
    keyword: str | None = None,
    chat_id: int | None = None,
    q: str | None = Query(None, description="поиск по тексту"),
    min_score: int | None = Query(None, ge=0, le=100),
    hours: int | None = Query(None, description="за последние N часов"),
    mine: bool = Query(False, description="только мои claimed"),
    me: UserModel = Depends(current_user),
    sort_by: str = Query("created_at", pattern="^(created_at|score|status|keyword|chat_title)$"),
    sort_dir: str = Query("desc", pattern="^(asc|desc)$"),
    with_total: bool = Query(False, description="вернуть {items,total} вместо []"),
    limit: int = Query(100, le=500),
    offset: int = 0,
):
    base = select(Lead)
    if status:
        if status not in VALID_STATUSES:
            raise HTTPException(400, f"status must be one of {VALID_STATUSES}")
        base = base.where(Lead.status == status)
    if keyword:
        base = base.where(Lead.keyword == keyword)
    if chat_id:
        base = base.where(Lead.chat_id == chat_id)
    if q:
        base = base.where(Lead.text.ilike(f"%{q}%"))
    if min_score is not None:
        base = base.where(Lead.score >= min_score)
    if hours:
        base = base.where(Lead.created_at >= datetime.utcnow() - timedelta(hours=hours))
    if mine:
        base = base.where(Lead.claimed_by_user_id == me.id)

    sort_col = {
        "created_at": Lead.created_at,
        "score": Lead.score,
        "status": Lead.status,
        "keyword": Lead.keyword,
        "chat_title": Lead.chat_title,
    }[sort_by]
    sort_col = sort_col.desc() if sort_dir == "desc" else sort_col.asc()
    stmt = base.order_by(sort_col).limit(limit).offset(offset)
    rows = (await s.execute(stmt)).scalars().all()

    user_ids = {l.claimed_by_user_id for l in rows if l.claimed_by_user_id}
    user_names: dict[int, str] = {}
    if user_ids:
        urows = (await s.execute(select(UserModel.id, UserModel.username).where(UserModel.id.in_(user_ids)))).all()
        user_names = {uid: uname for uid, uname in urows}
    items = [_lead_dict(l, user_names.get(l.claimed_by_user_id)) for l in rows]
    if with_total:
        total = (await s.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
        return {"items": items, "total": int(total)}
    return items


@router.get("/stats")
async def lead_stats(
    s: Annotated[AsyncSession, Depends(get_session)],
    hours: int | None = Query(24, description="окно в часах для today/recent"),
):
    """Сводка по статусам + топ-keyword + динамика по часам."""
    cutoff = datetime.utcnow() - timedelta(hours=hours or 24)

    by_status_rows = (await s.execute(
        select(Lead.status, func.count(Lead.id)).group_by(Lead.status)
    )).all()
    by_status = {st: c for st, c in by_status_rows}

    recent_total = (await s.execute(
        select(func.count(Lead.id)).where(Lead.created_at >= cutoff)
    )).scalar_one()

    top_kw = (await s.execute(
        select(Lead.keyword, func.count(Lead.id))
        .where(Lead.created_at >= cutoff)
        .group_by(Lead.keyword)
        .order_by(func.count(Lead.id).desc())
        .limit(10)
    )).all()

    return {
        "by_status": {st: by_status.get(st, 0) for st in VALID_STATUSES},
        "total": sum(by_status.values()),
        "recent_total": recent_total,
        "window_hours": hours,
        "top_keywords": [{"keyword": k, "count": c} for k, c in top_kw],
    }


@router.get("/{lead_id}")
async def get_lead(lead_id: int, s: Annotated[AsyncSession, Depends(get_session)]):
    l = await s.get(Lead, lead_id)
    if not l:
        raise HTTPException(404, "lead not found")
    user_name = None
    if l.claimed_by_user_id:
        u = await s.get(UserModel, l.claimed_by_user_id)
        user_name = u.username if u else None
    return _lead_dict(l, user_name)


@router.post("/{lead_id}/claim")
async def claim_lead(
    lead_id: int,
    s: Annotated[AsyncSession, Depends(get_session)],
    me: UserModel = Depends(current_user),
):
    l = await s.get(Lead, lead_id)
    if not l:
        raise HTTPException(404, "lead not found")
    if l.claimed_by_user_id and l.claimed_by_user_id != me.id:
        raise HTTPException(409, f"already claimed by user {l.claimed_by_user_id}")
    l.claimed_by_user_id = me.id
    l.claimed_at = datetime.utcnow()
    if l.status == "new":
        l.status = "claimed"
    await s.commit()
    await emit("lead_changed", {"ids": [l.id], "action": "claim", "by_user": me.id})
    return _lead_dict(l, me.username)


@router.post("/{lead_id}/release")
async def release_lead(
    lead_id: int,
    s: Annotated[AsyncSession, Depends(get_session)],
    me: UserModel = Depends(current_user),
):
    l = await s.get(Lead, lead_id)
    if not l:
        raise HTTPException(404, "lead not found")
    if l.claimed_by_user_id and l.claimed_by_user_id != me.id and (me.role or "") != "admin":
        raise HTTPException(403, "not your lead")
    l.claimed_by_user_id = None
    l.claimed_at = None
    if l.status == "claimed":
        l.status = "new"
    await s.commit()
    await emit("lead_changed", {"ids": [l.id], "action": "release", "by_user": me.id})
    return _lead_dict(l)


@router.patch("/{lead_id}")
async def patch_lead(
    lead_id: int,
    payload: LeadPatch,
    s: Annotated[AsyncSession, Depends(get_session)],
    me: UserModel = Depends(current_user),
):
    l = await s.get(Lead, lead_id)
    if not l:
        raise HTTPException(404, "lead not found")
    if payload.status is not None:
        if payload.status not in VALID_STATUSES:
            raise HTTPException(400, f"status must be one of {VALID_STATUSES}")
        # авто-claim при смене на done/claimed если ещё не claimed
        if payload.status in ("claimed", "done") and not l.claimed_by_user_id:
            l.claimed_by_user_id = me.id
            l.claimed_at = datetime.utcnow()
        l.status = payload.status
    if payload.note is not None:
        l.note = payload.note or None
    await s.commit()
    await emit("lead_changed", {"ids": [l.id], "action": "patch", "by_user": me.id})
    user_name = None
    if l.claimed_by_user_id:
        u = await s.get(UserModel, l.claimed_by_user_id)
        user_name = u.username if u else None
    return _lead_dict(l, user_name)


@router.post("/bulk")
async def bulk_action(
    payload: LeadBulk,
    s: Annotated[AsyncSession, Depends(get_session)],
    me: UserModel = Depends(current_user),
):
    """Массовое действие. action: claim|release|done|reject|new|delete|note."""
    if payload.action not in VALID_BULK_ACTIONS:
        raise HTTPException(400, f"action must be one of {VALID_BULK_ACTIONS}")
    if not payload.ids:
        return {"ok": True, "affected": 0, "skipped": 0}

    rows = (await s.execute(select(Lead).where(Lead.id.in_(payload.ids)))).scalars().all()
    is_admin = (me.role or "") == "admin"
    affected = 0
    skipped = 0
    now = datetime.utcnow()

    for l in rows:
        if payload.action == "claim":
            if l.claimed_by_user_id and l.claimed_by_user_id != me.id:
                skipped += 1; continue
            l.claimed_by_user_id = me.id
            l.claimed_at = now
            if l.status == "new":
                l.status = "claimed"
        elif payload.action == "release":
            if l.claimed_by_user_id and l.claimed_by_user_id != me.id and not is_admin:
                skipped += 1; continue
            l.claimed_by_user_id = None
            l.claimed_at = None
            if l.status == "claimed":
                l.status = "new"
        elif payload.action in ("done", "reject", "new"):
            new_status = {"done": "done", "reject": "rejected", "new": "new"}[payload.action]
            if payload.action == "done" and not l.claimed_by_user_id:
                l.claimed_by_user_id = me.id
                l.claimed_at = now
            l.status = new_status
        elif payload.action == "note":
            l.note = (payload.note or "") or None
        elif payload.action == "delete":
            if l.claimed_by_user_id and l.claimed_by_user_id != me.id and not is_admin:
                skipped += 1; continue
            await s.delete(l)
        affected += 1

    await s.commit()
    if affected:
        await emit("lead_changed", {
            "ids": [l.id for l in rows][:1000],
            "action": payload.action,
            "by_user": me.id,
        })
    return {"ok": True, "affected": affected, "skipped": skipped}


@router.post("/_backfill")
async def backfill_leads(s: Annotated[AsyncSession, Depends(get_session)]):
    """Создать Lead-строки для исторических Message с keyword, у которых ещё нет лида.

    Идемпотентно: пропускает уже существующие message_id.
    Запускается админом разово после деплоя Lead-модели.
    """
    from telegram_service import _score_lead

    existing = set((await s.execute(select(Lead.message_id))).scalars().all())
    msgs = (await s.execute(
        select(Message).where(Message.keyword.is_not(None)).order_by(Message.id.asc())
    )).scalars().all()
    created = 0
    skipped_dup = 0
    for m in msgs:
        if m.id in existing:
            skipped_dup += 1
            continue
        s.add(Lead(
            message_id=m.id,
            account_id=m.account_id,
            chat_id=m.chat_id,
            chat_title=m.chat_title or "",
            chat_username=m.chat_username,
            sender_id=m.sender_id,
            sender_name=m.sender_name,
            text=m.text or "",
            keyword=m.keyword,
            link=m.link,
            score=_score_lead(m.text or "", m.keyword or ""),
            status="new",
            created_at=m.date or datetime.utcnow(),
        ))
        created += 1
    await s.commit()
    if created:
        await emit("lead_changed", {"ids": None, "action": "backfill", "created": created})
    return {"ok": True, "created": created, "skipped_dup": skipped_dup, "total_messages_with_keyword": len(msgs)}
