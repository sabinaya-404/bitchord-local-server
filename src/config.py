import json
from pathlib import Path
from urllib.parse import urlsplit

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"


def load_settings():
    if CONFIG_PATH.exists():
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    else:
        config = {}

    music_dirs = config.get("music_dirs", ["~/Music"])
    host = config.get("host", "127.0.0.1")
    port = config.get("port", 8765)
    base_url = config.get("base_url", f"http://127.0.0.1:{port}")
    refresh_interval_minutes = config.get("refresh_interval_minutes", 0)

    if not isinstance(music_dirs, list) or not all(
        isinstance(path, str) and path.strip()
        for path in music_dirs
    ):
        raise ValueError("'music_dirs' must be a list of non-empty paths")

    if not isinstance(host, str) or not host.strip():
        raise ValueError("'host' must be a non-empty string")

    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("'port' must be between 1 and 65535")

    base_url_valid = False
    if isinstance(base_url, str):
        parsed_base_url = urlsplit(base_url)
        try:
            _ = parsed_base_url.port
            base_url_valid = (
                parsed_base_url.scheme in ("http", "https")
                and bool(parsed_base_url.hostname)
            )
        except ValueError:
            base_url_valid = False
    if not base_url_valid:
        raise ValueError("'base_url' must be an HTTP URL")

    if type(refresh_interval_minutes) is not int or refresh_interval_minutes < 0:
        raise ValueError("'refresh_interval_minutes' must be a non-negative integer")

    return {
        "music_dirs": [Path(path).expanduser() for path in music_dirs],
        "host": host,
        "port": port,
        "base_url": base_url.rstrip("/"),
        "refresh_interval_minutes": refresh_interval_minutes,
    }


def load_config():
    return load_settings()["music_dirs"]