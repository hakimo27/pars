"""Единый центр сообщений — список тредов, история, отправка."""
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import and_, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from account_manager import manager as acc_manager
from auth import current_user
from database import get_session
from models import Account, AccountGroup, Group, Message

router = APIRouter(prefix="/inbox", dependencies=[Depends(current_user)])


class SendIn(BaseModel):
    text: str
    account_id: int | None = None
    reply_to_id: int | None = None


@router.get("/threads")
async def list_threads(
    s: Annotated[AsyncSession, Depends(get_session)],
    q: str | None = None,
    tag: str | None = None,
    account_id: int | None = None,
    only_unread: bool = False,
    limit: int = 200,
):
    """Группы, в которых сидит хотя бы один наш аккаунт + last_msg + unread_count."""
    # 1. набор chat_id с учётом фильтра по аккаунту
    if account_id:
        ag_rows = (await s.execute(
            select(AccountGroup.chat_id).where(AccountGroup.account_id == account_id)
        )).all()
    else:
        ag_rows = (await s.execute(select(AccountGroup.chat_id).distinct())).all()
    chat_ids = list({r[0] for r in ag_rows})
    if not chat_ids:
        return []

    grp_q = select(Group).where(Group.chat_id.in_(chat_ids))
    if q:
        like = f"%{q.lower()}%"
        grp_q = grp_q.where(func.lower(Group.title).like(like))
    if tag:
        grp_q = grp_q.where(Group.tags.like(f"%{tag}%"))
    groups = (await s.execute(grp_q)).scalars().all()

    out = []
    for g in groups:
        # last message preview
        last = (await s.execute(
            select(Message)
            .where(Message.chat_id == g.chat_id)
            .order_by(desc(Message.date))
            .limit(1)
        )).scalar_one_or_none()
        unread = (await s.execute(
            select(func.count(Message.id)).where(
                Message.chat_id == g.chat_id,
                Message.is_outgoing == False,  # noqa: E712
                Message.keyword.is_(None),
            )
        )).scalar() or 0
        # которые наши аккаунты в этой группе
        acc_ids = [r[0] for r in (await s.execute(
            select(AccountGroup.account_id).where(AccountGroup.chat_id == g.chat_id)
        )).all()]
        if only_unread and unread == 0:
            continue
        out.append({
            "chat_id": g.chat_id,
            "title": g.title,
            "username": g.username,
            "chat_type": g.chat_type,
            "tags": [t for t in (g.tags or "").split(",") if t.strip()],
            "muted": g.muted,
            "enabled": g.enabled,
            "account_ids": acc_ids,
            "message_count": g.message_count or 0,
            "unread_count": int(unread),
            "last_activity": g.last_activity.isoformat() if g.last_activity else None,
            "last_message": _msg_brief(last) if last else None,
        })
    out.sort(key=lambda x: (x["last_activity"] or ""), reverse=True)
    return out[:limit]


@router.get("/threads/{chat_id}/messages")
async def thread_messages(
    chat_id: int,
    s: Annotated[AsyncSession, Depends(get_session)],
    limit: int = 100,
    before_id: int | None = None,
    after_id: int | None = None,
    pull: bool = False,
    account_id: int | None = None,
):
    """История треда. Локальная по умолчанию; при pull=True — дотягиваем из Telethon."""
    if pull:
        svc = await acc_manager.first_service_for_chat(chat_id, prefer_account_id=account_id)
        if not svc:
            raise HTTPException(404, "no online account in this chat")
        try:
            history = await svc.fetch_history(chat_id, limit=limit, before_id=before_id)
        except Exception as e:
            raise HTTPException(502, f"fetch_history_failed:{e}")
        # обогатим: chat_title/username
        grp = await s.get(Group, chat_id)
        return {
            "chat_id": chat_id,
            "title": grp.title if grp else "",
            "username": grp.username if grp else None,
            "messages": list(reversed(history)),  # старые → новые
            "source": "telethon",
        }

    q = select(Message).where(Message.chat_id == chat_id)
    if before_id:
        q = q.where(Message.tg_message_id < before_id)
    if after_id:
        # инкрементальный поллинг: только новее заданного tg_message_id
        q = q.where(Message.tg_message_id > after_id)
        q = q.order_by(Message.date.asc()).limit(limit)
        rows = (await s.execute(q)).scalars().all()
        grp = await s.get(Group, chat_id)
        return {
            "chat_id": chat_id,
            "title": grp.title if grp else "",
            "username": grp.username if grp else None,
            "messages": [_msg_full(m) for m in rows],
            "source": "local",
        }
    q = q.order_by(desc(Message.date)).limit(limit)
    rows = (await s.execute(q)).scalars().all()
    grp = await s.get(Group, chat_id)
    return {
        "chat_id": chat_id,
        "title": grp.title if grp else "",
        "username": grp.username if grp else None,
        "messages": [_msg_full(m) for m in reversed(rows)],
        "source": "local",
    }


@router.post("/threads/{chat_id}/send")
async def send(chat_id: int, body: SendIn):
    text = (body.text or "").strip()
    if not text:
        raise HTTPException(400, "empty text")
    svc = await acc_manager.first_service_for_chat(chat_id, prefer_account_id=body.account_id)
    if not svc:
        raise HTTPException(404, "no online account in this chat")
    try:
        return await svc.send_message(chat_id, text, reply_to_id=body.reply_to_id)
    except RuntimeError as e:
        raise HTTPException(502, str(e))


@router.post("/threads/{chat_id}/send_album")
async def send_album(
    chat_id: int,
    files: list[UploadFile] = File(...),
    caption: str = Form(""),
    account_id: int | None = Form(None),
    reply_to_id: int | None = Form(None),
):
    """Альбом из нескольких файлов в одном сообщении (Telegram-альбом)."""
    import os as _os
    import shutil as _shutil
    import tempfile as _tempfile
    if not files:
        raise HTTPException(400, "no files")
    svc = await acc_manager.first_service_for_chat(chat_id, prefer_account_id=account_id)
    if not svc:
        raise HTTPException(404, "no online account in this chat")
    tmp_paths: list[str] = []
    try:
        for uf in files:
            suffix = ""
            if uf.filename and "." in uf.filename:
                suffix = "." + uf.filename.rsplit(".", 1)[-1].lower()
            fd, path = _tempfile.mkstemp(suffix=suffix)
            _os.close(fd)
            with open(path, "wb") as out:
                _shutil.copyfileobj(uf.file, out)
            tmp_paths.append(path)
        try:
            return await svc.send_media_album(
                chat_id, tmp_paths,
                caption=(caption or None),
                reply_to_id=reply_to_id,
            )
        except RuntimeError as e:
            raise HTTPException(502, str(e))
    finally:
        for path in tmp_paths:
            try: _os.unlink(path)
            except Exception: pass


@router.post("/threads/{chat_id}/send_media")
async def send_media(
    chat_id: int,
    file: UploadFile = File(...),
    caption: str = Form(""),
    account_id: int | None = Form(None),
    reply_to_id: int | None = Form(None),
    as_document: bool = Form(False),
):
    """Загружает файл (image/video/voice/document) и отправляет в чат через telethon."""
    import os as _os
    import shutil as _shutil
    import tempfile as _tempfile
    svc = await acc_manager.first_service_for_chat(chat_id, prefer_account_id=account_id)
    if not svc:
        raise HTTPException(404, "no online account in this chat")
    suffix = ""
    if file.filename and "." in file.filename:
        suffix = "." + file.filename.rsplit(".", 1)[-1].lower()
    fd, tmp_path = _tempfile.mkstemp(suffix=suffix)
    _os.close(fd)
    try:
        with open(tmp_path, "wb") as out:
            _shutil.copyfileobj(file.file, out)
        try:
            return await svc.send_media(
                chat_id, tmp_path,
                caption=(caption or None),
                reply_to_id=reply_to_id,
                force_document=bool(as_document),
            )
        except RuntimeError as e:
            raise HTTPException(502, str(e))
    finally:
        try: _os.unlink(tmp_path)
        except Exception: pass


@router.post("/threads/{chat_id}/read")
async def mark_read(chat_id: int):
    """Помечает все локальные сообщения как прочитанные через keyword='__read__'."""
    # mark_read локально: проще трюк — всем без keyword/non-outgoing проставим маркер
    # чтобы не плодить колонок, используем keyword='__read__'
    from sqlalchemy import update
    from database import AsyncSessionLocal
    async with AsyncSessionLocal() as s:
        await s.execute(
            update(Message)
            .where(
                Message.chat_id == chat_id,
                Message.is_outgoing == False,  # noqa: E712
                Message.keyword.is_(None),
            )
            .values(keyword="__read__")
        )
        await s.commit()
    return {"ok": True}


def _msg_brief(m: Message) -> dict:
    return {
        "tg_message_id": m.tg_message_id,
        "text": (m.text or "")[:160],
        "date": m.date.isoformat() if m.date else None,
        "is_outgoing": bool(m.is_outgoing),
        "sender_name": m.sender_name,
        "media_type": getattr(m, "media_type", None),
    }


def _msg_full(m: Message) -> dict:
    return {
        "id": m.id,
        "tg_message_id": m.tg_message_id,
        "account_id": m.account_id,
        "chat_id": m.chat_id,
        "sender_id": m.sender_id,
        "sender_name": m.sender_name,
        "text": m.text or "",
        "keyword": m.keyword if m.keyword and m.keyword != "__read__" else None,
        "link": m.link,
        "is_outgoing": bool(m.is_outgoing),
        "reply_to_id": m.reply_to_id,
        "media_type": getattr(m, "media_type", None),
        "date": m.date.isoformat() if m.date else None,
    }

# ====== avatars / media / profile ======
from pathlib import Path as _Path
from fastapi.responses import StreamingResponse, Response
import io as _io

AVATAR_CACHE_DIR = _Path(__file__).resolve().parent.parent / "data" / "avatars"
AVATAR_CACHE_DIR.mkdir(parents=True, exist_ok=True)
_AVATAR_TTL_SEC = 24 * 3600


def _avatar_cache_path(peer_id: int) -> _Path:
    return AVATAR_CACHE_DIR / f"{peer_id}.jpg"


def _avatar_negative_path(peer_id: int) -> _Path:
    return AVATAR_CACHE_DIR / f"{peer_id}.none"


@router.get("/avatars/{peer_id}")
async def get_avatar(peer_id: int, account_id: int | None = None):
    """Отдаёт jpeg-аватар. Использует кеш на диске; если нет — тянет через telethon."""
    import time as _time
    cache = _avatar_cache_path(peer_id)
    neg = _avatar_negative_path(peer_id)
    now = _time.time()
    if cache.exists() and (now - cache.stat().st_mtime) < _AVATAR_TTL_SEC:
        return Response(content=cache.read_bytes(), media_type="image/jpeg",
                        headers={"Cache-Control": "public, max-age=3600"})
    if neg.exists() and (now - neg.stat().st_mtime) < _AVATAR_TTL_SEC:
        raise HTTPException(404, "no avatar")

    svc = await acc_manager.first_service_for_chat(peer_id, prefer_account_id=account_id)
    if svc is None:
        # для DM/общих юзеров используем любой online аккаунт
        svc = next(iter(acc_manager._services.values()), None) if hasattr(acc_manager, "_services") else None
    if svc is None:
        raise HTTPException(404, "no online account")
    try:
        data = await svc.download_avatar(peer_id)
    except Exception as e:
        raise HTTPException(502, f"avatar_failed:{e}")
    if not data:
        try: neg.write_bytes(b"")
        except Exception: pass
        raise HTTPException(404, "no avatar")
    try: cache.write_bytes(data)
    except Exception: pass
    return Response(content=data, media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=3600"})


@router.get("/messages/{chat_id}/{tg_message_id}/media")
async def get_message_media(chat_id: int, tg_message_id: int, account_id: int | None = None):
    """Скачивает медиа конкретного сообщения (фото/видео/voice)."""
    svc = await acc_manager.first_service_for_chat(chat_id, prefer_account_id=account_id)
    if svc is None:
        raise HTTPException(404, "no online account in this chat")
    try:
        data, mime = await svc.download_message_media(chat_id, tg_message_id)
    except RuntimeError as e:
        raise HTTPException(502, str(e))
    if not data:
        raise HTTPException(404, "no media")
    return Response(content=data, media_type=mime or "application/octet-stream",
                    headers={"Cache-Control": "private, max-age=600"})


@router.get("/profile/{user_id}")
async def get_user_profile(user_id: int, account_id: int | None = None):
    """Полный профиль пользователя ТГ."""
    svc = None
    if account_id:
        svc = acc_manager.get(account_id)
    if svc is None and hasattr(acc_manager, "_services"):
        svc = next(iter(acc_manager._services.values()), None)
    if svc is None:
        raise HTTPException(404, "no online account")
    try:
        return await svc.fetch_user_profile(user_id)
    except RuntimeError as e:
        raise HTTPException(502, str(e))
