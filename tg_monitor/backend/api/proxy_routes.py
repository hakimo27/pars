"""CRUD + проверка прокси, привязка к аккаунтам."""
import asyncio
from datetime import datetime
from typing import Annotated
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from account_manager import manager as acc_manager
from auth import current_user
from database import get_session
from events import emit
from models import Account, Proxy, User
from proxy_health import check_proxy
from proxy_util import parse_proxy

router = APIRouter(prefix="/proxies", tags=["proxies"], dependencies=[Depends(current_user)])


# ===== schemas =====
class ProxyIn(BaseModel):
    url: str
    label: str | None = None
    country: str | None = None
    note: str | None = None


class BulkIds(BaseModel):
    ids: list[int]


class ProxyBulkIn(BaseModel):
    urls: list[str]
    country: str | None = None
    label_prefix: str | None = None
    auto_check: bool = True


class AssignIn(BaseModel):
    account_ids: list[int]


class AutoAssignIn(BaseModel):
    max_per_proxy: int = 3
    only_alive: bool = True
    only_unassigned: bool = True


def _detect_type(url: str) -> str:
    s = url.lower()
    if s.startswith("mtproxy://") or s.startswith("mtproto://"): return "mtproxy"
    if s.startswith("tg://proxy") or "t.me/proxy" in s: return "mtproxy"
    if s.startswith("http://") or s.startswith("https://"):
        # t.me/proxy URL уже попал в mtproxy выше, тут именно HTTP-прокси
        return "http"
    return "socks5"


def normalize_proxy_url(raw: str) -> str:
    """Принимает разные форматы прокси и приводит к URL-виду:
       socks5://user:pass@host:port

    Поддерживает:
      - socks5://user:pass@host:port               (как есть)
      - socks5://user:pass@[ipv6]:port             (IPv6)
      - host:port                                  (без auth)
      - host:port@user:pass                        (формат как у мн. провайдеров)
      - user:pass@host:port
      - host:port:user:pass                        (двоеточный)
      - host:port:user:pass:ipv6                   (на всякий)
    """
    s = (raw or "").strip()
    if not s:
        return ""
    if "://" in s:
        return s
    # IPv6 в квадратных скобках — оставим как есть в host-части
    if "@" in s:
        left, right = s.split("@", 1)
        # эвристика: где host:port. Признаки host: точки или [ipv6]:port
        looks_left_host = ("." in left) or (left.startswith("["))
        looks_right_host = ("." in right) or (right.startswith("["))
        if looks_left_host and not looks_right_host:
            host_part, auth = left, right
        elif looks_right_host and not looks_left_host:
            host_part, auth = right, left
        else:
            # неоднозначно — считаем как user:pass@host:port (RFC)
            host_part, auth = right, left
        return f"socks5://{auth}@{host_part}"

    # двоеточный формат
    parts = s.split(":")
    if len(parts) == 2:
        return f"socks5://{s}"
    if len(parts) == 4:
        host, port, user, pwd = parts
        return f"socks5://{user}:{pwd}@{host}:{port}"
    return s  # пусть parse_proxy сам ругнётся


def _validate_url(url: str) -> str:
    u = normalize_proxy_url(url)
    if not u:
        raise HTTPException(400, "empty url")
    try:
        parse_proxy(u)
    except Exception as e:
        raise HTTPException(400, f"invalid proxy: {e}")
    return u


def _proxy_dict(p: Proxy, accounts_count: int = 0) -> dict:
    masked = p.url
    try:
        if "@" in masked:
            scheme_rest = masked.split("://", 1)
            if len(scheme_rest) == 2:
                creds, host = scheme_rest[1].split("@", 1)
                masked = f"{scheme_rest[0]}://***@{host}"
    except Exception:
        pass
    return {
        "id": p.id,
        "url": p.url,
        "url_masked": masked,
        "label": p.label,
        "type": p.type,
        "country": p.country,
        "status": p.status,
        "last_latency_ms": p.last_latency_ms,
        "last_check": p.last_check.isoformat() if p.last_check else None,
        "note": p.note,
        "accounts_count": accounts_count,
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }


# ===== list / get =====
@router.get("")
async def list_proxies(s: Annotated[AsyncSession, Depends(get_session)]):
    rows = (await s.execute(select(Proxy).order_by(Proxy.id.asc()))).scalars().all()
    pairs = (await s.execute(
        select(Account.proxy_id, func.count(Account.id))
        .where(Account.proxy_id.is_not(None))
        .group_by(Account.proxy_id)
    )).all()
    counts = {pid: c for pid, c in pairs}
    return [_proxy_dict(p, counts.get(p.id, 0)) for p in rows]


@router.get("/stats")
async def proxy_stats(s: Annotated[AsyncSession, Depends(get_session)]):
    total = (await s.execute(select(func.count(Proxy.id)))).scalar_one()
    by_status = dict((st, c) for st, c in (await s.execute(
        select(Proxy.status, func.count(Proxy.id)).group_by(Proxy.status)
    )).all())
    return {
        "total": total,
        "alive": by_status.get("alive", 0),
        "dead": by_status.get("dead", 0) + by_status.get("timeout", 0),
        "checking": by_status.get("checking", 0),
        "unknown": by_status.get("unknown", 0),
    }


# ===== create =====
@router.post("")
async def add_proxy(payload: ProxyIn, s: Annotated[AsyncSession, Depends(get_session)]):
    url = _validate_url(payload.url)
    existing = (await s.execute(select(Proxy).where(Proxy.url == url))).scalar_one_or_none()
    if existing:
        raise HTTPException(409, "proxy already exists")
    p = Proxy(
        url=url, label=payload.label, country=(payload.country or None),
        note=payload.note, type=_detect_type(url), status="unknown",
    )
    s.add(p)
    await s.commit()
    await emit("proxy_changed", {"ids": [p.id], "action": "create"})
    return _proxy_dict(p, 0)


@router.post("/bulk")
async def bulk_add(payload: ProxyBulkIn, s: Annotated[AsyncSession, Depends(get_session)]):
    added: list[Proxy] = []
    skipped = 0
    existing_urls = set((await s.execute(select(Proxy.url))).scalars().all())
    for i, raw in enumerate(payload.urls):
        url = normalize_proxy_url(raw or "")
        if not url:
            skipped += 1
            continue
        try:
            parse_proxy(url)
        except Exception:
            skipped += 1
            continue
        if url in existing_urls:
            skipped += 1
            continue
        existing_urls.add(url)
        p = Proxy(
            url=url,
            label=f"{payload.label_prefix}-{i+1}" if payload.label_prefix else None,
            country=payload.country or None,
            type=_detect_type(url),
            status="unknown",
        )
        s.add(p)
        added.append(p)
    await s.commit()
    if added:
        await emit("proxy_changed", {"ids": [p.id for p in added], "action": "bulk_add"})
    if payload.auto_check:
        for p in added:
            asyncio.create_task(_run_check(p.id))
    return {"added": len(added), "skipped": skipped, "ids": [p.id for p in added]}


# ===== check =====
async def _run_check(proxy_id: int) -> None:
    from database import AsyncSessionLocal
    from websocket_service import manager as ws
    async with AsyncSessionLocal() as s:
        p = await s.get(Proxy, proxy_id)
        if not p: return
        url = p.url
        p.status = "checking"
        await s.commit()
    await ws.broadcast("proxy_status", {"id": proxy_id, "status": "checking"})
    status, latency = await check_proxy(url)
    async with AsyncSessionLocal() as s:
        p = await s.get(Proxy, proxy_id)
        if not p: return
        p.status = status
        p.last_latency_ms = latency
        p.last_check = datetime.utcnow()
        await s.commit()
    await ws.broadcast("proxy_status", {"id": proxy_id, "status": status, "latency": latency})


@router.post("/{proxy_id}/check")
async def check_one(proxy_id: int, s: Annotated[AsyncSession, Depends(get_session)]):
    p = await s.get(Proxy, proxy_id)
    if not p: raise HTTPException(404, "not found")
    asyncio.create_task(_run_check(proxy_id))
    return {"started": True}


@router.post("/check_all")
async def check_all(s: Annotated[AsyncSession, Depends(get_session)]):
    ids = (await s.execute(select(Proxy.id))).scalars().all()
    for pid in ids:
        asyncio.create_task(_run_check(pid))
    return {"started": len(ids)}


# ===== delete =====
@router.delete("/{proxy_id}")
async def delete_proxy(proxy_id: int, s: Annotated[AsyncSession, Depends(get_session)]):
    p = await s.get(Proxy, proxy_id)
    if not p: raise HTTPException(404, "not found")
    bound = (await s.execute(select(func.count(Account.id)).where(Account.proxy_id == proxy_id))).scalar_one()
    if bound:
        raise HTTPException(400, f"proxy is bound to {bound} accounts; reassign first")
    await s.execute(delete(Proxy).where(Proxy.id == proxy_id))
    await s.commit()
    await emit("proxy_changed", {"ids": [proxy_id], "action": "delete"})
    return {"ok": True}


class ProxyBulkDelete(BaseModel):
    ids: list[int]
    force: bool = False  # отвязать аккаунты при удалении


@router.delete("/bulk/_delete")
async def proxies_bulk_delete(body: ProxyBulkDelete, s: Annotated[AsyncSession, Depends(get_session)]):
    if not body.ids:
        return {"ok": True, "affected": 0, "skipped": []}
    affected = 0
    skipped: list[dict] = []
    accs_to_restart: list[int] = []
    for pid in body.ids:
        p = await s.get(Proxy, pid)
        if not p: continue
        bound = (await s.execute(select(Account).where(Account.proxy_id == pid))).scalars().all()
        if bound and not body.force:
            skipped.append({"id": pid, "reason": f"bound to {len(bound)} accounts"})
            continue
        for a in bound:
            a.proxy_id = None
            a.proxy = None
            accs_to_restart.append(a.id)
        await s.execute(delete(Proxy).where(Proxy.id == pid))
        affected += 1
    await s.commit()
    for aid in accs_to_restart:
        if acc_manager.get(aid):
            await acc_manager.stop_account(aid)
            await acc_manager.start_account(aid)
    if affected:
        await emit("proxy_changed", {"ids": body.ids, "action": "bulk_delete"})
        if accs_to_restart:
            await emit("account_changed", {"ids": accs_to_restart, "action": "proxy_detach"})
    return {"ok": True, "affected": affected, "skipped": skipped}


@router.post("/bulk/_check")
async def proxies_bulk_check(body: BulkIds, s: Annotated[AsyncSession, Depends(get_session)]):
    """Принудительная проверка списка прокси (фоновая задача в очередь не уходит,
    проверка идёт inline, до 10 параллельно)."""
    import asyncio as _aio
    from proxy_health import check_proxy
    rows = (await s.execute(select(Proxy).where(Proxy.id.in_(body.ids)))).scalars().all()
    sem = _aio.Semaphore(10)
    async def _one(p: Proxy):
        async with sem:
            try:
                status, latency = await check_proxy(p.url, timeout=10)
            except Exception:
                status, latency = "dead", None
            p.status = status
            p.last_latency_ms = latency
            from datetime import datetime as _dt
            p.last_check = _dt.utcnow()
    await _aio.gather(*[_one(p) for p in rows])
    await s.commit()
    return {"ok": True, "checked": len(rows)}


# ===== assign / unassign =====
@router.post("/{proxy_id}/assign")
async def assign_to_accounts(proxy_id: int, payload: AssignIn, s: Annotated[AsyncSession, Depends(get_session)]):
    p = await s.get(Proxy, proxy_id)
    if not p: raise HTTPException(404, "not found")
    changed: list[int] = []
    for aid in payload.account_ids:
        a = await s.get(Account, aid)
        if not a: continue
        a.proxy_id = proxy_id
        a.proxy = p.url  # синк legacy
        changed.append(aid)
    await s.commit()
    # рестарт затронутых аккаунтов с новым прокси
    for aid in changed:
        if acc_manager.get(aid):
            await acc_manager.stop_account(aid)
            await acc_manager.start_account(aid)
    if changed:
        await emit("account_changed", {"ids": changed, "action": "proxy_assign"})
        await emit("proxy_changed", {"ids": [proxy_id], "action": "assign"})
    return {"changed": changed}


@router.post("/auto_assign")
async def auto_assign(payload: AutoAssignIn, s: Annotated[AsyncSession, Depends(get_session)]):
    proxy_q = select(Proxy)
    if payload.only_alive:
        proxy_q = proxy_q.where(Proxy.status == "alive")
    proxies = (await s.execute(proxy_q.order_by(Proxy.id.asc()))).scalars().all()
    if not proxies:
        raise HTTPException(400, "no proxies available")

    acc_q = select(Account).where(Account.enabled == True)  # noqa: E712
    if payload.only_unassigned:
        acc_q = acc_q.where(Account.proxy_id.is_(None))
    accs = (await s.execute(acc_q.order_by(Account.id.asc()))).scalars().all()
    if not accs:
        return {"assigned": 0, "used": 0}

    # текущая загрузка прокси
    load: dict[int, int] = {}
    pairs = (await s.execute(
        select(Account.proxy_id, func.count(Account.id))
        .where(Account.proxy_id.is_not(None))
        .group_by(Account.proxy_id)
    )).all()
    for pid, c in pairs:
        load[pid] = c

    assigned = 0
    used: set[int] = set()
    pi = 0
    for acc in accs:
        # найдём ближайший прокси с load < max
        spins = 0
        while spins < len(proxies):
            p = proxies[pi % len(proxies)]
            pi += 1
            if load.get(p.id, 0) < payload.max_per_proxy:
                acc.proxy_id = p.id
                acc.proxy = p.url
                load[p.id] = load.get(p.id, 0) + 1
                used.add(p.id)
                assigned += 1
                break
            spins += 1
        else:
            break
    await s.commit()
    # рестарт всех изменённых
    for acc in accs[:assigned]:
        if acc_manager.get(acc.id):
            await acc_manager.stop_account(acc.id)
            await acc_manager.start_account(acc.id)
    if assigned:
        await emit("account_changed", {"ids": [a.id for a in accs[:assigned]], "action": "proxy_auto_assign"})
        await emit("proxy_changed", {"ids": list(used), "action": "auto_assign"})
    return {"assigned": assigned, "used": len(used)}


# ===== set / clear на конкретном аккаунте — встроен в /api/accounts/{id} =====
