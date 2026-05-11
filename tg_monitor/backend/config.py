from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="", extra="ignore")

    tg_api_id: int = 0
    tg_api_hash: str = ""
    tg_session_path: str = "tg_session"

    database_url: str = "sqlite+aiosqlite:///./monitor.db"

    reconnect_delay: int = 5
    flood_wait_max: int = 300
    message_queue_size: int = 1000

    notify_bot_token: str = ""
    notify_chat_id: str = ""
    notify_bot_http_proxy: str = ""  # для api.telegram.org если он заблокирован.
                                      # Формат: socks5://[user:pass@]host:port или http://host:port
                                      # ВНИМАНИЕ: MTProto-прокси сюда не подходят — Bot API ходит по HTTPS
    webhook_url: str = ""

    cors_origins: str = "http://localhost:5173"
    http_port: int = 8000

    # auth
    jwt_secret: str = "change-me"
    admin_user: str = "admin"
    admin_pass: str = "admin"
    token_ttl_hours: int = 24

    # redis (для pub/sub, очередей, общего состояния)
    redis_url: str = "redis://127.0.0.1:6379/0"

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
