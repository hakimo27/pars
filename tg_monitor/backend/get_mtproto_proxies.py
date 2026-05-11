import asyncio
from sqlalchemy import select
from database import AsyncSessionLocal
from models import Proxy

async def get_mtproto_proxies():
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(Proxy).where(Proxy.type == "mtproxy"))
        proxies = result.scalars().all()
        for proxy in proxies:
            print(f"MTProto Proxy URL: {proxy.url}")

if __name__ == "__main__":
    asyncio.run(get_mtproto_proxies())
