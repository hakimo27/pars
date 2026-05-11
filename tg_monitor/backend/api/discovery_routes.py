"""Discovery API: seed-запросы, кандидаты, ручной запуск цикла, approve/reject."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

import discovery_engine as de
from auth import current_user
from database import get_session
from events import emit
from models import DiscoveryQuery, DiscoveryResult

router = APIRouter(prefix="/discovery", dependencies=[Depends(current_user)])


class QueryIn(BaseModel):
    term: str
    region: str | None = None
    city: str | None = None
    category: str | None = None
    enabled: bool = True


class QueryPatch(BaseModel):
    term: str | None = None
    region: str | None = None
    city: str | None = None
    category: str | None = None
    enabled: bool | None = None


class ApproveIn(BaseModel):
    list_id: int | None = None


class BulkResultIn(BaseModel):
    ids: list[int]
    action: str                 # approve|reject|delete
    list_id: int | None = None  # для action=approve


@router.get("/queries")
async def list_queries(s: Annotated[AsyncSession, Depends(get_session)]):
    rows = (await s.execute(select(DiscoveryQuery).order_by(DiscoveryQuery.id.desc()))).scalars().all()
    return [
        {
            "id": r.id, "term": r.term,
            "region": r.region, "city": r.city, "category": r.category,
            "enabled": r.enabled,
            "last_run_at": r.last_run_at.isoformat() if r.last_run_at else None,
            "last_found": r.last_found, "total_found": r.total_found,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.post("/queries")
async def create_query(body: QueryIn, s: Annotated[AsyncSession, Depends(get_session)]):
    if not body.term.strip():
        raise HTTPException(400, "term required")
    exists = (await s.execute(select(DiscoveryQuery).where(DiscoveryQuery.term == body.term))).scalar_one_or_none()
    if exists:
        raise HTTPException(409, "term already exists")
    q = DiscoveryQuery(**body.model_dump())
    s.add(q)
    await s.commit()
    await emit("discovery_query_changed", {"ids": [q.id], "action": "create"})
    return {"ok": True, "id": q.id}


@router.patch("/queries/{qid}")
async def patch_query(qid: int, body: QueryPatch, s: Annotated[AsyncSession, Depends(get_session)]):
    q = await s.get(DiscoveryQuery, qid)
    if not q:
        raise HTTPException(404)
    data = body.model_dump(exclude_unset=True)
    for k, v in data.items():
        setattr(q, k, v)
    await s.commit()
    await emit("discovery_query_changed", {"ids": [qid], "action": "patch"})
    return {"ok": True}


@router.delete("/queries/{qid}")
async def delete_query(qid: int, s: Annotated[AsyncSession, Depends(get_session)]):
    q = await s.get(DiscoveryQuery, qid)
    if not q:
        raise HTTPException(404)
    await s.delete(q)
    await s.commit()
    await emit("discovery_query_changed", {"ids": [qid], "action": "delete"})
    return {"ok": True}


@router.post("/queries/_seed")
async def seed_default(s: Annotated[AsyncSession, Depends(get_session)]):
    r = await de.seed_default_pack(s)
    if r.get("added"):
        await emit("discovery_query_changed", {"ids": None, "action": "seed", "added": r.get("added")})
    return r


@router.get("/results")
async def list_results(
    s: Annotated[AsyncSession, Depends(get_session)],
    status: str = Query("pending"),
    region: str | None = None,
    city: str | None = None,
    category: str | None = None,
    min_score: int | None = Query(None, ge=0, le=100),
    sort_by: str = Query("score", pattern="^(score|discovered_at|members_count|title)$"),
    sort_dir: str = Query("desc", pattern="^(asc|desc)$"),
    with_total: bool = False,
    limit: int = Query(200, le=500),
    offset: int = 0,
):
    conds = [DiscoveryResult.status == status]
    if region:   conds.append(DiscoveryResult.region == region)
    if city:     conds.append(DiscoveryResult.city == city)
    if category: conds.append(DiscoveryResult.category == category)
    if min_score is not None: conds.append(DiscoveryResult.score >= min_score)
    base = select(DiscoveryResult).where(and_(*conds))

    sort_col = {
        "score": DiscoveryResult.score,
        "discovered_at": DiscoveryResult.discovered_at,
        "members_count": DiscoveryResult.members_count,
        "title": DiscoveryResult.title,
    }[sort_by]
    sort_col = sort_col.desc() if sort_dir == "desc" else sort_col.asc()
    rows = (await s.execute(base.order_by(sort_col).limit(limit).offset(offset))).scalars().all()
    items = [
        {
            "id": r.id, "username": r.username, "title": r.title,
            "about": r.about, "chat_type": r.chat_type,
            "members_count": r.members_count,
            "region": r.region, "city": r.city, "category": r.category,
            "score": r.score, "status": r.status,
            "found_via": r.found_via,
            "discovered_at": r.discovered_at.isoformat() if r.discovered_at else None,
        }
        for r in rows
    ]
    if with_total:
        total = (await s.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
        return {"items": items, "total": int(total)}
    return items


@router.post("/results/bulk")
async def bulk_results(body: BulkResultIn, s: Annotated[AsyncSession, Depends(get_session)]):
    """Массовое action над DiscoveryResult: approve|reject|delete."""
    if body.action not in ("approve", "reject", "delete"):
        raise HTTPException(400, "action must be approve|reject|delete")
    if not body.ids:
        return {"ok": True, "affected": 0, "errors": []}
    affected = 0
    errors: list[dict] = []
    for rid in body.ids:
        try:
            if body.action == "approve":
                r = await de.approve_result(s, rid, target_list_id=body.list_id)
            elif body.action == "reject":
                r = await de.reject_result(s, rid)
            else:
                row = await s.get(DiscoveryResult, rid)
                if row:
                    await s.delete(row)
                    await s.commit()
                    r = {"ok": True}
                else:
                    r = {"ok": False, "error": "not found"}
            if r.get("ok"):
                affected += 1
            else:
                errors.append({"id": rid, "error": r.get("error", "fail")})
        except Exception as e:
            errors.append({"id": rid, "error": f"{type(e).__name__}: {e}"})
    if affected:
        await emit("discovery_result_changed", {"ids": body.ids[:1000], "action": body.action})
    return {"ok": True, "affected": affected, "errors": errors}


@router.post("/results/{rid}/approve")
async def approve(rid: int, body: ApproveIn, s: Annotated[AsyncSession, Depends(get_session)]):
    r = await de.approve_result(s, rid, target_list_id=body.list_id)
    if not r.get("ok"):
        raise HTTPException(404, r.get("error", "fail"))
    return r


@router.post("/results/{rid}/reject")
async def reject(rid: int, s: Annotated[AsyncSession, Depends(get_session)]):
    r = await de.reject_result(s, rid)
    if not r.get("ok"):
        raise HTTPException(404, r.get("error", "fail"))
    return r


@router.post("/run")
async def run_now(
    max_queries: int = 20, per_query_limit: int = 30,
):
    if de._running_flag:
        return {"ok": False, "error": "already running", "scanned": 0, "found": 0}
    async with de._running_lock:
        de._running_flag = True
        try:
            res = await de.run_cycle(max_queries=max_queries, per_query_limit=per_query_limit)
            from database import AsyncSessionLocal
            async with AsyncSessionLocal() as s:
                await de._save_last_run(s, res)
            return res
        finally:
            de._running_flag = False


@router.get("/stats")
async def get_stats(s: Annotated[AsyncSession, Depends(get_session)]):
    return await de.stats(s)

class SettingsIn(BaseModel):
    max_queries_per_tick: int | None = None
    per_query_limit: int | None = None
    min_delay: float | None = None
    max_delay: float | None = None
    active_hour_from: int | None = None
    active_hour_to: int | None = None
    auto_approve_score: int | None = None


class GeoPackIn(BaseModel):
    cities: list[str] | None = None
    regions: list[str] | None = None
    categories: list[str] | None = None
    dry_run: bool = False


@router.get("/settings")
async def get_settings(s: Annotated[AsyncSession, Depends(get_session)]):
    return await de.get_settings(s)


@router.put("/settings")
async def put_settings(body: SettingsIn, s: Annotated[AsyncSession, Depends(get_session)]):
    data = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    return await de.save_settings(s, data)


@router.get("/status")
async def get_status(s: Annotated[AsyncSession, Depends(get_session)]):
    return await de.status_snapshot(s)


@router.post("/queries/_generate_geo")
async def generate_geo(body: GeoPackIn, s: Annotated[AsyncSession, Depends(get_session)]):
    r = await de.generate_geo_pack(
        s, cities=body.cities, regions=body.regions,
        categories=body.categories, dry_run=body.dry_run,
    )
    if not body.dry_run and r.get("added"):
        await emit("discovery_query_changed", {"ids": None, "action": "geo_pack", "added": r.get("added")})
    return r


@router.get("/catalog")
async def get_catalog():
    """Справочник для UI — регионы, города, категории для выбора."""
    import geo_classifier as gc
    regions: dict[str, list[str]] = {}
    for city, region in gc.CITY_TO_REGION.items():
        regions.setdefault(region, []).append(city)
    return {
        "regions": [{"name": r, "cities": sorted(c)} for r, c in sorted(regions.items())],
        "all_cities": sorted(gc.CITY_TO_REGION.keys()),
        "categories": [name for name, _ in de.SEED_CATEGORY_TERMS],
    }
