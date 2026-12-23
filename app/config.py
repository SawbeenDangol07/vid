import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = BASE_DIR / ".env"


def _load_env_file(path: Path) -> None:
    try:
        from dotenv import load_dotenv

        load_dotenv(path)
        return
    except ImportError:
        pass

    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        if key and key not in os.environ:
            os.environ[key] = value


_load_env_file(ENV_PATH)


@dataclass(frozen=True)
class Settings:
    adsense_client_id: str = os.getenv("ADSENSE_CLIENT_ID", "").strip()
    adsense_slot_top_banner: str = os.getenv("ADSENSE_SLOT_TOP_BANNER", "").strip()
    adsense_slot_conversion: str = os.getenv("ADSENSE_SLOT_CONVERSION", "").strip()
    adsense_slot_in_content: str = os.getenv("ADSENSE_SLOT_IN_CONTENT", "").strip()
    port: int = int(os.getenv("PORT", "8000"))
    rate_limit_per_min: int = int(os.getenv("RATE_LIMIT_PER_MIN", "25"))
    max_concurrent_downloads: int = int(os.getenv("MAX_CONCURRENT_DOWNLOADS", "4"))
    max_duration_seconds: int = int(os.getenv("MAX_DURATION_SECONDS", "10800"))
    temp_retention_seconds: int = int(os.getenv("TEMP_RETENTION_SECONDS", "300"))
    cookies_file: str = os.getenv("COOKIES_FILE", "").strip()
    temp_dir: Path = BASE_DIR / "temp_downloads"
    static_dir: Path = BASE_DIR / "static"


settings = Settings()
