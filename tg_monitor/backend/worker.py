"""ARQ worker для фоновых задач (CSV-экспорты, периодические клинеры, рассылки).

Запуск отдельным процессом:
    .venv/bin/arq worker.WorkerSettings

Telethon-клиенты НЕ переносятся в воркер — они живут в FastAPI-процессе,
чтобы держать постоянные WS к Telegram. Воркер для тяжёлых разовых операций.
"""
import logging
from datetime import datetime, timedelta

import structlog
from arq.connections import RedisSettings
from arq.cron import cron
from sqlalchemy import delete, select

from config import settings
from database import AsyncSessionLocal
from models import Message, Proxy
from proxy_health import check_proxy

log = structlog.get_logger("worker")


async def cleanup_old_messages(ctx, days: int = 30) -> int:
    """Удалить сообщения без keyword старше N дней. Лиды (с keyword) — сохраняем."""
    cutoff = datetime.utcnow() - timedelta(days=days)
    async with AsyncSessionLocal() as s:
        r = await s.execute(
            delete(Message).where(Message.date < cutoff, Message.keyword.is_(None))
        )
        await s.commit()
        n = r.rowcount or 0
    log.info("cleanup_old_messages", deleted=n, days=days)
    return n


async def export_leads_to_csv(ctx, hours: int = 24) -> str:
    """Возвращает CSV-строку с лидами за последние N часов (для on-demand экспортов из UI)."""
    import csv, io
    cutoff = datetime.utcnow() - timedelta(hours=hours)
    async with AsyncSessionLocal() as s:
        rows = (await s.execute(
            select(Message).where(Message.keyword.is_not(None), Message.date >= cutoff).order_by(Message.date.desc())
        )).scalars().all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["date", "account_id", "chat_title", "chat_username", "sender_name", "keyword", "text", "link"])
    for m in rows:
        w.writerow([m.date.isoformat() if m.date else "", m.account_id or "",
                    m.chat_title or "", m.chat_username or "", m.sender_name or "",
                    m.keyword or "", (m.text or "").replace("\n", " "), m.link or ""])
    log.info("export_leads_to_csv", rows=len(rows), hours=hours)
    return buf.getvalue()


async def startup(ctx):
    log.info("arq worker started")


async def shutdown(ctx):
    log.info("arq worker stopped")


async def recheck_all_proxies(ctx) -> dict:
    """Перепроверить все прокси через Telethon connect + probe-host."""
    async with AsyncSessionLocal() as s:
        rows = (await s.execute(select(Proxy))).scalars().all()
    ok = bad = 0
    for p in rows:
        try:
            status, latency = await check_proxy(p.url, timeout=10)
        except Exception:
            status, latency = "dead", None
        async with AsyncSessionLocal() as s:
            row = await s.get(Proxy, p.id)
            if row:
                row.status = status
                row.last_latency_ms = latency
                row.last_check = datetime.utcnow()
                await s.commit()
        if status == "alive":
            ok += 1
        else:
            bad += 1
    log.info("recheck_all_proxies", total=len(rows), alive=ok, other=bad)
    return {"total": len(rows), "alive": ok, "other": bad}


async def balancer_tick(ctx) -> dict:
    """Тик балансировщика: вычисляет план и кладёт в Redis для UI/уведомлений.
    apply делает админ вручную через UI — авто-вступления через cron не запускаем
    из соображений безопасности (чтобы flood/ban не накопить молча)."""
    import balancer
    from redis_bus import bus
    plan = await balancer.compute_plan(only_online=True, max_actions=500)
    summary = {
        "generated_at": plan["generated_at"],
        "unassigned_groups": plan["unassigned_groups"],
        "actions_pending": len(plan["actions"]),
        "slots": plan["slots"],
    }
    await bus.set_json("tg:balancer_plan", summary, ttl=86400)
    log.info("balancer_tick", **{k: v for k, v in summary.items() if k != "slots"})
    return summary



async def discovery_tick(ctx) -> dict:
    """Тик discovery: один цикл поиска через crawler-аккаунт.

    Запускается раз в час; за один цикл обрабатывает до 20 наименее свежих seed-запросов
    с короткими паузами между ними. Кандидаты сохраняются в discovery_results со
    статусом pending — администратор approve-ит/rejection-ит вручную через UI."""
    import discovery_engine
    res = await discovery_engine.run_cycle(max_queries=20, per_query_limit=30)
    log.info("discovery_tick", **{k: v for k, v in res.items() if k != "slots"})
    return res


async def warmup_tick(ctx) -> dict:
    """Тик warmup: одна партия due-сессий прогрева."""
    import warmup_engine
    res = await warmup_engine.warmup_tick()
    log.info("warmup_tick", **{k: v for k, v in res.items() if k not in ("slots",)})
    return res


# ===== Orchestrator cron jobs =====

async def coverage_tick(ctx) -> dict:
    """Пересчёт покрытия групп crawler-ботами + paced-постановка joins."""
    from orchestrator.coverage import coverage_tick as _tick
    res = await _tick()
    log.info("orchestrator.coverage_tick", **{k: v for k, v in res.items() if k != "applied"})
    return res


async def join_session_worker(ctx) -> dict:
    """Worker очереди joins: каждые ~5 мин по аккаунту достаёт пачку и стартует start_auto_join."""
    from orchestrator.scheduler import join_session_worker as _w
    return await _w()


async def discovery_session_scheduler(ctx) -> dict:
    """Раскладывает discovery-сессии равномерно по active-окну дня."""
    from orchestrator.scheduler import discovery_session_scheduler as _s
    return await _s()


async def failover_scan(ctx) -> dict:
    """Сканер degraded-аккаунтов → reassign после grace."""
    from orchestrator.failover import failover_scan as _s
    return await _s()


async def audit_reserves(ctx) -> dict:
    """Контроль доли healthy-crawlers; при недоборе — старт fast_7d у резерва."""
    from orchestrator.fleet import audit_reserves as _a
    return await _a()


class WorkerSettings:
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    on_startup = startup
    on_shutdown = shutdown
    functions = [
        cleanup_old_messages, export_leads_to_csv, recheck_all_proxies,
        balancer_tick, discovery_tick, warmup_tick,
        coverage_tick, join_session_worker, discovery_session_scheduler,
        failover_scan, audit_reserves,
    ]
    cron_jobs = [
        cron(recheck_all_proxies, minute={0, 10, 20, 30, 40, 50}),
        cron(balancer_tick, minute={5, 35}),
        cron(cleanup_old_messages, hour=3, minute=0),
        # legacy hourly discovery_tick — оставляем выключенным; работа ушла в paced scheduler
        cron(warmup_tick, minute={0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55}),
        # ---- Orchestrator ----
        cron(coverage_tick, minute={2, 17, 32, 47}),                       # каждые 15 мин
        cron(join_session_worker, minute={3, 8, 13, 18, 23, 28, 33, 38, 43, 48, 53, 58}),  # каждые 5 мин
        cron(discovery_session_scheduler, minute={4, 9, 14, 19, 24, 29, 34, 39, 44, 49, 54, 59}),
        cron(failover_scan, minute={1, 6, 11, 16, 21, 26, 31, 36, 41, 46, 51, 56}),       # ~ раз в 5 мин
        cron(audit_reserves, minute={7, 27, 47}),                          # 3 раза в час
    ]
