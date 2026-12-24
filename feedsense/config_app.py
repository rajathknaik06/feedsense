import os
from dataclasses import dataclass


def _e(name, default, cast=str):
    v = os.environ.get(name)
    return default if v in (None, "") else cast(v)


@dataclass
class Settings:
    database_url: str = "sqlite:///./feedsense.db"
    api_key: str = ""                              # protects write/read-of-farm-data endpoints; empty = open (development only)
    secret: str = "dev-only-secret-change-me"       # signs batch QR codes and device tokens
    base_url: str = "http://localhost:8000"         # used inside QR codes
    max_upload_mb: int = 8

    @classmethod
    def from_env(cls):
        return cls(database_url=_e("DATABASE_URL", cls.database_url), api_key=_e("FEEDSENSE_API_KEY", ""), secret=_e("FEEDSENSE_SECRET", cls.secret),
                   base_url=_e("FEEDSENSE_BASE_URL", cls.base_url), max_upload_mb=_e("FEEDSENSE_MAX_UPLOAD_MB", cls.max_upload_mb, int))
