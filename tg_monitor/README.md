# TG Monitor

Realtime-мониторинг Telegram-групп через **Telethon (MTProto)** + мини-админка на React.

- Слушает события `events.NewMessage` (без polling, без Selenium)
- Фильтрация по keywords / blacklist / whitelist групп
- WebSocket realtime в UI
- SQLite по умолчанию (легко переключается на PostgreSQL)
- Async/await, очередь сообщений, FloodWait handling, авто-реконнект
- Уведомления в Telegram-бот / webhook, экспорт лидов в CSV
- Docker-compose

## Структура

```
tg_monitor/
├── backend/
│   ├── main.py                 — FastAPI app + lifespan
│   ├── config.py               — настройки из .env (pydantic)
│   ├── database.py             — async SQLAlchemy
│   ├── models.py               — Group / Keyword / Message / Setting
│   ├── keyword_engine.py       — матчинг (str/regex/blacklist/whitelist)
│   ├── websocket_service.py    — broadcast менеджер
│   ├── telegram_service.py     — Telethon клиент, очередь, обработчик
│   ├── notifications.py        — telegram-бот / webhook
│   ├── api/routes.py           — REST + /ws
│   ├── login.py                — однократный вход в Telegram (создаёт session)
│   ├── seed_from_data.py       — импорт групп из ../../data/all_groups.json
│   ├── requirements.txt
│   ├── .env.example
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── pages/  (Dashboard / Messages / Groups / Keywords / Settings)
│   │   ├── components/ (Layout / StatCard)
│   │   ├── api.js   — REST клиент
│   │   ├── socket.js — авто-reconnect WebSocket
│   │   └── App.jsx / main.jsx / index.css
│   ├── vite.config.js (proxy /api и /ws на :8000)
│   ├── tailwind.config.js / postcss.config.js
│   ├── package.json
│   ├── nginx.conf
│   └── Dockerfile
├── docker-compose.yml
├── start_backend.sh / start_frontend.sh
└── .gitignore
```

## Запуск (локально)

### 1. Backend

```bash
cd tg_monitor/backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# заполни TG_API_ID / TG_API_HASH (https://my.telegram.org)
```

Однократно создать сессию (интерактивно — спросит номер и код):

```bash
python login.py
```

(Опционально) импортировать список групп из существующего `data/all_groups.json`:

```bash
python seed_from_data.py
# группы добавятся в БД с enabled=False — включи нужные в UI Groups
```

Запуск:

```bash
python -m uvicorn main:app --host 0.0.0.0 --port 8000
# или: ../start_backend.sh
```

### 2. Frontend

```bash
cd tg_monitor/frontend
npm install
npm run dev   # http://localhost:5173
```

## Быстрое развертывание на VDS сервере

Для быстрого развертывания на VDS (Virtual Dedicated Server) используйте скрипт `deploy.sh`:

```bash
# Сделать скрипт исполняемым
chmod +x deploy.sh

# Первоначальная настройка (проверка зависимостей, создание .env файла)
./deploy.sh setup

# Запуск всех сервисов
./deploy.sh start

# Проверка статуса
./deploy.sh status

# Остановка сервисов
./deploy.sh stop

# Обновление (пересборка контейнеров)
./deploy.sh update

# Очистка диагностических файлов
./deploy.sh clean
```

### Полная последовательность развертывания на чистом VDS:

1. **Установка Docker и Docker Compose** (если не установлены):
```bash
# Для Ubuntu/Debian
sudo apt update
sudo apt install -y docker.io docker-compose
sudo systemctl enable docker
sudo systemctl start docker
```

2. **Клонирование проекта**:
```bash
git clone <repository-url> tg_monitor
cd tg_monitor
```

3. **Настройка и запуск**:
```bash
./deploy.sh setup   # Настройка окружения
# Отредактируйте backend/.env файл:
# - TG_API_ID и TG_API_HASH с my.telegram.org
# - JWT_SECRET (случайная строка 48 символов)
# - ADMIN_USER и ADMIN_PASS для входа в админку

./deploy.sh start   # Запуск сервисов
```

4. **Импорт сессий Telegram**:
   - Загрузите tdata.zip файлы через веб-интерфейс (Accounts → Import tdata)
   - Или используйте существующие .session файлы

5. **Доступ к сервисам**:
   - Frontend (веб-интерфейс): http://ваш-сервер:5173
   - Backend API: http://ваш-сервер:8765
   - Redis: localhost:6379 (внутри контейнеров)

### Настройка firewall (если нужно):
```bash
# Разрешить порты
sudo ufw allow 5173/tcp   # Frontend
sudo ufw allow 8765/tcp   # Backend API
sudo ufw allow 22/tcp     # SSH
sudo ufw enable
```

## Запуск через Docker (вручную)

```bash
cd tg_monitor
cp backend/.env.example backend/.env  # отредактируй
# создать session нужно на хосте: cd backend && python login.py
docker compose up -d --build
# UI:        http://localhost:5173
# API/WS:    http://localhost:8000/api  /  ws://localhost:8000/api/ws
```

## REST API (вкратце)

| метод | путь | назначение |
| --- | --- | --- |
| GET | `/api/stats` | счётчики дашборда |
| GET | `/api/messages` | поиск/фильтры (`q`, `keyword`, `chat_id`, `leads_only`, `hours`, `limit`, `offset`) |
| GET | `/api/messages/export.csv` | экспорт лидов в CSV |
| GET | `/api/groups` | список групп |
| PATCH | `/api/groups/{chat_id}` | `{enabled?, muted?}` |
| POST | `/api/groups/sync` | пересинк диалогов из Telegram |
| GET / POST / DELETE | `/api/keywords[/{id}]` | управление словами |
| GET / PUT | `/api/settings` | runtime-настройки |
| WS | `/api/ws` | события `message` / `lead` / `__status` |

## Производительность и устойчивость

- `events.NewMessage` — push-events MTProto, без polling
- очередь сообщений (`asyncio.Queue`) с лимитом → не блокируем event loop при всплесках
- `FloodWaitError` → `asyncio.sleep(min(e.seconds, FLOOD_WAIT_MAX))`
- `connection_retries=None`, `auto_reconnect=True` — устойчивая работа 24/7
- сообщения пишутся в БД построчно, в RAM — только последние 50 в логе UI
- whitelist групп (`Group.enabled`) сужает обработку до нужных чатов
- broadcast по WebSocket идёт всем подключённым клиентам, отвалившиеся отбрасываются

## Переход на PostgreSQL

В `.env`:

```
DATABASE_URL=postgresql+asyncpg://user:pass@host:5432/tg_monitor
```

Перезапустить backend — таблицы создаются автоматически (`init_db`).

## Главный сценарий

1. Заполнить `.env` (`TG_API_ID`, `TG_API_HASH`)
2. `python login.py` — авторизоваться (создастся `tg_session.session`)
3. (опц.) `python seed_from_data.py` — импорт групп из `../../data/all_groups.json`
4. Запустить backend и frontend
5. В UI **Groups** → Sync (подтянуть реальные диалоги аккаунта) → включить tracking
6. В UI **Keywords** добавить ключевые слова (мастер, ремонт, сантехник…)
7. Новые сообщения и лиды появляются в **Dashboard** / **Messages** мгновенно

## Важно

- ❗ Система работает **только с уже доступными аккаунту группами** (Telethon API).
  Авто-вступление в чаты не выполняется.
- Никакого Selenium/parsing страниц — только MTProto события.
- Для Telegram-уведомлений о лидах создай бота через @BotFather и заполни
  `NOTIFY_BOT_TOKEN` + `NOTIFY_CHAT_ID`.

---

## Production / scaling notes (Phase 4)

### Redis (обязателен в проде)

Redis используется для:
- **WebSocket pub/sub** — события из любого процесса доставляются на все подключённые UI
- **Persisted state** — `join_status`, `account_status` переживают рестарт (`tg:acc_status:{id}`, `tg:join_status:{id}`)
- **Rate limiting** counters
- **ARQ-очередь** для фоновых задач

При падении Redis система продолжает работать в degraded mode (in-memory pub/sub в одном процессе).

### ARQ воркер

Запуск отдельным процессом:
```bash
./start_worker.sh
# или через docker compose
docker compose up worker
```

Текущие задачи:
- `cleanup_old_messages(days)` — удаление сообщений без keyword старше N дней (лиды сохраняются)
- `export_leads_to_csv(hours)` — отчёт за период

Можно вызывать из FastAPI:
```python
from arq import create_pool
from arq.connections import RedisSettings
pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
await pool.enqueue_job("cleanup_old_messages", 30)
```

### Горизонтальное масштабирование

Архитектурный план для нагрузки **>1k активных аккаунтов**:

1. **Шардирование Telethon-клиентов**
   - 1 worker-процесс держит ~50–200 Telethon-клиентов (RAM-связано, не CPU)
   - Маппинг `account_id → worker_id` хранится в Redis (consistent hashing)
   - FastAPI публикует команды (`start_acc`, `stop_acc`, `join_batch`) через Redis pub/sub
   - Воркеры подписываются на свои account_id, выполняют команды
   - События (`new_message`, `account_status`) идут обратно в Redis → FastAPI broadcast

2. **БД переход**
   - SQLite → PostgreSQL (уже готов в `requirements`, переключение через `DATABASE_URL`)
   - Партиционирование `messages` по дате (TimescaleDB или вручную)
   - При >100M сообщений — архив в ClickHouse (columnar, держит миллиарды строк)

3. **Метрики и алерты**
   - `prometheus-fastapi-instrumentator` → Prometheus → Grafana
   - Per-account: статус, FloodWait counter, message rate
   - Алерты на массовые баны / падение connect rate

4. **Multi-region (когда понадобится)**
   - FastAPI безсостоятельный, любое количество инстансов за nginx/HAProxy
   - Sticky sessions НЕ нужны (WS broadcast через Redis pub/sub)
   - Telethon-воркеры region-bound (близко к Telegram DC по latency)

## Architecture diagram

```
[ Next.js (next phase) ]
          │
          │ HTTPS + WSS (token auth)
          ▼
┌─────────────────────────────────┐
│  FastAPI (1..N inst, stateless) │
│  - REST /api/*                  │
│  - WebSocket /api/ws            │
│  - Telethon clients (per acc)   │
└────────┬────────────────┬───────┘
         │                │
         ▼                ▼
   PostgreSQL         Redis
   (persistent)       (pub/sub + cache + ARQ)
                          │
                          ▼
                     ARQ Worker(s)
                     (CSV exports, cleaners,
                      future schedulers)
```
