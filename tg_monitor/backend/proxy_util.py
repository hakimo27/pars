"""Парсинг proxy-строки в формат для Telethon."""
from urllib.parse import urlparse, parse_qs

import socks

from telethon.network import ConnectionTcpAbridged, ConnectionTcpMTProxyAbridged


def parse_proxy(proxy_str: str | None):
    """Только proxy-tuple — для обратной совместимости.

    Поддерживаются:
      socks5://[user:pass@]host:port
      socks4://host:port
      http://[user:pass@]host:port
      mtproxy://host:port?secret=HEX
      tg://proxy?server=HOST&port=PORT&secret=HEX  (Telegram share-link)
      https://t.me/proxy?server=HOST&port=PORT&secret=HEX

    Возвращает tuple для TelegramClient(proxy=...) или None.

    ВАЖНО: для MTProto нужно ещё подменить connection-класс — используй
    `parse_proxy_for_telethon()` который возвращает (proxy_tuple, connection_cls).
    """
    proxy, _ = parse_proxy_for_telethon(proxy_str)
    return proxy


def parse_proxy_for_telethon(proxy_str: str | None):
    """Возвращает (proxy_tuple, connection_cls) для TelegramClient.

    Если прокси MTProto — `connection_cls = ConnectionTcpMTProxyAbridged`.
    Иначе (SOCKS/HTTP/None) — `ConnectionTcpAbridged`.
    """
    if not proxy_str:
        return None, ConnectionTcpAbridged
    s = proxy_str.strip()
    if not s:
        return None, ConnectionTcpAbridged

    # tg://proxy?server=...&port=...&secret=...
    # https://t.me/proxy?server=...&port=...&secret=...
    if s.startswith("tg://proxy") or "t.me/proxy" in s:
        u = urlparse(s)
        q = parse_qs(u.query)
        host = (q.get("server") or [""])[0]
        port = (q.get("port") or [""])[0]
        secret = (q.get("secret") or [""])[0]
        if not (host and port and secret):
            raise ValueError("tg://proxy needs server, port, secret")
        return (host, int(port), secret), ConnectionTcpMTProxyAbridged

    if s.startswith("mtproxy://") or s.startswith("mtproto://"):
        u = urlparse(s)
        secret = (parse_qs(u.query).get("secret") or [""])[0]
        if not (u.hostname and u.port and secret):
            raise ValueError("mtproxy needs host:port?secret=...")
        return (u.hostname, u.port, secret), ConnectionTcpMTProxyAbridged

    u = urlparse(s)
    scheme = (u.scheme or "socks5").lower()
    type_map = {
        "socks5": socks.SOCKS5,
        "socks4": socks.SOCKS4,
        "http": socks.HTTP,
        "https": socks.HTTP,
    }
    if scheme not in type_map:
        raise ValueError(f"unsupported proxy scheme: {scheme}")
    if not (u.hostname and u.port):
        raise ValueError("proxy needs host:port")
    proxy_tuple = (type_map[scheme], u.hostname, u.port, True, u.username or None, u.password or None)
    return proxy_tuple, ConnectionTcpAbridged
