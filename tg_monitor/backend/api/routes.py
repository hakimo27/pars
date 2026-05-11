import csv
import io
import os
import shutil
import tempfile
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from account_import import import_tdata_zip, import_session_file, import_string_session
from events import emit
from redis_bus import KEY_JOIN_STATUS, bus
from account_manager import manager as acc_manager
from auth import current_user, decode_token
from models import User as UserModel
from database import get_session
from models import Account, AccountGroup, Group, Keyword, Message, Proxy, Setting
from websocket_service import manager as ws_manager

router = APIRouter(dependencies=[Depends(current_user)])


# ===== schemas =====
class KeywordIn(BaseModel):
    word: str
    is_regex: bool = False
    is_blacklist: bool = False
    enabled: bool = True


class GroupPatch(BaseModel):
    enabled: bool | None = None
    muted: bool | None = None
    tags: str | None = None


class SettingIn(BaseModel):
    key: str
    value: str


class JoinIn(BaseModel):
    targets: list[str] | None = None
    tag: str | None = None  # вступать только в группы с этим тегом
    only_pending: bool = True
    min_delay: int = 45
    max_delay: int = 90
    max_joins: int = 30
    force: bool = False  # игнорировать warmup-изоляцию оркестратора


class AccountPatch(BaseModel):
    enabled: bool | None = None
    proxy: str | None = None
    proxy_id: int | None = None
    note: str | None = None
    role: str | None = None
    max_groups: int | None = None
    daily_quota: int | None = None
    active_from: int | None = None
    active_to: int | None = None
    orchestrator_ignore: bool | None = None


class LeaveIn(BaseModel):
    exclude_chat_ids: list[int] | None = None
    min_delay: int = 5
    max_delay: int = 12
    max_leaves: int = 200


class ProfileIn(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    about: str | None = None


class UsernameIn(BaseModel):
    username: str


class BulkIds(BaseModel):
    ids: list[int]


class AccountsBulkPatch(BaseModel):
    ids: list[int]
    enabled: bool | None = None
    role: str | None = None
    proxy_id: int | None = None
    note: str | None = None
    max_groups: int | None = None
    daily_quota: int | None = None
    active_from: int | None = None
    active_to: int | None = None
    orchestrator_ignore: bool | None = None


class GroupsBulkPatch(BaseModel):
    chat_ids: list[int]
    enabled: bool | None = None
    muted: bool | None = None
    add_tags: str | None = None     # comma-separated, добавить
    remove_tags: str | None = None  # comma-separated, убрать
    set_tags: str | None = None     # comma-separated, перезаписать


class KeywordsBulkPatch(BaseModel):
    ids: list[int]
    enabled: bool | None = None


# ===== dashboard =====
@router.get("/stats")
async def stats(s: Annotated[AsyncSession, Depends(get_session)]):
    today = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    g_total = (await s.execute(select(func.count(Group.chat_id)))).scalar_one()
    g_real = (await s.execute(select(func.count(Group.chat_id)).where(Group.chat_id < -10000))).scalar_one()
    g_enabled = (await s.execute(select(func.count(Group.chat_id)).where(Group.enabled == True))).scalar_one()  # noqa: E712
    msgs_today = (await s.execute(select(func.count(Message.id)).where(Message.date >= today))).scalar_one()
    leads_today = (await s.execute(select(func.count(Message.id)).where(Message.date >= today, Message.keyword.is_not(None)))).scalar_one()
    leads_total = (await s.execute(select(func.count(Message.id)).where(Message.keyword.is_not(None)))).scalar_one()
    accs_total = (await s.execute(select(func.count(Account.id)))).scalar_one()
    accs_online = (await s.execute(select(func.count(Account.id)).where(Account.status == "online"))).scalar_one()
    return {
        "groups_total": g_total, "groups_real": g_real, "groups_enabled": g_enabled,
        "messages_today": msgs_today, "leads_today": leads_today, "leads_total": leads_total,
        "accounts_total": accs_total, "accounts_online": accs_online,
    }


# ===== messages =====
@router.get("/messages")
async def list_messages(
    s: Annotated[AsyncSession, Depends(get_session)],
    q: str | None = None,
    keyword: str | None = None,
    chat_id: int | None = None,
    account_id: int | None = None,
    leads_only: bool = False,
    hours: int | None = None,
    with_total: bool = False,
    limit: int = Query(100, le=500),
    offset: int = 0,
):
    base = select(Message)
    if q: base = base.where(Message.text.ilike(f"%{q}%"))
    if keyword: base = base.where(Message.keyword == keyword)
    if chat_id: base = base.where(Message.chat_id == chat_id)
    if account_id: base = base.where(Message.account_id == account_id)
    if leads_only: base = base.where(Message.keyword.is_not(None))
    if hours: base = base.where(Message.date >= datetime.utcnow() - timedelta(hours=hours))
    rows = (await s.execute(base.order_by(Message.date.desc()).limit(limit).offset(offset))).scalars().all()
    items = [_msg_dict(m) for m in rows]
    if with_total:
        total = (await s.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
        return {"items": items, "total": int(total)}
    return items


def _msg_dict(m: Message) -> dict:
    return {
        "id": m.id, "account_id": m.account_id, "tg_message_id": m.tg_message_id,
        "chat_id": m.chat_id, "chat_title": m.chat_title, "chat_username": m.chat_username,
        "chat_type": m.chat_type, "sender_id": m.sender_id, "sender_name": m.sender_name,
        "text": m.text, "keyword": m.keyword, "link": m.link,
        "date": m.date.isoformat() if m.date else None,
    }


@router.get("/messages/export.csv")
async def export_csv(
    s: Annotated[AsyncSession, Depends(get_session)],
    leads_only: bool = True,
    hours: int | None = None,
):
    stmt = select(Message).order_by(Message.date.desc())
    if leads_only: stmt = stmt.where(Message.keyword.is_not(None))
    if hours: stmt = stmt.where(Message.date >= datetime.utcnow() - timedelta(hours=hours))
    rows = (await s.execute(stmt)).scalars().all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["date", "account_id", "chat_title", "chat_username", "sender_name", "keyword", "text", "link"])
    for m in rows:
        w.writerow([
            m.date.isoformat() if m.date else "", m.account_id or "",
            m.chat_title or "", m.chat_username or "", m.sender_name or "",
            m.keyword or "", (m.text or "").replace("\n", " "), m.link or "",
        ])
    buf.seek(0)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": 'attachment; filename="leads.csv"'})


# ===== groups =====
@router.get("/groups")
async def list_groups(
    s: Annotated[AsyncSession, Depends(get_session)],
    q: str | None = None,
    tag: str | None = None,
    real_only: bool = False,
    stubs_only: bool = False,
    bots_only: bool = False,
    account_id: int | None = None,
    limit: int = Query(1000, le=5000),
    offset: int = 0,
):
    stmt = select(Group)
    if q: stmt = stmt.where(Group.title.ilike(f"%{q}%"))
    if tag: stmt = stmt.where(Group.tags.ilike(f"%{tag}%"))
    if real_only: stmt = stmt.where(Group.chat_id < -10000)
    if stubs_only: stmt = stmt.where(Group.chat_id < 0)
    if bots_only or account_id:
        ag_q = select(AccountGroup.chat_id).distinct()
        if account_id:
            ag_q = ag_q.where(AccountGroup.account_id == account_id)
        joined_ids = (await s.execute(ag_q)).scalars().all()
        if not joined_ids:
            return []
        stmt = stmt.where(Group.chat_id.in_(joined_ids))
    stmt = stmt.order_by(Group.last_activity.desc().nullslast()).limit(limit).offset(offset)
    rows = (await s.execute(stmt)).scalars().all()

    # accounts per group
    chat_ids = [g.chat_id for g in rows]
    by_chat: dict[int, list[int]] = {}
    if chat_ids:
        pairs = (await s.execute(select(AccountGroup.chat_id, AccountGroup.account_id).where(AccountGroup.chat_id.in_(chat_ids)))).all()
        for cid, aid in pairs:
            by_chat.setdefault(cid, []).append(aid)

    return [{
        "chat_id": g.chat_id, "title": g.title, "username": g.username, "chat_type": g.chat_type,
        "enabled": g.enabled, "muted": g.muted, "message_count": g.message_count,
        "last_activity": g.last_activity.isoformat() if g.last_activity else None,
        "tags": [t for t in (g.tags or "").split(",") if t],
        "account_ids": by_chat.get(g.chat_id, []),
    } for g in rows]


@router.get("/groups/tags")
async def list_tags(s: Annotated[AsyncSession, Depends(get_session)]):
    rows = (await s.execute(select(Group.tags).where(Group.tags != ""))).scalars().all()
    counter: dict[str, int] = {}
    for t in rows:
        for tag in (t or "").split(","):
            tag = tag.strip()
            if tag:
                counter[tag] = counter.get(tag, 0) + 1
    return [{"tag": k, "count": v} for k, v in sorted(counter.items(), key=lambda x: -x[1])]


@router.patch("/groups/{chat_id}")
async def patch_group(chat_id: int, payload: GroupPatch, s: Annotated[AsyncSession, Depends(get_session)]):
    g = await s.get(Group, chat_id)
    if not g: raise HTTPException(404, "group not found")
    if payload.enabled is not None: g.enabled = payload.enabled
    if payload.muted is not None: g.muted = payload.muted
    if payload.tags is not None:
        g.tags = ",".join(t.strip() for t in payload.tags.split(",") if t.strip())
    await s.commit()
    await acc_manager.reload_filters()
    await emit("group_changed", {"chat_ids": [chat_id], "action": "patch"})
    return {"ok": True}


# ===== keywords =====
@router.get("/keywords")
async def list_keywords(s: Annotated[AsyncSession, Depends(get_session)]):
    rows = (await s.execute(select(Keyword).order_by(Keyword.id.desc()))).scalars().all()
    return [{"id": k.id, "word": k.word, "is_regex": k.is_regex, "is_blacklist": k.is_blacklist, "enabled": k.enabled} for k in rows]


@router.post("/keywords")
async def add_keyword(payload: KeywordIn, s: Annotated[AsyncSession, Depends(get_session)]):
    k = Keyword(word=payload.word, is_regex=payload.is_regex, is_blacklist=payload.is_blacklist, enabled=payload.enabled)
    s.add(k)
    try: await s.commit()
    except Exception:
        await s.rollback()
        raise HTTPException(400, "duplicate")
    await acc_manager.reload_filters()
    await emit("keyword_changed", {"ids": [k.id], "action": "create"})
    return {"id": k.id}


@router.delete("/keywords/{kid}")
async def del_keyword(kid: int, s: Annotated[AsyncSession, Depends(get_session)]):
    await s.execute(delete(Keyword).where(Keyword.id == kid))
    await s.commit()
    await acc_manager.reload_filters()
    await emit("keyword_changed", {"ids": [kid], "action": "delete"})
    return {"ok": True}


class KeywordPatch(BaseModel):
    word: str | None = None
    is_regex: bool | None = None
    is_blacklist: bool | None = None
    enabled: bool | None = None


@router.patch("/keywords/{kid}")
async def patch_keyword(kid: int, payload: KeywordPatch, s: Annotated[AsyncSession, Depends(get_session)]):
    k = await s.get(Keyword, kid)
    if not k: raise HTTPException(404, "keyword not found")
    if payload.word is not None: k.word = payload.word.strip()
    if payload.is_regex is not None: k.is_regex = payload.is_regex
    if payload.is_blacklist is not None: k.is_blacklist = payload.is_blacklist
    if payload.enabled is not None: k.enabled = payload.enabled
    try: await s.commit()
    except Exception:
        await s.rollback()
        raise HTTPException(400, "duplicate")
    await acc_manager.reload_filters()
    await emit("keyword_changed", {"ids": [kid], "action": "patch"})
    return {"ok": True}


class KeywordTestIn(BaseModel):
    word: str
    is_regex: bool = False
    is_blacklist: bool = False
    sample_limit: int = 100


@router.post("/keywords/_test")
async def test_keyword(payload: KeywordTestIn, s: Annotated[AsyncSession, Depends(get_session)]):
    """Прогнать pattern по последним N сообщениям и показать матчи. Помогает проверить regex до сохранения."""
    import re as _re
    if payload.is_regex:
        try:
            pat = _re.compile(payload.word, _re.IGNORECASE)
        except Exception as e:
            raise HTTPException(400, f"bad regex: {e}")
    else:
        pat = None
    msgs = (await s.execute(
        select(Message).order_by(Message.date.desc()).limit(max(10, min(500, payload.sample_limit)))
    )).scalars().all()
    matches = []
    for m in msgs:
        text = m.text or ""
        hit = False
        if pat:
            hit = bool(pat.search(text))
        else:
            hit = payload.word.lower() in text.lower()
        if hit:
            matches.append({
                "id": m.id, "chat_title": m.chat_title, "text": text[:300],
                "date": m.date.isoformat() if m.date else None,
            })
    return {
        "scanned": len(msgs),
        "matched": len(matches),
        "samples": matches[:25],
    }


# ===== accounts =====
@router.get("/accounts")
async def list_accounts(s: Annotated[AsyncSession, Depends(get_session)]):
    rows = (await s.execute(select(Account).order_by(Account.id.asc()))).scalars().all()
    pairs = (await s.execute(select(AccountGroup.account_id, func.count(AccountGroup.id)).group_by(AccountGroup.account_id))).all()
    counts = {a: c for a, c in pairs}
    from models import Proxy as _Px
    proxy_ids = {a.proxy_id for a in rows if a.proxy_id}
    proxies_map: dict[int, dict] = {}
    if proxy_ids:
        prows = (await s.execute(select(_Px).where(_Px.id.in_(proxy_ids)))).scalars().all()
        for p in prows:
            masked = p.url
            try:
                if "@" in masked and "://" in masked:
                    sch, rest = masked.split("://", 1)
                    if "@" in rest:
                        _, host = rest.split("@", 1)
                        masked = f"{sch}://***@{host}"
            except Exception:
                pass
            proxies_map[p.id] = {
                "id": p.id, "label": p.label, "country": p.country,
                "status": p.status, "url_masked": masked,
                "latency": p.last_latency_ms,
            }
    return [{
        "id": a.id, "phone": a.phone, "user_id": a.user_id, "username": a.username,
        "first_name": a.first_name, "dc_id": a.dc_id, "source": a.source,
        "proxy": a.proxy, "proxy_id": a.proxy_id,
        "proxy_info": proxies_map.get(a.proxy_id) if a.proxy_id else None,
        "note": a.note,
        "enabled": a.enabled, "status": a.status, "last_error": a.last_error,
        "last_seen": a.last_seen.isoformat() if a.last_seen else None,
        "role": a.role or "crawler",
        "max_groups": a.max_groups or 0,
        "daily_quota": a.daily_quota or 0,
        "active_from": a.active_from if a.active_from is not None else 9,
        "active_to": a.active_to if a.active_to is not None else 23,
        "warmup_until": a.warmup_until.isoformat() if a.warmup_until else None,
        "flood_until": a.flood_until.isoformat() if a.flood_until else None,
        "degraded_at": a.degraded_at.isoformat() if a.degraded_at else None,
        "failover_applied_at": a.failover_applied_at.isoformat() if a.failover_applied_at else None,
        "orchestrator_ignore": bool(a.orchestrator_ignore),
        "groups_count": counts.get(a.id, 0),
        "running": acc_manager.get(a.id) is not None,
    } for a in rows]


@router.get("/accounts/{account_id}/groups")
async def list_account_groups(account_id: int, s: Annotated[AsyncSession, Depends(get_session)]):
    chat_ids = (await s.execute(select(AccountGroup.chat_id).where(AccountGroup.account_id == account_id))).scalars().all()
    if not chat_ids: return []
    rows = (await s.execute(select(Group).where(Group.chat_id.in_(chat_ids)).order_by(Group.last_activity.desc().nullslast()))).scalars().all()
    return [{
        "chat_id": g.chat_id, "title": g.title, "username": g.username, "chat_type": g.chat_type,
        "enabled": g.enabled, "muted": g.muted, "message_count": g.message_count,
        "last_activity": g.last_activity.isoformat() if g.last_activity else None,
        "tags": [t for t in (g.tags or "").split(",") if t],
    } for g in rows]


@router.post("/accounts/import_tdata")
async def upload_tdata(
    file: UploadFile = File(...),
    proxy: str = Form(""),
    proxy_id: int | None = Form(None),
    auto_proxy: bool = Form(False),
    max_per_proxy: int = Form(3),
    note: str = Form(""),
    name: str = Form(None),
    role: str = Form("crawler"),
    pool_first_name_id: int | None = Form(None),
    pool_last_name_id: int | None = Form(None),
    pool_username_id: int | None = Form(None),
    pool_photo_id: int | None = Form(None),
    hide_phone: bool = Form(True),
    s: AsyncSession = Depends(get_session),
):
    if not file.filename.endswith(".zip"):
        raise HTTPException(400, "expected .zip with tdata folder")

    proxy_url: str | None = (proxy or "").strip() or None
    px: Proxy | None = None
    if proxy_id:
        px = await s.get(Proxy, proxy_id)
        if not px:
            raise HTTPException(404, "proxy not found")
        proxy_url = px.url
    elif auto_proxy and not proxy_url:
        px = await _pick_free_proxy(s, max_per_proxy=max(1, int(max_per_proxy)))
        if not px:
            raise HTTPException(400, "no free alive proxy available (all are at capacity or none alive)")
        proxy_url = px.url

    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
        shutil.copyfileobj(file.file, tmp)
        tmp_path = tmp.name
    try:
        info = await import_tdata_zip(tmp_path, suggested_name=name or file.filename.removesuffix(".zip"), proxy_str=proxy_url)
    finally:
        try: os.unlink(tmp_path)
        except Exception: pass
    if not info["ok"]: raise HTTPException(400, info.get("error", "import failed"))
    result = await _create_account(s, info, source="tdata", proxy=proxy_url, proxy_id=(px.id if px else None), note=note or None, role=role)
    # post-create: применить пулы идентичности
    if any([pool_first_name_id, pool_last_name_id, pool_username_id, pool_photo_id]) or hide_phone:
        from pool_service import apply_to_account
        pool_res = await apply_to_account(
            account_id=result["id"],
            first_name_pool_id=pool_first_name_id,
            last_name_pool_id=pool_last_name_id,
            username_pool_id=pool_username_id,
            photo_pool_id=pool_photo_id,
            hide_phone=hide_phone,
        )
        result["pool"] = pool_res
    return result


@router.post("/accounts/import_session")
async def upload_session_file(
    file: UploadFile = File(...),
    proxy: str = Form(""),
    proxy_id: int | None = Form(None),
    auto_proxy: bool = Form(False),
    max_per_proxy: int = Form(3),
    note: str = Form(""),
    name: str = Form(None),
    role: str = Form("crawler"),
    pool_first_name_id: int | None = Form(None),
    pool_last_name_id: int | None = Form(None),
    pool_username_id: int | None = Form(None),
    pool_photo_id: int | None = Form(None),
    hide_phone: bool = Form(True),
    s: AsyncSession = Depends(get_session),
):
    """Импорт `.session` файла Telethon (SQLite-формат)."""
    if not (file.filename or "").endswith(".session"):
        raise HTTPException(400, "expected .session file")

    proxy_url: str | None = (proxy or "").strip() or None
    px: Proxy | None = None
    if proxy_id:
        px = await s.get(Proxy, proxy_id)
        if not px:
            raise HTTPException(404, "proxy not found")
        proxy_url = px.url
    elif auto_proxy and not proxy_url:
        px = await _pick_free_proxy(s, max_per_proxy=max(1, int(max_per_proxy)))
        if not px:
            raise HTTPException(400, "no free alive proxy available")
        proxy_url = px.url

    with tempfile.NamedTemporaryFile(suffix=".session", delete=False) as tmp:
        shutil.copyfileobj(file.file, tmp)
        tmp_path = tmp.name
    try:
        info = await import_session_file(
            tmp_path,
            suggested_name=name or (file.filename or "imported").removesuffix(".session"),
            proxy_str=proxy_url,
        )
    finally:
        try: os.unlink(tmp_path)
        except Exception: pass
    if not info["ok"]:
        raise HTTPException(400, info.get("error", "import failed"))
    result = await _create_account(
        s, info, source="session", proxy=proxy_url,
        proxy_id=(px.id if px else None), note=note or None, role=role,
    )
    if any([pool_first_name_id, pool_last_name_id, pool_username_id, pool_photo_id]) or hide_phone:
        from pool_service import apply_to_account
        result["pool"] = await apply_to_account(
            account_id=result["id"],
            first_name_pool_id=pool_first_name_id,
            last_name_pool_id=pool_last_name_id,
            username_pool_id=pool_username_id,
            photo_pool_id=pool_photo_id,
            hide_phone=hide_phone,
        )
    return result


class StringSessionIn(BaseModel):
    string: str
    name: str | None = None
    proxy: str | None = None
    proxy_id: int | None = None
    auto_proxy: bool = False
    max_per_proxy: int = 3
    note: str | None = None
    role: str = "crawler"
    pool_first_name_id: int | None = None
    pool_last_name_id: int | None = None
    pool_username_id: int | None = None
    pool_photo_id: int | None = None
    hide_phone: bool = True


@router.post("/accounts/import_string")
async def upload_string_session(payload: StringSessionIn, s: Annotated[AsyncSession, Depends(get_session)]):
    """Импорт Telethon StringSession (текстовая строка из любого скрипта/менеджера)."""
    if not (payload.string or "").strip():
        raise HTTPException(400, "empty string")

    proxy_url: str | None = (payload.proxy or "").strip() or None
    px: Proxy | None = None
    if payload.proxy_id:
        px = await s.get(Proxy, payload.proxy_id)
        if not px:
            raise HTTPException(404, "proxy not found")
        proxy_url = px.url
    elif payload.auto_proxy and not proxy_url:
        px = await _pick_free_proxy(s, max_per_proxy=max(1, int(payload.max_per_proxy)))
        if not px:
            raise HTTPException(400, "no free alive proxy available")
        proxy_url = px.url

    info = await import_string_session(payload.string, suggested_name=payload.name, proxy_str=proxy_url)
    if not info["ok"]:
        raise HTTPException(400, info.get("error", "import failed"))
    result = await _create_account(
        s, info, source="string", proxy=proxy_url,
        proxy_id=(px.id if px else None), note=payload.note, role=payload.role,
    )
    if any([payload.pool_first_name_id, payload.pool_last_name_id,
            payload.pool_username_id, payload.pool_photo_id]) or payload.hide_phone:
        from pool_service import apply_to_account
        result["pool"] = await apply_to_account(
            account_id=result["id"],
            first_name_pool_id=payload.pool_first_name_id,
            last_name_pool_id=payload.pool_last_name_id,
            username_pool_id=payload.pool_username_id,
            photo_pool_id=payload.pool_photo_id,
            hide_phone=payload.hide_phone,
        )
    return result


async def _pick_free_proxy(s: AsyncSession, max_per_proxy: int) -> Proxy | None:
    """Берёт alive-прокси с наименьшей загрузкой, у которой <max_per_proxy аккаунтов."""
    rows = (await s.execute(
        select(Proxy.id, Proxy.url, func.count(Account.id))
        .select_from(Proxy)
        .join(Account, Account.proxy_id == Proxy.id, isouter=True)
        .where(Proxy.status == "alive")
        .group_by(Proxy.id)
        .order_by(func.count(Account.id).asc(), Proxy.id.asc())
    )).all()
    for pid, _url, cnt in rows:
        if (cnt or 0) < max_per_proxy:
            return await s.get(Proxy, pid)
    return None


async def _create_account(s: AsyncSession, info: dict, source: str, proxy: str | None, note: str | None, proxy_id: int | None = None, role: str = "crawler") -> dict:
    if info.get("user_id"):
        existing = (await s.execute(select(Account).where(Account.user_id == info["user_id"]))).scalar_one_or_none()
        if existing:
            raise HTTPException(409, f"account already imported (id={existing.id})")
    valid_role = role if role in ("crawler", "outreach", "personal", "reserve") else "crawler"
    acc = Account(
        phone=info.get("phone"), user_id=info.get("user_id"),
        username=info.get("username"), first_name=info.get("first_name"),
        dc_id=info.get("dc_id"), session_path=info["session_path"],
        source=source, proxy=proxy, proxy_id=proxy_id, note=note, enabled=True,
        role=valid_role,
    )
    s.add(acc)
    await s.commit()
    await acc_manager.start_account(acc.id)
    await emit("account_changed", {"ids": [acc.id], "action": "create"})
    return {"id": acc.id, "phone": acc.phone, "user_id": acc.user_id, "username": acc.username}


@router.patch("/accounts/{account_id}")
async def patch_account(account_id: int, payload: AccountPatch, s: Annotated[AsyncSession, Depends(get_session)]):
    a = await s.get(Account, account_id)
    if not a: raise HTTPException(404, "account not found")
    restart = False
    if payload.proxy_id is not None:
        from models import Proxy as _Px
        if payload.proxy_id == 0:
            a.proxy_id = None
            a.proxy = None
        else:
            px = await s.get(_Px, payload.proxy_id)
            if not px:
                raise HTTPException(404, "proxy not found")
            a.proxy_id = px.id
            a.proxy = px.url
        restart = True
    if payload.proxy is not None:
        a.proxy = payload.proxy or None
        a.proxy_id = None  # ручной override
        restart = True
    if payload.note is not None: a.note = payload.note or None
    if payload.role is not None:
        if payload.role not in ("crawler", "outreach", "personal", "reserve"):
            raise HTTPException(400, "role must be crawler|outreach|personal|reserve")
        a.role = payload.role
    if payload.max_groups is not None:
        a.max_groups = max(0, min(2000, int(payload.max_groups)))
    if payload.daily_quota is not None:
        a.daily_quota = max(0, min(500, int(payload.daily_quota)))
    if payload.active_from is not None:
        a.active_from = max(0, min(23, int(payload.active_from)))
    if payload.active_to is not None:
        a.active_to = max(0, min(23, int(payload.active_to)))
    if payload.orchestrator_ignore is not None:
        a.orchestrator_ignore = bool(payload.orchestrator_ignore)
    if payload.enabled is not None and payload.enabled != a.enabled:
        a.enabled = payload.enabled
        await s.commit()
        if payload.enabled:
            await acc_manager.start_account(account_id)
        else:
            await acc_manager.stop_account(account_id)
        await emit("account_changed", {"ids": [account_id], "action": "patch"})
        return {"ok": True}
    await s.commit()
    if restart and a.enabled:
        await acc_manager.stop_account(account_id)
        await acc_manager.start_account(account_id)
    await emit("account_changed", {"ids": [account_id], "action": "patch"})
    return {"ok": True}


@router.post("/accounts/{account_id}/orchestrator/clear_state")
async def clear_orchestrator_state(account_id: int, s: Annotated[AsyncSession, Depends(get_session)]):
    """Сбросить «застрявшие» оркестрационные флаги аккаунта.

    Очищает flood_until / degraded_at / failover_applied_at — чтобы аккаунт
    вернулся в боевую ротацию без перезагрузки. warmup_until НЕ трогаем
    (для прогрева есть свой UI). Используется когда админ видит «застрявший»
    статус (например, FloodWait давно прошёл, но аккаунт всё ещё помечен).
    """
    a = await s.get(Account, account_id)
    if not a:
        raise HTTPException(404, "account not found")
    cleared = []
    if a.flood_until:
        a.flood_until = None; cleared.append("flood_until")
    if a.degraded_at:
        a.degraded_at = None; cleared.append("degraded_at")
    if a.failover_applied_at:
        a.failover_applied_at = None; cleared.append("failover_applied_at")
    await s.commit()
    await emit("account_changed", {"ids": [account_id], "action": "clear_orchestrator_state", "cleared": cleared})
    return {"ok": True, "cleared": cleared}


@router.delete("/accounts/{account_id}")
async def delete_account(account_id: int, s: Annotated[AsyncSession, Depends(get_session)]):
    a = await s.get(Account, account_id)
    if not a: raise HTTPException(404, "account not found")
    await acc_manager.stop_account(account_id)
    for ext in ("", ".session", ".session-journal"):
        try: os.unlink(a.session_path + ext)
        except Exception: pass
    await s.execute(delete(AccountGroup).where(AccountGroup.account_id == account_id))
    await s.execute(delete(Account).where(Account.id == account_id))
    await s.commit()
    await emit("account_changed", {"ids": [account_id], "action": "delete"})
    return {"ok": True}


@router.post("/accounts/sync_all")
async def sync_all_dialogs():
    result = []
    for svc in acc_manager.all():
        try:
            n = await svc.sync_dialogs()
            result.append({"account_id": svc.account_id, "synced": n})
        except Exception as e:
            result.append({"account_id": svc.account_id, "error": str(e)})
    await acc_manager.reload_filters()
    return {"ok": True, "accounts": result}


@router.post("/accounts/{account_id}/sync_dialogs")
async def sync_dialogs(account_id: int):
    svc = acc_manager.get(account_id)
    if not svc: raise HTTPException(404, "account not running")
    n = await svc.sync_dialogs()
    await acc_manager.reload_filters()
    return {"ok": True, "synced": n}


# ===== auto-join (per-account) =====
async def _check_warmup_isolation(s: AsyncSession, account_id: int, force: bool) -> None:
    """Если warmup_isolation_enabled и аккаунт сейчас греется — блокируем joins.
    `force=True` снимает запрет."""
    if force:
        return
    from orchestrator import settings as orch_settings
    cfg = await orch_settings.get_settings(s)
    if not cfg.get("warmup_isolation_enabled", True):
        return
    a = await s.get(Account, account_id)
    if a and a.warmup_until and a.warmup_until > datetime.utcnow():
        raise HTTPException(409, {
            "error": "warming",
            "message": "account is in warmup-isolation; pass force=true to override",
            "warmup_until": a.warmup_until.isoformat(),
        })


@router.post("/accounts/{account_id}/groups/{chat_id}/join")
async def join_one_group(account_id: int, chat_id: int, s: Annotated[AsyncSession, Depends(get_session)]):
    await _check_warmup_isolation(s, account_id, force=False)
    svc = acc_manager.get(account_id)
    if not svc: raise HTTPException(404, "account not running")
    g = await s.get(Group, chat_id)
    if not g: raise HTTPException(404, "group not found")
    if not g.username: raise HTTPException(400, "no @username")
    ok, reason = await svc.join_one(g.username)
    return {"ok": ok, "reason": reason}


@router.post("/accounts/{account_id}/join_batch")
async def join_batch(account_id: int, payload: JoinIn, s: Annotated[AsyncSession, Depends(get_session)]):
    await _check_warmup_isolation(s, account_id, force=payload.force)
    svc = acc_manager.get(account_id)
    if not svc: raise HTTPException(404, "account not running")
    if svc.join_is_running(): raise HTTPException(409, "already running")

    if payload.targets:
        targets = [t.strip() for t in payload.targets if t and t.strip()]
    else:
        stmt = select(Group).where(Group.chat_id < 0, Group.username.is_not(None))
        if payload.tag:
            stmt = stmt.where(Group.tags.ilike(f"%{payload.tag}%"))
        rows = (await s.execute(stmt)).scalars().all()
        already_chat_ids = (await s.execute(select(AccountGroup.chat_id).where(AccountGroup.account_id == account_id))).scalars().all()
        already_unames: set[str] = set()
        if already_chat_ids:
            already = (await s.execute(select(Group.username).where(Group.chat_id.in_(already_chat_ids), Group.username.is_not(None)))).scalars().all()
            already_unames = set(already)
        targets = [g.username for g in rows if g.username and g.username not in already_unames]

    if not targets: raise HTTPException(400, "no targets")
    await svc.start_auto_join(
        targets,
        min_delay=max(20, payload.min_delay),
        max_delay=max(payload.max_delay, payload.min_delay + 10),
        max_joins=max(1, min(500, payload.max_joins)),
    )
    return {"started": True, "queued": len(targets), "max_joins": payload.max_joins}


@router.post("/accounts/{account_id}/join_stop")
async def join_stop(account_id: int):
    svc = acc_manager.get(account_id)
    if not svc: raise HTTPException(404, "account not running")
    await svc.stop_join()
    return {"ok": True}


# ===== leave (отписка) =====
@router.post("/accounts/{account_id}/groups/{chat_id}/leave")
async def leave_one(account_id: int, chat_id: int):
    svc = acc_manager.get(account_id)
    if not svc: raise HTTPException(404, "account not running")
    ok, reason = await svc.leave_one(chat_id)
    return {"ok": ok, "reason": reason}


@router.post("/accounts/{account_id}/leave_all")
async def leave_all(account_id: int, payload: LeaveIn):
    svc = acc_manager.get(account_id)
    if not svc: raise HTTPException(404, "account not running")
    if svc.leave_is_running(): raise HTTPException(409, "leave already running")
    try:
        await svc.start_leave_all(
            exclude_chat_ids=payload.exclude_chat_ids,
            min_delay=max(2, payload.min_delay),
            max_delay=max(payload.max_delay, payload.min_delay + 2),
            max_leaves=max(1, min(1000, payload.max_leaves)),
        )
    except Exception as e:
        raise HTTPException(400, f"{type(e).__name__}: {e}")
    return {"started": True}


@router.post("/accounts/{account_id}/leave_stop")
async def leave_stop(account_id: int):
    svc = acc_manager.get(account_id)
    if not svc: raise HTTPException(404, "account not running")
    await svc.stop_leave()
    return {"ok": True}


@router.get("/accounts/{account_id}/leave_status")
async def leave_status(account_id: int):
    svc = acc_manager.get(account_id)
    if svc and svc.leave_status.get("total"):
        return svc.leave_status
    return {"running": False, "total": 0, "done": 0, "left": 0, "skipped": 0, "errors": 0, "current": None, "last_error": None}


# ===== profile photo =====
@router.post("/accounts/{account_id}/photo")
async def set_photo(account_id: int, file: UploadFile = File(...)):
    svc = acc_manager.get(account_id)
    if not svc: raise HTTPException(404, "account not running")
    ext = (file.filename or "").rsplit(".", 1)[-1].lower()
    if ext not in ("jpg", "jpeg", "png", "webp"):
        raise HTTPException(400, "use jpg/png/webp")
    with tempfile.NamedTemporaryFile(suffix=f".{ext}", delete=False) as tmp:
        shutil.copyfileobj(file.file, tmp)
        tmp_path = tmp.name
    try:
        return await svc.update_photo(tmp_path)
    except Exception as e:
        raise HTTPException(400, f"{type(e).__name__}: {e}")
    finally:
        try: os.unlink(tmp_path)
        except Exception: pass


@router.delete("/accounts/{account_id}/photo")
async def del_photo(account_id: int):
    svc = acc_manager.get(account_id)
    if not svc: raise HTTPException(404, "account not running")
    try:
        return await svc.delete_photo()
    except Exception as e:
        raise HTTPException(400, f"{type(e).__name__}: {e}")


# ===== profile / username =====
@router.post("/accounts/{account_id}/profile")
async def set_profile(account_id: int, payload: ProfileIn):
    svc = acc_manager.get(account_id)
    if not svc: raise HTTPException(404, "account not running")
    try:
        return await svc.update_profile(payload.first_name, payload.last_name, payload.about)
    except Exception as e:
        raise HTTPException(400, f"{type(e).__name__}: {e}")


@router.post("/accounts/{account_id}/username")
async def set_username(account_id: int, payload: UsernameIn):
    svc = acc_manager.get(account_id)
    if not svc: raise HTTPException(404, "account not running")
    try:
        return await svc.update_username(payload.username)
    except Exception as e:
        raise HTTPException(400, f"{type(e).__name__}: {e}")


@router.get("/accounts/{account_id}/join_status")
async def account_join_status(account_id: int):
    svc = acc_manager.get(account_id)
    if svc and svc.join_status.get("total"):
        return svc.join_status
    persisted = await bus.get_json(KEY_JOIN_STATUS.format(account_id=account_id))
    if persisted:
        return persisted
    return {"running": False, "total": 0, "done": 0, "joined": 0, "skipped": 0, "errors": 0, "current": None, "last_error": None}


# ===== settings =====
@router.get("/settings")
async def get_settings(s: Annotated[AsyncSession, Depends(get_session)]):
    rows = (await s.execute(select(Setting))).scalars().all()
    return {r.key: r.value for r in rows}


@router.put("/settings")
async def put_settings(items: list[SettingIn], s: Annotated[AsyncSession, Depends(get_session)]):
    for it in items:
        existing = await s.get(Setting, it.key)
        if existing: existing.value = it.value
        else: s.add(Setting(key=it.key, value=it.value))
    await s.commit()
    return {"ok": True}


# ===== bulk-операции =====
@router.patch("/accounts/bulk")
async def accounts_bulk_patch(body: AccountsBulkPatch, s: Annotated[AsyncSession, Depends(get_session)]):
    if not body.ids:
        return {"ok": True, "affected": 0}
    rows = (await s.execute(select(Account).where(Account.id.in_(body.ids)))).scalars().all()
    if body.role is not None and body.role not in ("crawler", "outreach", "personal", "reserve"):
        raise HTTPException(400, "role must be crawler|outreach|personal|reserve")
    affected = 0
    enable_targets: list[int] = []
    disable_targets: list[int] = []
    restart_targets: list[int] = []
    for a in rows:
        if body.enabled is not None and a.enabled != body.enabled:
            a.enabled = body.enabled
            (enable_targets if body.enabled else disable_targets).append(a.id)
        if body.role is not None: a.role = body.role
        if body.proxy_id is not None:
            if body.proxy_id == 0:
                a.proxy_id = None; a.proxy = None
            else:
                px = await s.get(Proxy, body.proxy_id)
                if not px:
                    raise HTTPException(404, f"proxy not found: {body.proxy_id}")
                a.proxy_id = px.id; a.proxy = px.url
            if a.enabled and a.id not in (enable_targets + disable_targets):
                restart_targets.append(a.id)
        if body.note is not None: a.note = body.note or None
        if body.max_groups is not None:
            a.max_groups = max(0, min(2000, int(body.max_groups)))
        if body.daily_quota is not None:
            a.daily_quota = max(0, min(500, int(body.daily_quota)))
        if body.active_from is not None:
            a.active_from = max(0, min(23, int(body.active_from)))
        if body.active_to is not None:
            a.active_to = max(0, min(23, int(body.active_to)))
        if body.orchestrator_ignore is not None:
            a.orchestrator_ignore = bool(body.orchestrator_ignore)
        affected += 1
    await s.commit()
    for aid in disable_targets: await acc_manager.stop_account(aid)
    for aid in enable_targets:  await acc_manager.start_account(aid)
    for aid in restart_targets:
        await acc_manager.stop_account(aid); await acc_manager.start_account(aid)
    if affected:
        await emit("account_changed", {"ids": body.ids, "action": "bulk_patch"})
    return {"ok": True, "affected": affected}


@router.delete("/accounts/bulk")
async def accounts_bulk_delete(body: BulkIds, s: Annotated[AsyncSession, Depends(get_session)]):
    if not body.ids:
        return {"ok": True, "affected": 0}
    rows = (await s.execute(select(Account).where(Account.id.in_(body.ids)))).scalars().all()
    affected = 0
    for a in rows:
        await acc_manager.stop_account(a.id)
        for ext in ("", ".session", ".session-journal"):
            try: os.unlink(a.session_path + ext)
            except Exception: pass
        await s.execute(delete(AccountGroup).where(AccountGroup.account_id == a.id))
        await s.execute(delete(Account).where(Account.id == a.id))
        affected += 1
    await s.commit()
    if affected:
        await emit("account_changed", {"ids": body.ids, "action": "bulk_delete"})
    return {"ok": True, "affected": affected}


@router.patch("/keywords/bulk")
async def keywords_bulk_patch(body: KeywordsBulkPatch, s: Annotated[AsyncSession, Depends(get_session)]):
    if not body.ids:
        return {"ok": True, "affected": 0}
    rows = (await s.execute(select(Keyword).where(Keyword.id.in_(body.ids)))).scalars().all()
    affected = 0
    for k in rows:
        if body.enabled is not None and k.enabled != body.enabled:
            k.enabled = body.enabled
            affected += 1
    await s.commit()
    if affected:
        await acc_manager.reload_filters()
        await emit("keyword_changed", {"ids": body.ids, "action": "bulk_patch"})
    return {"ok": True, "affected": affected}


@router.delete("/keywords/bulk")
async def keywords_bulk_delete(body: BulkIds, s: Annotated[AsyncSession, Depends(get_session)]):
    if not body.ids:
        return {"ok": True, "affected": 0}
    r = await s.execute(delete(Keyword).where(Keyword.id.in_(body.ids)))
    await s.commit()
    n = r.rowcount or 0
    if n:
        await acc_manager.reload_filters()
        await emit("keyword_changed", {"ids": body.ids, "action": "bulk_delete"})
    return {"ok": True, "affected": n}


@router.patch("/groups/bulk")
async def groups_bulk_patch(body: GroupsBulkPatch, s: Annotated[AsyncSession, Depends(get_session)]):
    if not body.chat_ids:
        return {"ok": True, "affected": 0}
    rows = (await s.execute(select(Group).where(Group.chat_id.in_(body.chat_ids)))).scalars().all()
    affected = 0
    for g in rows:
        if body.enabled is not None: g.enabled = body.enabled
        if body.muted is not None:   g.muted = body.muted
        cur_tags = [t.strip() for t in (g.tags or "").split(",") if t.strip()]
        if body.set_tags is not None:
            cur_tags = [t.strip() for t in body.set_tags.split(",") if t.strip()]
        else:
            if body.add_tags:
                add = [t.strip() for t in body.add_tags.split(",") if t.strip()]
                cur_tags = list(dict.fromkeys(cur_tags + add))
            if body.remove_tags:
                rm = {t.strip() for t in body.remove_tags.split(",") if t.strip()}
                cur_tags = [t for t in cur_tags if t not in rm]
        g.tags = ",".join(cur_tags)
        affected += 1
    await s.commit()
    await acc_manager.reload_filters()
    if affected:
        await emit("group_changed", {"chat_ids": body.chat_ids, "action": "bulk_patch"})
    return {"ok": True, "affected": affected}


# ===== websocket =====
# websocket has its own auth (token via query); router-level Depends doesn't run for WS
ws_router = APIRouter()

@ws_router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket, token: str | None = None):
    if not token or not decode_token(token):
        await ws.close(code=4401)
        return
    await ws_manager.connect(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        await ws_manager.disconnect(ws)
    except Exception:
        await ws_manager.disconnect(ws)
