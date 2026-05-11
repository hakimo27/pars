"""CRUD для пулов идентичности + bulk-apply к уже существующим аккаунтам."""
import os
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from auth import current_user
from database import get_session
from models import Account, Pool, PoolEntry
from pool_service import PHOTO_DIR, POOL_KINDS, apply_to_account, pool_stats

router = APIRouter(prefix="/pools", dependencies=[Depends(current_user)])


class PoolIn(BaseModel):
    kind: str
    name: str | None = None
    note: str | None = None


class TextEntriesIn(BaseModel):
    values: list[str]


class ApplyToAccountIn(BaseModel):
    first_name_pool_id: int | None = None
    last_name_pool_id: int | None = None
    username_pool_id: int | None = None
    photo_pool_id: int | None = None
    hide_phone: bool = True


@router.get("")
async def list_pools(s: Annotated[AsyncSession, Depends(get_session)]):
    pools = (await s.execute(select(Pool).order_by(Pool.kind, Pool.id))).scalars().all()
    out = []
    for p in pools:
        st = await pool_stats(s, p.id)
        out.append({
            "id": p.id, "kind": p.kind, "name": p.name, "note": p.note,
            "hide_phone": p.hide_phone, **st,
            "created_at": p.created_at.isoformat() if p.created_at else None,
        })
    return out


@router.post("")
async def create_pool(body: PoolIn, s: Annotated[AsyncSession, Depends(get_session)]):
    if body.kind not in POOL_KINDS:
        raise HTTPException(400, f"kind must be one of {POOL_KINDS}")
    p = Pool(kind=body.kind, name=body.name or body.kind, note=body.note)
    s.add(p)
    await s.commit()
    return {"id": p.id, "kind": p.kind, "name": p.name}


@router.delete("/{pool_id}")
async def delete_pool(pool_id: int, s: Annotated[AsyncSession, Depends(get_session)]):
    p = await s.get(Pool, pool_id)
    if not p:
        raise HTTPException(404, "pool not found")
    # удалить фото-файлы
    if p.kind == "photo":
        rows = (await s.execute(select(PoolEntry).where(PoolEntry.pool_id == pool_id))).scalars().all()
        for r in rows:
            try: os.unlink(r.value)
            except Exception: pass
    await s.execute(delete(PoolEntry).where(PoolEntry.pool_id == pool_id))
    await s.execute(delete(Pool).where(Pool.id == pool_id))
    await s.commit()
    return {"ok": True}


@router.post("/{pool_id}/reset")
async def reset_pool(pool_id: int, s: Annotated[AsyncSession, Depends(get_session)]):
    await s.execute(
        update(PoolEntry)
        .where(PoolEntry.pool_id == pool_id)
        .values(used_by_account_id=None, used_at=None)
    )
    await s.commit()
    return {"ok": True}


@router.post("/{pool_id}/entries")
async def add_text_entries(pool_id: int, body: TextEntriesIn, s: Annotated[AsyncSession, Depends(get_session)]):
    p = await s.get(Pool, pool_id)
    if not p:
        raise HTTPException(404, "pool not found")
    if p.kind == "photo":
        raise HTTPException(400, "photo pool accepts files via /entries/files, not text")

    existing = set((await s.execute(
        select(PoolEntry.value).where(PoolEntry.pool_id == pool_id)
    )).scalars().all())

    added = 0
    for raw in body.values:
        v = (raw or "").strip().lstrip("@")
        if not v or v in existing:
            continue
        s.add(PoolEntry(pool_id=pool_id, value=v))
        existing.add(v)
        added += 1
    await s.commit()
    return {"added": added}


@router.post("/{pool_id}/entries/files")
async def add_photo_entries(
    pool_id: int,
    files: list[UploadFile] = File(...),
    s: AsyncSession = Depends(get_session),
):
    p = await s.get(Pool, pool_id)
    if not p:
        raise HTTPException(404, "pool not found")
    if p.kind != "photo":
        raise HTTPException(400, "this endpoint is for photo pools only")

    pool_dir = PHOTO_DIR / str(pool_id)
    pool_dir.mkdir(parents=True, exist_ok=True)
    added = 0
    for f in files:
        ext = (f.filename or "").rsplit(".", 1)[-1].lower()
        if ext not in ("jpg", "jpeg", "png", "webp"):
            continue
        dest = pool_dir / f"{uuid.uuid4().hex}.{ext}"
        with open(dest, "wb") as out:
            shutil.copyfileobj(f.file, out)
        s.add(PoolEntry(pool_id=pool_id, value=str(dest)))
        added += 1
    await s.commit()
    return {"added": added}


@router.delete("/{pool_id}/entries")
async def clear_entries(pool_id: int, s: Annotated[AsyncSession, Depends(get_session)]):
    p = await s.get(Pool, pool_id)
    if not p:
        raise HTTPException(404, "pool not found")
    if p.kind == "photo":
        rows = (await s.execute(select(PoolEntry).where(PoolEntry.pool_id == pool_id))).scalars().all()
        for r in rows:
            try: os.unlink(r.value)
            except Exception: pass
    await s.execute(delete(PoolEntry).where(PoolEntry.pool_id == pool_id))
    await s.commit()
    return {"ok": True}


@router.post("/apply/{account_id}")
async def apply_to_one(account_id: int, body: ApplyToAccountIn):
    return await apply_to_account(
        account_id=account_id,
        first_name_pool_id=body.first_name_pool_id,
        last_name_pool_id=body.last_name_pool_id,
        username_pool_id=body.username_pool_id,
        photo_pool_id=body.photo_pool_id,
        hide_phone=body.hide_phone,
    )
