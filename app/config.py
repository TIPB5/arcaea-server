"""Arcaea private server configuration."""
import os
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # server
    host: str = "0.0.0.0"
    port: int = 8080
    base_url: str = "http://localhost:8080"  # public URL for song downloads etc.
    data_dir: str = os.environ.get("ARCAEA_DATA", "/data")
    db_url: str = os.environ.get("ARCAEA_DB", "sqlite:////data/arcaea.db")
    song_storage: str = os.environ.get("ARCAEA_SONGS", "/data/songs")

    # auth
    token_ttl_seconds: int = 60 * 60 * 24 * 30
    admin_user: str = os.environ.get("ARCAEA_ADMIN", "admin")
    # PTT formula: "legacy" = (best30 + recent10) / 40 (goal default);
    #              "modern" = 7.0+ (best50 + best10) / 60
    ptt_mode: str = os.environ.get("ARCAEA_PTT_MODE", "legacy")
    admin_password: str = os.environ.get("ARCAEA_ADMIN_PW", "arcaea-admin")

    # game
    app_version: str = "7.3.1c"
    api_version: int = 27  # rest api version reported to client

    class Config:
        env_prefix = "ARCAEA_"


settings = Settings()
