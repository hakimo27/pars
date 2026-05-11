"""Проверка прокси: alive | tg_blocked | dead | timeout.

alive       — прокси отвечает И через него работает Telegram DC
tg_blocked  — прокси отвечает (можно ходить в обычный интернет), но Telegram заблокирован
dead        — прокси вообще не отвечает на SOCKS5/HTTP/MTProto
timeout     — TCP-коннект к прокси не успел за таймаут
"""
import asyncio
import logging
import time

from telethon import TelegramClient
from telethon.sessions import MemorySession

from config import settings
from proxy_util import parse_proxy_for_telethon

logger = logging.getLogger(__name__)

# для проверки что SOCKS/HTTP-прокси «живой» — пробуем безобидный публичный сервер
PROBE_HOST = ("google.com", 443)


def _is_mtproto_tuple(proxy_tuple) -> bool:
    """MTProto: (host, port, secret) — 3 элемента, str/int/str.
    SOCKS/HTTP: (socks_type, host, port, rdns, user, pass) — 6 элементов.
    """
    return isinstance(proxy_tuple, tuple) and len(proxy_tuple) == 3 and isinstance(proxy_tuple[2], str)


async def _try_through_proxy(proxy_tuple, host: str, port: int, timeout: float) -> bool:
    """Только для SOCKS/HTTP. Открыть TCP через прокси к host:port."""
    if _is_mtproto_tuple(proxy_tuple):
        return False
    try:
        from python_socks.async_.asyncio import Proxy as PySProxy
    except Exception as e:
        logger.warning("python-socks not available: %s", e)
        return False
    socks_type, p_host, p_port, _, p_user, p_pass = proxy_tuple
    scheme = {2: "socks5", 1: "socks4", 3: "http"}.get(socks_type, "socks5")
    auth = f"{p_user}:{p_pass}@" if (p_user and p_pass) else ""
    is_v6 = ":" in p_host
    h = f"[{p_host}]" if is_v6 else p_host
    proxy = PySProxy.from_url(f"{scheme}://{auth}{h}:{p_port}")
    try:
        sock = await asyncio.wait_for(proxy.connect(host, port), timeout=timeout)
        try:
            sock.close()
        except Exception:
            pass
        return True
    except Exception:
        return False


async def check_proxy(url: str, timeout: float = 12.0) -> tuple[str, int | None]:
    """Возвращает (status, latency_ms)."""
    if not url:
        return "dead", None
    try:
        proxy_tuple, conn_cls = parse_proxy_for_telethon(url)
    except Exception:
        return "dead", None
    if proxy_tuple is None:
        return "dead", None
    if not settings.tg_api_id or not settings.tg_api_hash:
        return "dead", None

    is_mtp = _is_mtproto_tuple(proxy_tuple)
    proxy_host = proxy_tuple[0] if is_mtp else proxy_tuple[1]
    proxy_port = proxy_tuple[1] if is_mtp else proxy_tuple[2]

    # 1. Telethon connect через прокси — главный тест
    client = TelegramClient(
        MemorySession(),
        settings.tg_api_id, settings.tg_api_hash,
        connection=conn_cls, proxy=proxy_tuple,
        connection_retries=1, retry_delay=1, timeout=int(timeout),
    )
    t0 = time.monotonic()
    try:
        await asyncio.wait_for(client.connect(), timeout=timeout + 2)
        latency = int((time.monotonic() - t0) * 1000)
        return "alive", latency
    except (asyncio.TimeoutError, asyncio.CancelledError):
        await _safe_disconnect(client)
        if not await _quick_tcp_alive(proxy_host, proxy_port, 5):
            return "timeout", None
        # Прокси сам отвечает по TCP. Для SOCKS пробуем публичный хост — отличаем
        # tg_blocked от просто медленного прокси. Для MTProto такого теста нет
        # (он завязан на Telegram-протокол целиком), поэтому помечаем dead.
        if is_mtp:
            return "dead", None
        ok = await _try_through_proxy(proxy_tuple, *PROBE_HOST, timeout=8)
        return ("tg_blocked" if ok else "timeout"), None
    except Exception as e:
        logger.debug("check_proxy connect error: %s: %s", type(e).__name__, e)
        await _safe_disconnect(client)
        if not await _quick_tcp_alive(proxy_host, proxy_port, 5):
            return "dead", None
        if is_mtp:
            return "dead", None
        ok = await _try_through_proxy(proxy_tuple, *PROBE_HOST, timeout=8)
        return ("tg_blocked" if ok else "dead"), None
    finally:
        await _safe_disconnect(client)


async def _safe_disconnect(client) -> None:
    try:
        await client.disconnect()
    except Exception:
        pass


async def _quick_tcp_alive(host: str, port: int, timeout: float) -> bool:
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=timeout)
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass
        return True
    except Exception:
        return False
