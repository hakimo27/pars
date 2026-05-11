"""Orchestrator settings — один JSON-blob в Setting под ключом 'orchestrator.config'.

Все toggles и параметры собраны здесь. UI/API читают/пишут через
get_settings/save_settings, чтобы валидация и дефолты были в одном месте.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import Setting

_KEY = "orchestrator.config"


# Дефолтные значения. Любая правка здесь автоматически появляется в API
# /orchestrator/settings без миграций.
DEFAULTS: dict[str, Any] = {
    # ---- Главные выключатели ----
    "auto_failover_enabled": True,
    "auto_join_enabled": True,
    "auto_promote_enabled": True,
    "auto_demote_on_ban_enabled": True,
    "discovery_autopilot_enabled": True,
    "warmup_isolation_enabled": True,

    # ---- Coverage policy ----
    "target_coverage_pct": 70,        # 60..80, доля от max_groups
    "redundancy_factor": 2,           # сколько crawlers покрывают каждую группу
    "min_redundancy": 1,              # критический минимум — ниже него тревога
    "coverage_tick_interval_min": 15, # как часто пересчитывать план

    # ---- Reserve activation ----
    "reserve_activate_threshold": 0.6,  # healthy/total < это → активируем reserves
    "reserve_pool_size_pct": 20,        # 20% роя держим в резерве

    # ---- Discovery paced ----
    "discovery_sessions_per_day": 6,
    "discovery_queries_per_session": 4,
    "discovery_session_min_gap_min": 90,
    "discovery_session_max_gap_min": 240,
    "discovery_active_hour_from": 9,
    "discovery_active_hour_to": 22,
    "discovery_rotation": "round_robin",  # round_robin | least_floodwait | least_load

    # Эти часы — единое окно для ВСЕХ боевых тиков (joins / coverage apply / discovery).
    # Совпадают с warmup `active_hours_start/end` чтобы между ними не было «дырок»,
    # когда warmup уже спит, а joins ещё работают (или наоборот).
    "respect_active_hours_for_joins": True,
    "respect_active_hours_for_coverage": True,

    # Post-warmup cooldown — сколько минут после окончания warmup не отдавать
    # аккаунт в боевую нагрузку. Реализовано через продление warmup_until.
    "post_warmup_cooldown_min": 60,

    # ---- Failover ----
    "failover_grace_sec": 120,
    "failover_max_concurrent": 5,
    "failover_anti_flap_min": 10,         # не reassign того же aid чаще чем раз в 10 мин

    # ---- Human-paced joins ----
    "join_session_size_min": 3,
    "join_session_size_max": 8,
    "join_session_break_min": 15,
    "join_session_break_max": 45,
    "join_daily_cap_pct": 80,             # не больше 80% от daily_quota за день
    "join_min_delay_sec": 6,              # внутри пачки между joins
    "join_max_delay_sec": 18,
}


# Валидация: ключ → (тип, диапазон). Любое нарушение → HTTP 400.
_VALIDATORS: dict[str, tuple[type, tuple]] = {
    "target_coverage_pct":          (int,   (1, 100)),
    "redundancy_factor":            (int,   (1, 20)),
    "min_redundancy":               (int,   (0, 20)),
    "coverage_tick_interval_min":   (int,   (1, 1440)),
    "reserve_activate_threshold":   (float, (0.0, 1.0)),
    "reserve_pool_size_pct":        (int,   (0, 100)),
    "discovery_sessions_per_day":   (int,   (1, 96)),
    "discovery_queries_per_session":(int,   (1, 200)),
    "discovery_session_min_gap_min":(int,   (1, 1440)),
    "discovery_session_max_gap_min":(int,   (1, 1440)),
    "discovery_active_hour_from":   (int,   (0, 23)),
    "discovery_active_hour_to":     (int,   (1, 24)),
    "failover_grace_sec":           (int,   (10, 86400)),
    "failover_max_concurrent":      (int,   (1, 1000)),
    "failover_anti_flap_min":       (int,   (0, 1440)),
    "join_session_size_min":        (int,   (1, 100)),
    "join_session_size_max":        (int,   (1, 1000)),
    "join_session_break_min":       (int,   (0, 1440)),
    "join_session_break_max":       (int,   (0, 1440)),
    "join_daily_cap_pct":           (int,   (1, 100)),
    "join_min_delay_sec":           (int,   (1, 600)),
    "join_max_delay_sec":           (int,   (1, 600)),
    "post_warmup_cooldown_min":     (int,   (0, 1440)),
}


async def get_settings(s: AsyncSession) -> dict[str, Any]:
    row = await s.get(Setting, _KEY)
    cfg = dict(DEFAULTS)
    if row and row.value:
        try:
            cfg.update(json.loads(row.value))
        except Exception:
            pass
    # подстраховка от обрезанного JSON (новый default появился, в БД старый набор)
    for k, v in DEFAULTS.items():
        cfg.setdefault(k, v)
    return cfg


def in_active_hours(cfg: dict[str, Any], now: datetime | None = None) -> bool:
    """Возвращает True если текущий UTC-час попадает в активное окно
    (то же окно что у warmup и discovery — единое для всего боевого парка).
    Используется gating-ом join_session_worker и coverage_tick.apply.
    """
    now = now or datetime.utcnow()
    h_from = int(cfg.get("discovery_active_hour_from", 9))
    h_to = int(cfg.get("discovery_active_hour_to", 22))
    return h_from <= now.hour < h_to


async def save_settings(s: AsyncSession, partial: dict[str, Any]) -> dict[str, Any]:
    cur = await get_settings(s)
    for k, v in partial.items():
        if k not in DEFAULTS:
            continue
        if k in _VALIDATORS:
            typ, (lo, hi) = _VALIDATORS[k]
            try:
                v = typ(v)
            except Exception as e:
                raise ValueError(f"{k}: expected {typ.__name__}, got {type(v).__name__}") from e
            if not (lo <= v <= hi):
                raise ValueError(f"{k}: out of range [{lo}, {hi}]")
        else:
            # bool toggles
            if isinstance(DEFAULTS[k], bool):
                v = bool(v)
        cur[k] = v
    # дополнительная sanity: min_gap <= max_gap, size_min <= size_max
    if cur["discovery_session_min_gap_min"] > cur["discovery_session_max_gap_min"]:
        raise ValueError("discovery_session_min_gap_min must be <= max")
    if cur["join_session_size_min"] > cur["join_session_size_max"]:
        raise ValueError("join_session_size_min must be <= max")
    if cur["join_session_break_min"] > cur["join_session_break_max"]:
        raise ValueError("join_session_break_min must be <= max")
    if cur["join_min_delay_sec"] > cur["join_max_delay_sec"]:
        raise ValueError("join_min_delay_sec must be <= max")
    if cur["min_redundancy"] > cur["redundancy_factor"]:
        raise ValueError("min_redundancy must be <= redundancy_factor")

    row = await s.get(Setting, _KEY)
    payload = json.dumps(cur)
    if row:
        row.value = payload
    else:
        s.add(Setting(key=_KEY, value=payload))
    await s.commit()
    return cur
