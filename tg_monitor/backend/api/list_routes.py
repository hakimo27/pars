"""ChatList API: CRUD, импорт текстом, фильтр по region/city/category."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import and_, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth import current_user
from database import get_session
from events import emit
import shutil
import tempfile
from pathlib import Path
from fastapi import UploadFile, File

from list_service import autotag_from_parser, import_to_list, list_stats, parser_status, PARSER_DATA
from models import ChatList, ChatListMember, Group

router = APIRouter(prefix="/lists", dependencies=[Depends(current_user)])


class ListIn(BaseModel):
    name: str
    description: str | None = None
    is_public: bool = False


class ListPatch(BaseModel):
    name: str | None = None
    description: str | None = None
    is_public: bool | None = None


class ListImportIn(BaseModel):
    text: str
    dry_run: bool = False


class MembersIn(BaseModel):
    chat_ids: list[int]


@router.get("")
async def list_lists(s: Annotated[AsyncSession, Depends(get_session)]):
    rows = (await s.execute(select(ChatList).order_by(ChatList.id.desc()))).scalars().all()
    out = []
    for r in rows:
        st = await list_stats(s, r.id)
        out.append({
            "id": r.id, "name": r.name, "description": r.description,
            "tenant_id": r.tenant_id, "is_public": r.is_public,
            "members": st["members"],
            "created_at": r.created_at.isoformat() if r.created_at else None,
        })
    return out


@router.post("")
async def create_list(body: ListIn, s: Annotated[AsyncSession, Depends(get_session)]):
    cl = ChatList(name=body.name.strip(), description=body.description, is_public=body.is_public)
    s.add(cl)
    await s.commit()
    await emit("list_changed", {"list_ids": [cl.id], "action": "create"})
    return {"id": cl.id, "name": cl.name}


@router.patch("/{list_id}")
async def patch_list(list_id: int, body: ListPatch, s: Annotated[AsyncSession, Depends(get_session)]):
    cl = await s.get(ChatList, list_id)
    if not cl:
        raise HTTPException(404, "list not found")
    if body.name is not None: cl.name = body.name
    if body.description is not None: cl.description = body.description
    if body.is_public is not None: cl.is_public = body.is_public
    await s.commit()
    await emit("list_changed", {"list_ids": [list_id], "action": "patch"})
    return {"ok": True}


@router.delete("/{list_id}")
async def delete_list(list_id: int, s: Annotated[AsyncSession, Depends(get_session)]):
    await s.execute(delete(ChatListMember).where(ChatListMember.list_id == list_id))
    await s.execute(delete(ChatList).where(ChatList.id == list_id))
    await s.commit()
    await emit("list_changed", {"list_ids": [list_id], "action": "delete"})
    return {"ok": True}


class ListsBulkDelete(BaseModel):
    ids: list[int]


@router.delete("/bulk/_delete")
async def lists_bulk_delete(body: ListsBulkDelete, s: Annotated[AsyncSession, Depends(get_session)]):
    if not body.ids:
        return {"ok": True, "affected": 0}
    await s.execute(delete(ChatListMember).where(ChatListMember.list_id.in_(body.ids)))
    r = await s.execute(delete(ChatList).where(ChatList.id.in_(body.ids)))
    await s.commit()
    affected = r.rowcount or 0
    if affected:
        await emit("list_changed", {"list_ids": body.ids, "action": "bulk_delete"})
    return {"ok": True, "affected": affected}


@router.post("/{list_id}/import")
async def list_import(list_id: int, body: ListImportIn, s: Annotated[AsyncSession, Depends(get_session)]):
    result = await import_to_list(s, list_id, body.text, dry_run=body.dry_run)
    if not result.get("ok"):
        raise HTTPException(400, result.get("error", "import failed"))
    if not body.dry_run:
        await emit("list_member_changed", {
            "list_id": list_id,
            "added": result.get("added", 0),
            "new_stubs": result.get("new_stubs", 0),
        })
    return result


@router.get("/{list_id}/groups")
async def list_groups(
    list_id: int,
    s: Annotated[AsyncSession, Depends(get_session)],
    region: str | None = None,
    city: str | None = None,
    category: str | None = None,
    q: str | None = None,
    limit: int = 1000,
):
    chat_ids = (await s.execute(
        select(ChatListMember.chat_id).where(ChatListMember.list_id == list_id)
    )).scalars().all()
    if not chat_ids:
        return []
    stmt = select(Group).where(Group.chat_id.in_(chat_ids))
    if region: stmt = stmt.where(Group.region == region)
    if city: stmt = stmt.where(Group.city == city)
    if category: stmt = stmt.where(Group.category == category)
    if q: stmt = stmt.where(Group.title.ilike(f"%{q}%"))
    stmt = stmt.order_by(Group.title.asc()).limit(limit)
    rows = (await s.execute(stmt)).scalars().all()
    return [{
        "chat_id": g.chat_id, "title": g.title, "username": g.username,
        "chat_type": g.chat_type, "city": g.city, "region": g.region,
        "category": g.category, "client_only": g.client_only,
        "tags": [t for t in (g.tags or "").split(",") if t],
    } for g in rows]


@router.post("/{list_id}/members")
async def add_members(list_id: int, body: MembersIn, s: Annotated[AsyncSession, Depends(get_session)]):
    existing = set((await s.execute(
        select(ChatListMember.chat_id).where(
            ChatListMember.list_id == list_id,
            ChatListMember.chat_id.in_(body.chat_ids),
        )
    )).scalars().all())
    added = 0
    for cid in body.chat_ids:
        if cid in existing: continue
        s.add(ChatListMember(list_id=list_id, chat_id=cid))
        added += 1
    await s.commit()
    if added:
        await emit("list_member_changed", {"list_id": list_id, "added": added})
    return {"added": added}


@router.delete("/{list_id}/members")
async def remove_members(list_id: int, body: MembersIn, s: Annotated[AsyncSession, Depends(get_session)]):
    r = await s.execute(delete(ChatListMember).where(
        ChatListMember.list_id == list_id,
        ChatListMember.chat_id.in_(body.chat_ids),
    ))
    await s.commit()
    removed = r.rowcount or 0
    if removed:
        await emit("list_member_changed", {"list_id": list_id, "removed": removed})
    return {"ok": True}


@router.post("/_autotag")
async def run_autotag(s: Annotated[AsyncSession, Depends(get_session)]):
    """Подтянуть city/category из data/groups_by_city.json для всей БД."""
    r = await autotag_from_parser(s)
    if r.get("matched"):
        await emit("group_changed", {"chat_ids": None, "action": "autotag", "matched": r.get("matched")})
    return r


@router.get("/_facets")
async def facets(s: Annotated[AsyncSession, Depends(get_session)]):
    """Уникальные значения region/city/category — для фильтров на UI."""
    cities = (await s.execute(select(Group.city, func.count(Group.chat_id))
              .where(Group.city.is_not(None)).group_by(Group.city).order_by(func.count(Group.chat_id).desc()))).all()
    regions = (await s.execute(select(Group.region, func.count(Group.chat_id))
               .where(Group.region.is_not(None)).group_by(Group.region))).all()
    categories = (await s.execute(select(Group.category, func.count(Group.chat_id))
                  .where(Group.category.is_not(None)).group_by(Group.category))).all()
    return {
        "cities": [{"value": c, "count": n} for c, n in cities],
        "regions": [{"value": r, "count": n} for r, n in regions],
        "categories": [{"value": c, "count": n} for c, n in categories],
    }

@router.get("/parser/status")
async def get_parser_status():
    return parser_status()


@router.post("/parser/upload")
async def upload_parser(file: UploadFile = File(...)):
    if not file.filename.endswith(".json"):
        raise HTTPException(400, "expected .json")
    PARSER_DATA.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(delete=False, suffix=".json") as tmp:
        shutil.copyfileobj(file.file, tmp)
        tmp_path = Path(tmp.name)
    # валидируем что это json-объект city → list
    try:
        import json as _json
        data = _json.loads(tmp_path.read_text())
        if not isinstance(data, dict):
            raise ValueError("expected JSON object {city: [...]}")
        shutil.move(str(tmp_path), str(PARSER_DATA))
    except Exception as e:
        try: tmp_path.unlink()
        except Exception: pass
        raise HTTPException(400, f"invalid json: {e}")
    return parser_status()
