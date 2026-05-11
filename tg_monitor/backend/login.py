"""Создать session-файл (запускать ОДИН РАЗ интерактивно).

Перебирает разные типы транспорта Telethon, потому что в РФ часто режут TcpFull
по DPI. Первое успешное соединение → логин.
"""
import asyncio
import sys

from telethon import TelegramClient
from telethon.network import (
    ConnectionTcpAbridged,
    ConnectionTcpIntermediate,
    ConnectionTcpObfuscated,
    ConnectionTcpFull,
)

from config import settings

TRANSPORTS = [
    ("TcpAbridged", ConnectionTcpAbridged),
    ("TcpIntermediate", ConnectionTcpIntermediate),
    ("TcpObfuscated", ConnectionTcpObfuscated),
    ("TcpFull", ConnectionTcpFull),
]


async def try_login(name, conn_cls, use_ipv6=False):
    print(f"\n→ пробую {name}{' + IPv6' if use_ipv6 else ''}")
    client = TelegramClient(
        settings.tg_session_path,
        settings.tg_api_id,
        settings.tg_api_hash,
        connection=conn_cls,
        use_ipv6=use_ipv6,
        connection_retries=2,
        retry_delay=2,
        timeout=15,
    )
    try:
        await client.connect()
    except Exception as e:
        print(f"  ✗ {type(e).__name__}: {e}")
        try:
            await client.disconnect()
        except Exception:
            pass
        return None

    print(f"  ✓ подключился через {name}")
    if not await client.is_user_authorized():
        phone = input("Phone (+7...): ").strip()
        await client.send_code_request(phone)
        code = input("Code from Telegram: ").strip()
        try:
            await client.sign_in(phone, code)
        except Exception as e:
            if "password" in str(e).lower() or "SessionPasswordNeeded" in type(e).__name__:
                pwd = input("2FA password: ").strip()
                await client.sign_in(password=pwd)
            else:
                raise
    me = await client.get_me()
    print(f"\n✅ авторизован как {me.first_name} (@{me.username}) id={me.id}")
    print(f"💾 session: {settings.tg_session_path}.session")
    await client.disconnect()
    return True


async def main():
    if not settings.tg_api_id or not settings.tg_api_hash:
        raise SystemExit("Заполни TG_API_ID и TG_API_HASH в .env")

    # сначала IPv4 + все типы транспорта, потом IPv6
    for use_ipv6 in (False, True):
        for name, cls in TRANSPORTS:
            ok = await try_login(name, cls, use_ipv6=use_ipv6)
            if ok:
                return
    print("\n❌ Все варианты подключения не прошли.")
    print("   Включи VPN или попробуй раздать интернет с телефона.")
    sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
