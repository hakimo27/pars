"""Импорт групп из ../../data/all_groups.json + auto-tag по городу."""
import asyncio
import json
import sys
from pathlib import Path

from sqlalchemy import select

from database import AsyncSessionLocal, init_db
from models import Group


def extract_username(tg_url: str | None) -> str | None:
    if not tg_url: return None
    s = tg_url.strip().rstrip("/")
    for prefix in ("https://t.me/", "http://t.me/", "t.me/", "@"):
        if s.startswith(prefix):
            s = s[len(prefix):]
            break
    if not s or "/" in s or s.startswith("+") or s.startswith("joinchat"):
        return None
    return s


def slugify_city(c: str) -> str:
    return c.strip().lower().replace(" ", "_")


async def main(path: str = "../../data/all_groups.json"):
    p = Path(path)
    if not p.exists():
        raise SystemExit(f"file not found: {p.resolve()}")
    data = json.loads(p.read_text(encoding="utf-8"))
    await init_db()

    added = 0
    updated_tags = 0
    skipped = 0
    async with AsyncSessionLocal() as s:
        existing = (await s.execute(select(Group.username, Group.chat_id, Group.tags).where(Group.username.is_not(None)))).all()
        by_uname = {u: (cid, tags) for (u, cid, tags) in existing}

        existing_ids = {row[0] for row in (await s.execute(select(Group.chat_id))).all()}
        next_id = -1
        while next_id in existing_ids:
            next_id -= 1

        for item in data:
            uname = extract_username(item.get("telegram"))
            if not uname:
                skipped += 1
                continue

            city = item.get("city")
            tag_set = set()
            if city:
                tag_set.add(city)  # keep human-readable Russian
            tag_set.add("новостройки")  # источник — chatnovosela.ru

            if uname in by_uname:
                cid, old_tags = by_uname[uname]
                old_set = set([t for t in (old_tags or "").split(",") if t])
                merged = old_set | tag_set
                if merged != old_set:
                    g = await s.get(Group, cid)
                    if g:
                        g.tags = ",".join(sorted(merged))
                        updated_tags += 1
                continue

            tags = ",".join(sorted(tag_set))
            s.add(Group(
                chat_id=next_id,
                title=item.get("title") or uname,
                username=uname,
                chat_type="supergroup",
                enabled=False,
                tags=tags,
            ))
            existing_ids.add(next_id)
            by_uname[uname] = (next_id, tags)
            while next_id in existing_ids:
                next_id -= 1
            added += 1

        await s.commit()
    print(f"✅ added={added}, tags_updated={updated_tags}, skipped={skipped}")


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:]))
