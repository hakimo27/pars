from playwright.sync_api import sync_playwright
import json
import time
import random

DELAY_MIN = 2
DELAY_MAX = 4
BATCH_SIZE = 50  # за один запуск


def join_group(page, group):
    url = f"https://web.sosedi.chat/chat/{group['url']}"

    print(f"👉 {group['name']}")

    try:
        page.goto(url, timeout=20000)

        # 💣 ждем загрузку чата
        page.wait_for_timeout(2500)

        # 💣 проверка — есть ли сообщения (значит вступил)
        messages = page.locator(".message, .messages").count()

        if messages > 0:
            print("✅ в группе (есть сообщения)")
            return True
        else:
            print("⚠️ чат открылся, но сообщений нет")
            return False

    except Exception as e:
        print("❌ ошибка:", e)
        return False


def main():
    with open("groups_moscow.json", "r", encoding="utf-8") as f:
        groups = json.load(f)

    print(f"🏠 всего групп: {len(groups)}")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(storage_state="auth.json")
        page = context.new_page()

        print("🌐 открываем сайт...")
        page.goto("https://web.sosedi.chat")
        time.sleep(3)

        joined = 0

        for i, g in enumerate(groups[:BATCH_SIZE]):
            print(f"\n[{i+1}/{BATCH_SIZE}]")

            ok = join_group(page, g)

            if ok:
                joined += 1

            # 💣 антибан (очень важно)
            sleep_time = random.uniform(DELAY_MIN, DELAY_MAX)
            print(f"⏳ пауза {round(sleep_time,1)} сек")
            time.sleep(sleep_time)

        browser.close()

    print("\n🎉 ГОТОВО")
    print(f"✅ обработано: {BATCH_SIZE}")
    print(f"🔥 вступлено: ~{joined}")


if __name__ == "__main__":
    main()