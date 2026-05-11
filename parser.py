import json
import os
import time
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
from tqdm import tqdm

OUT_DIR = "data"
os.makedirs(OUT_DIR, exist_ok=True)

BASE = "https://chatnovosela.ru"


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def get_cities(page):
    page.goto(BASE, wait_until="networkidle")

    soup = BeautifulSoup(page.content(), "html.parser")
    cities = []
    seen = set()

    for a in soup.select('a[href*=".chatnovosela.ru"]'):
        href = a.get("href")
        name = a.get_text(" ", strip=True)

        if not href or not name:
            continue

        if href.startswith("//"):
            href = "https:" + href
        elif not href.startswith("http"):
            href = "https://" + href

        domain = href.split("/")[2]

        if domain in seen:
            continue

        seen.add(domain)

        cities.append({
            "name": name,
            "url": "https://" + domain
        })

    return cities


def scroll_to_bottom(page):
    last_count = -1
    same_count = 0

    while same_count < 4:
        links_count = page.locator('a[href*="/object/"]').count()

        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        time.sleep(1.2)

        new_count = page.locator('a[href*="/object/"]').count()

        if new_count == last_count:
            same_count += 1
        else:
            same_count = 0

        last_count = new_count

        print(f"   загружено карточек: {new_count}")

def get_city_objects(page, city):
    url = urljoin(city["url"], "/novostroyki")

    try:
        page.goto(url, wait_until="networkidle", timeout=60000)
        scroll_to_bottom(page)

        soup = BeautifulSoup(page.content(), "html.parser")

        links = []

        # берем только карточки, где есть card-item-telegram
        for card in soup.select(".card-item-telegram"):
            a = card.find_parent("a")

            if not a:
                a = card.select_one('a[href*="/object/"]')

            if not a:
                parent = card.find_parent()
                a = parent.select_one('a[href*="/object/"]') if parent else None

            if a and a.get("href"):
                links.append(urljoin(city["url"], a.get("href")))

        return sorted(set(links))

    except Exception as e:
        print(f"❌ город {city['name']}: {e}")
        return []

def parse_object(page, city_name, object_url):
    try:
        page.goto(object_url, wait_until="networkidle", timeout=60000)
        soup = BeautifulSoup(page.content(), "html.parser")

        title = soup.find("h1")
        title = title.get_text(" ", strip=True) if title else None

        tg_links = sorted(set(
            a.get("href")
            for a in soup.select('a[href*="t.me/"]')
            if a.get("href")
        ))

        text = soup.get_text(" ", strip=True)

        return {
            "city": city_name,
            "title": title,
            "url": object_url,
            "telegram": tg_links[0] if tg_links else None,
            "telegram_all": tg_links,
            "text_preview": text[:500]
        }

    except Exception as e:
        return {
            "city": city_name,
            "title": None,
            "url": object_url,
            "telegram": None,
            "telegram_all": [],
            "error": str(e)
        }


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        page = browser.new_page()

        print("🌍 Собираем города...")
        cities = get_cities(page)
        save_json("data/cities.json", cities)
        print(f"✅ городов: {len(cities)}")

        all_objects = []

        for city in cities:
            print(f"\n🏙 {city['name']} — {city['url']}")
            objects = get_city_objects(page, city)

            print(f"✅ {city['name']}: {len(objects)} карточек")

            for obj_url in objects:
                all_objects.append({
                    "city": city["name"],
                    "url": obj_url
                })

        save_json("data/all_object_urls.json", all_objects)
        print(f"\n🏢 всего карточек: {len(all_objects)}")

        parsed = []

        for item in tqdm(all_objects, desc="Парсим карточки"):
            data = parse_object(page, item["city"], item["url"])
            parsed.append(data)

        browser.close()

    grouped = {}
    for item in parsed:
        grouped.setdefault(item["city"], []).append(item)

    save_json("data/all_groups.json", parsed)
    save_json("data/groups_by_city.json", grouped)

    good = [x for x in parsed if x.get("telegram")]

    print("\n🎉 ГОТОВО")
    print(f"Всего карточек: {len(parsed)}")
    print(f"С Telegram: {len(good)}")
    print("Файлы:")
    print("data/all_object_urls.json")
    print("data/all_groups.json")
    print("data/groups_by_city.json")


if __name__ == "__main__":
    main()