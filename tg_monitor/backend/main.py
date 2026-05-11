import logging
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address

from account_manager import manager as acc_manager
from api.auth_routes import router as auth_router
from api.balancer_routes import router as balancer_router
from api.list_routes import router as list_router
from api.discovery_routes import router as discovery_router
from api.pool_routes import router as pool_router
from api.inbox_routes import router as inbox_router
from api.lead_routes import router as lead_router
from api.proxy_routes import router as proxy_router
from api.warmup_routes import router as warmup_router
from api.routes import router as api_router, ws_router
from api.orchestrator_routes import router as orchestrator_router
from auth import seed_admin
from config import settings
from database import init_db
from redis_bus import bus
from websocket_service import manager as ws_manager


def configure_logging():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
        cache_logger_on_first_use=True,
    )


configure_logging()
log = structlog.get_logger("monitor")

limiter = Limiter(key_func=get_remote_address, default_limits=["300/minute"])


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    await seed_admin()
    await bus.connect()
    if bus.available:
        await bus.start_subscriber(ws_manager.on_redis_event)
    await acc_manager.start()
    # notify-бот: long polling для /start, /stop, /status
    try:
        from notifications import start_polling as _notify_start
        _notify_start()
    except Exception as e:
        log.warning("notify bot start failed", error=str(e))
    log.info("startup", admin_user=settings.admin_user, redis=bus.available)
    yield
    try:
        from notifications import stop_polling as _notify_stop
        await _notify_stop()
    except Exception:
        pass
    await acc_manager.stop()
    await bus.close()


app = FastAPI(title="TG Monitor", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def access_log(request: Request, call_next):
    response = await call_next(request)
    if not request.url.path.startswith("/health"):
        log.info("http", method=request.method, path=request.url.path, status=response.status_code, ip=request.client.host if request.client else None)
    return response


app.include_router(auth_router, prefix="/api")
app.include_router(api_router, prefix="/api")
app.include_router(proxy_router, prefix="/api")
app.include_router(inbox_router, prefix="/api")
app.include_router(balancer_router, prefix="/api")
app.include_router(pool_router, prefix="/api")
app.include_router(list_router, prefix="/api")
app.include_router(lead_router, prefix="/api")
app.include_router(warmup_router, prefix="/api")
app.include_router(discovery_router, prefix="/api")
app.include_router(orchestrator_router, prefix="/api")
app.include_router(ws_router, prefix="/api")


@app.get("/health")
async def health():
    redis_ok = False
    if bus.available and bus.client:
        try:
            await bus.client.ping()
            redis_ok = True
        except Exception:
            redis_ok = False
    return {
        "ok": True,
        "redis": redis_ok,
        "accounts": len(acc_manager.all()),
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=settings.http_port, reload=False)
