"""API балансировщика нагрузки."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel

import balancer
from auth import current_user

router = APIRouter(prefix="/balancer", dependencies=[Depends(current_user)])


class ApplyIn(BaseModel):
    min_delay: int = 45
    max_delay: int = 90
    max_per_account: int = 30
    mode: str = "burst"
    use_reserves: bool = True


@router.get("/plan")
async def plan(only_online: bool = True, max_actions: int = 200, mode: str = "burst", use_reserves: bool = True):
    return await balancer.compute_plan(
        only_online=only_online, max_actions=max_actions,
        mode=mode, use_reserves=use_reserves,
    )


@router.post("/apply")
async def apply(body: ApplyIn):
    return await balancer.apply_plan(
        min_delay=body.min_delay,
        max_delay=body.max_delay,
        max_per_account=body.max_per_account,
        mode=body.mode,
        use_reserves=body.use_reserves,
    )


@router.get("/stats")
async def stats():
    plan_data = await balancer.compute_plan(only_online=False, max_actions=0)
    slots = plan_data["slots"]
    return {
        "accounts_total": len(slots),
        "accounts_online": sum(1 for s in slots if s["online"]),
        "capacity_total": sum(s["max_groups"] for s in slots),
        "capacity_used": sum(s["current"] for s in slots),
        "capacity_free": sum(s["capacity"] for s in slots),
        "unassigned_groups": plan_data["unassigned_groups"],
    }
