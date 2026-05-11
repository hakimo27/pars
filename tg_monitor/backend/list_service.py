"""ChatList: импорт и автоматическая сегментация по парсер-данным."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import ChatList, ChatListMember, Group

logger = logging.getLogger(__name__)

import os
_DEFAULT_PARSER_DATA = Path(__file__).parent.parent.parent / "data" / "groups_by_city.json"
PARSER_DATA = Path(os.environ.get("PARSER_DATA_PATH") or _DEFAULT_PARSER_DATA)


def parser_status() -> dict:
    """Сводка по файлу парсера: путь, размер, кол-во городов, mtime."""
    p = PARSER_DATA
    if not p.exists():
        return {"ok": False, "path": str(p), "error": "file not found"}
    try:
        import json as _json
        st = p.stat()
        data = _json.loads(p.read_text())
        cities = len(data) if isinstance(data, dict) else 0
        total_items = sum(len(v) for v in data.values() if isinstance(v, list)) if isinstance(data, dict) else 0
        from datetime import datetime as _dt
        return {
            "ok": True,
            "path": str(p),
            "size_bytes": st.st_size,
            "size_mb": round(st.st_size / 1024 / 1024, 2),
            "modified_at": _dt.fromtimestamp(st.st_mtime).isoformat(),
            "cities": cities,
            "total_items": total_items,
        }
    except Exception as e:
        return {"ok": False, "path": str(p), "error": f"parse error: {e}"}



async def autotag_existing_groups(s: AsyncSession) -> dict:
    """Прогнать NLP-классификатор по всем Group и заполнить недостающие region/city/category.

    Никаких внешних файлов: классификация только из title (+ tags). Если позже
    discovery подтянет about/recent — повторный вызов докрутит то, что было пусто.
    Существующие непустые поля не перезаписываются — ручная разметка приоритетнее.
    """
    import geo_classifier as gc
    rows = (await s.execute(select(Group))).scalars().all()
    updated = 0
    by_city: dict[str, int] = {}
    by_cat: dict[str, int] = {}
    for g in rows:
        if g.city and g.region and g.category:
            continue
        text = " ".join(filter(None, [g.title or "", g.tags or ""]))
        cls = gc.classify(title=g.title or "", about=text)
        changed = False
        if not g.city and cls.city:
            g.city = cls.city; by_city[cls.city] = by_city.get(cls.city, 0) + 1; changed = True
        if not g.region and cls.region:
            g.region = cls.region; changed = True
        if not g.category and cls.category:
            g.category = cls.category; by_cat[cls.category] = by_cat.get(cls.category, 0) + 1; changed = True
        if changed:
            updated += 1
    await s.commit()
    return {"ok": True, "updated": updated, "scanned": len(rows), "by_city": by_city, "by_category": by_cat}


# алиас для обратной совместимости со старым роутом
autotag_from_parser = autotag_existing_groups


def _normalize_text_to_usernames(text: str) -> list[str]:
    raw_items = [ln.strip() for ln in (text or "").split("\n") if ln.strip()]
    cleaned: list[str] = []
    seen: set[str] = set()
    for it in raw_items:
        u = it.lstrip("@")
        if "t.me/" in u:
            u = u.split("t.me/", 1)[1].split("?")[0].rstrip("/")
        u = u.strip()
        if u and u.lower() not in seen:
            cleaned.append(u)
            seen.add(u.lower())
    return cleaned


async def import_to_list(
    s: AsyncSession,
    list_id: int,
    text: str,
    dry_run: bool = False,
) -> dict:
    """Импорт списка username/ссылок в ChatList.

    Возвращает богатый dict со сравнением:
      total_input        — строк во входе
      total_unique       — после дедупа и нормализации
      already_in_list    — уже в этом списке
      existing_in_db     — есть в Group, ещё не в этом списке (подключатся к существующему чату)
      new_stubs          — нет в Group, будут созданы как stub (client_only=True)
      overlap            — список объектов {username, lists: [name, ...]} — где ещё этот чат лежит
      preview_existing   — детализация existing_in_db: [{username, title, chat_id, lists:[]}]
      preview_new        — список юзернеймов на создание

    При dry_run=True ни Group, ни ChatListMember не записываются — только сравнение.
    """
    cl = await s.get(ChatList, list_id)
    if not cl:
        return {"ok": False, "error": "list not found"}

    raw_lines = [ln for ln in (text or "").split("\n") if ln.strip()]
    cleaned = _normalize_text_to_usernames(text)

    if not cleaned:
        return {
            "ok": True, "dry_run": dry_run,
            "total_input": len(raw_lines), "total_unique": 0,
            "already_in_list": 0, "existing_in_db": 0, "new_stubs": 0,
            "overlap": [], "preview_existing": [], "preview_new": [],
        }

    # 1) что уже есть в Group
    rows = (await s.execute(
        select(Group).where(Group.username.in_(cleaned))
    )).scalars().all()
    existing: dict[str, Group] = {(g.username or "").lower(): g for g in rows}

    # 2) что уже в этом списке
    members_existing = set((await s.execute(
        select(ChatListMember.chat_id).where(ChatListMember.list_id == list_id)
    )).scalars().all())

    # 3) overlap: где ещё лежат эти chat_id (по другим спискам)
    chat_ids_existing = [g.chat_id for g in rows]
    overlap_map: dict[int, list[str]] = {}
    if chat_ids_existing:
        from sqlalchemy import and_
        other_members = (await s.execute(
            select(ChatListMember.chat_id, ChatList.id, ChatList.name)
            .join(ChatList, ChatList.id == ChatListMember.list_id)
            .where(and_(
                ChatListMember.chat_id.in_(chat_ids_existing),
                ChatListMember.list_id != list_id,
            ))
        )).all()
        for cid, lid, lname in other_members:
            overlap_map.setdefault(cid, []).append(lname)

    # 4) Подсчёты
    already_in_list = 0
    existing_in_db = 0  # есть в Group, ещё не в этом списке
    new_stubs_planned = 0
    preview_existing = []
    preview_new = []
    overlap = []

    for uname in cleaned:
        g = existing.get(uname.lower())
        if g is None:
            new_stubs_planned += 1
            preview_new.append(uname)
            continue
        in_other = overlap_map.get(g.chat_id, [])
        if g.chat_id in members_existing:
            already_in_list += 1
        else:
            existing_in_db += 1
            preview_existing.append({
                "username": g.username, "title": g.title, "chat_id": g.chat_id,
                "city": g.city, "category": g.category,
                "client_only": bool(g.client_only),
                "in_lists": in_other,
            })
        if in_other:
            overlap.append({"username": g.username, "lists": in_other})

    summary = {
        "ok": True, "dry_run": dry_run,
        "total_input": len(raw_lines),
        "total_unique": len(cleaned),
        "already_in_list": already_in_list,
        "existing_in_db": existing_in_db,
        "new_stubs": new_stubs_planned,
        "overlap": overlap,
        "preview_existing": preview_existing,
        "preview_new": preview_new,
    }
    if dry_run:
        return summary

    # === Реальная запись ===
    last_stub = (await s.execute(
        select(Group.chat_id).where(Group.chat_id > -10000).order_by(Group.chat_id.asc()).limit(1)
    )).scalar_one_or_none()
    next_stub = (last_stub or -1) - 1

    added = 0
    new_stubs = 0
    for uname in cleaned:
        g = existing.get(uname.lower())
        if g is None:
            g = Group(
                chat_id=next_stub, title=uname, username=uname,
                chat_type="supergroup", enabled=True,
                client_only=True,  # клиент добавил → не пушим в публичный crawl-план
            )
            s.add(g)
            await s.flush()
            existing[uname.lower()] = g
            next_stub -= 1
            new_stubs += 1
        if g.chat_id in members_existing:
            continue
        s.add(ChatListMember(list_id=list_id, chat_id=g.chat_id))
        members_existing.add(g.chat_id)
        added += 1
    await s.commit()
    summary["added"] = added
    summary["new_stubs_created"] = new_stubs
    return summary


async def list_stats(s: AsyncSession, list_id: int) -> dict:
    from sqlalchemy import func
    total = (await s.execute(
        select(func.count(ChatListMember.id)).where(ChatListMember.list_id == list_id)
    )).scalar_one()
    return {"members": total}
