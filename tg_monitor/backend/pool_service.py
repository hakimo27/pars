"""Пулы идентичности (имена/фамилии/юзернеймы/фото) с атомарным pop_free."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from database import AsyncSessionLocal
from models import Pool, PoolEntry

logger = logging.getLogger(__name__)

POOL_KINDS = ("first_name", "last_name", "username", "photo")
PHOTO_DIR = Path(__file__).parent / "data" / "pool_photos"
PHOTO_DIR.mkdir(parents=True, exist_ok=True)

_locks: dict[int, asyncio.Lock] = {}


def _lock_for(pool_id: int) -> asyncio.Lock:
    lock = _locks.get(pool_id)
    if not lock:
        lock = asyncio.Lock()
        _locks[pool_id] = lock
    return lock


async def pop_free(pool_id: int, account_id: int | None) -> PoolEntry | None:
    """Атомарно забрать одну свободную запись и пометить used_by_account_id."""
    async with _lock_for(pool_id):
        async with AsyncSessionLocal() as s:
            row = (await s.execute(
                select(PoolEntry)
                .where(PoolEntry.pool_id == pool_id, PoolEntry.used_by_account_id.is_(None))
                .order_by(PoolEntry.id.asc())
                .limit(1)
                .with_for_update(skip_locked=True) if hasattr(PoolEntry, "__table__") else
                select(PoolEntry).where(PoolEntry.pool_id == pool_id, PoolEntry.used_by_account_id.is_(None))
                .order_by(PoolEntry.id.asc()).limit(1)
            )).scalar_one_or_none()
            if not row:
                return None
            row.used_by_account_id = account_id
            row.used_at = datetime.utcnow()
            await s.commit()
            await s.refresh(row)
            return row


async def apply_to_account(
    account_id: int,
    first_name_pool_id: int | None,
    last_name_pool_id: int | None,
    username_pool_id: int | None,
    photo_pool_id: int | None,
    hide_phone: bool = True,
) -> dict:
    """Берёт по одной записи из каждого указанного пула и применяет через TelegramService."""
    from account_manager import manager as acc_manager
    svc = acc_manager.get(account_id)
    if not svc:
        return {"ok": False, "error": "account_not_running"}

    notes: list[str] = []
    warnings: list[str] = []

    first_name = last_name = about = None
    if first_name_pool_id:
        e = await pop_free(first_name_pool_id, account_id)
        if e:
            first_name = e.value
            notes.append(f"first_name={first_name}")
        else:
            warnings.append("first_name pool empty")
    if last_name_pool_id:
        e = await pop_free(last_name_pool_id, account_id)
        if e:
            last_name = e.value
            notes.append(f"last_name={last_name}")
        else:
            warnings.append("last_name pool empty")

    if first_name is not None or last_name is not None:
        try:
            await svc.update_profile(first_name, last_name, about)
        except Exception as e:
            warnings.append(f"update_profile_failed:{e}")

    # username: до 3 попыток на коллизию
    if username_pool_id:
        set_ok = False
        for _attempt in range(3):
            e = await pop_free(username_pool_id, account_id)
            if not e:
                warnings.append("username pool empty")
                break
            try:
                await svc.update_username(e.value)
                notes.append(f"username={e.value}")
                set_ok = True
                break
            except Exception as ex:
                warnings.append(f"username {e.value!r} failed: {type(ex).__name__}")
                continue
        if not set_ok and not any("username=" in n for n in notes):
            warnings.append("username set failed after 3 attempts")

    if photo_pool_id:
        e = await pop_free(photo_pool_id, account_id)
        if e:
            try:
                await svc.update_photo(e.value)
                notes.append(f"photo={Path(e.value).name}")
            except Exception as ex:
                warnings.append(f"update_photo_failed:{type(ex).__name__}")
        else:
            warnings.append("photo pool empty")

    if hide_phone:
        try:
            res = await svc.set_phone_privacy(hide_all=True)
            notes.append(f"phone_privacy={res.get('results')}")
        except Exception as ex:
            warnings.append(f"phone_privacy_failed:{type(ex).__name__}")

    return {"ok": True, "notes": notes, "warnings": warnings}


async def pool_stats(s: AsyncSession, pool_id: int) -> dict:
    from sqlalchemy import func
    total = (await s.execute(
        select(func.count(PoolEntry.id)).where(PoolEntry.pool_id == pool_id)
    )).scalar_one()
    used = (await s.execute(
        select(func.count(PoolEntry.id)).where(
            PoolEntry.pool_id == pool_id,
            PoolEntry.used_by_account_id.is_not(None),
        )
    )).scalar_one()
    return {"total": total, "used": used, "free": total - used}
