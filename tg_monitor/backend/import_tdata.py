"""Импорт сессии Telegram Desktop (tdata) → Telethon .session через opentele.

Запускать ОДНОКРАТНО, при закрытом Telegram Desktop.
"""
import asyncio
import os
import sys

from opentele.api import UseCurrentSession
from opentele.td import TDesktop

DEFAULT_TDATA = os.path.expanduser("~/Library/Application Support/Telegram Desktop/tdata")


async def main(tdata_path: str = DEFAULT_TDATA, session_name: str = "tg_session"):
    if not os.path.isdir(tdata_path):
        raise SystemExit(f"tdata не найдена: {tdata_path}")

    print(f"📂 tdata: {tdata_path}")
    tdesk = TDesktop(tdata_path)
    if not tdesk.isLoaded():
        raise SystemExit("❌ tdata не залогинена в Telegram Desktop")

    print(f"🔑 аккаунтов в tdata: {len(tdesk.accounts)}")
    client = await tdesk.ToTelethon(session=session_name, flag=UseCurrentSession)
    await client.connect()
    me = await client.get_me()
    print(f"✅ авторизован как {me.first_name} (@{me.username}) id={me.id}")
    print(f"💾 session-файл: {session_name}.session")
    await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:]))
