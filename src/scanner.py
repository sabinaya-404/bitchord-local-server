import hashlib
import logging
import threading
import unicodedata
from pathlib import Path

from tinytag import TinyTag, TinyTagException

TRACK_ID_LENGTH = 16

_ARTWORK_CACHE = {}
_ARTWORK_CACHE_LOCK = threading.Lock()
_CACHE_GENERATION = 0
_MAX_CACHE_ENTRIES = 200
# Byte bounds adapted from rairulyle/bitchord-selfhosted-addon (MIT):
# cap total cached bytes, and serve-but-don't-cache oversized covers.
_MAX_CACHE_BYTES = 32 * 1024 * 1024
_MAX_CACHE_ITEM_BYTES = 5 * 1024 * 1024
_ARTWORK_CACHE_BYTES = 0


def is_path_under_music_dirs(path, music_dirs):
    """Check if a resolved path is under any of the resolved music directories.
    Used by both scanner and server for consistent path-boundary enforcement.
    """
    if path is None:
        return False
    try:
        resolved_path = path.resolve()
    except (OSError, ValueError):
        return False
    for music_dir in music_dirs:
        try:
            resolved_music_dir = music_dir.resolve()
            if resolved_music_dir in resolved_path.parents or resolved_music_dir == resolved_path:
                return True
        except (OSError, ValueError):
            continue
    return False


def clear_artwork_cache():
    """Clear the artwork cache and increment the generation.
    Called after a successful library refresh to invalidate stale artwork.
    """
    global _CACHE_GENERATION, _ARTWORK_CACHE_BYTES
    with _ARTWORK_CACHE_LOCK:
        _ARTWORK_CACHE.clear()
        _ARTWORK_CACHE_BYTES = 0
        _CACHE_GENERATION += 1


def normalize(text):
    """Normalize text for search: casefold, remove accents, punctuation -> spaces."""
    if not text:
        return ""
    # NFKD decomposes accented chars; filter out combining marks
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))

    text = text.casefold()
    # punctuation -> spaces
    text = "".join(c if c.isalnum() or c.isspace() else " " for c in text)

    return " ".join(text.split())


AUDIO_EXTENSIONS = {
    ".mp3",
    ".flac",
    ".m4a",
    ".aac",
    ".ogg",
    ".opus",
    ".wav",
    ".wma",
    ".aiff",
    ".aif",
}


def get_tag(tags, name, fallback):
    values = tags.get(name, []) if tags else []
    return str(values[0].strip() if values else fallback)


def scan_music(music_dirs):
    tracks = []
    seen_track_ids = set()

    for music_dir in music_dirs:
        if not music_dir.is_dir():
            logging.warning(f"Music directory not found, skipping: {music_dir}")
            continue

        for path in music_dir.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in AUDIO_EXTENSIONS:
                continue

            try:
                if path.stat().st_size == 0:
                    logging.warning(f"Skipping empty music file {path}")
                    continue

                tag = TinyTag.get(path, tags=True, duration=True, image=False)
                if tag is None:
                    continue

                title = tag.title or path.stem
                artist = tag.artist or "Unknown Artist"
                album = tag.album or "Unknown Album"
                duration = round(tag.duration) if tag.duration is not None else 0
                format_ = path.suffix[1:].lower()
                codec = format_
                container = format_
                sample_rate = tag.samplerate
                bit_depth = tag.bitdepth
                bitrate = int(tag.bitrate * 1000) if tag.bitrate is not None else None

                resolved_path = path.resolve()
                if not is_path_under_music_dirs(resolved_path, music_dirs):
                    continue

                track_id = hashlib.sha256(
                    str(resolved_path).casefold().encode("utf-8")
                ).hexdigest()[:TRACK_ID_LENGTH]

                if track_id in seen_track_ids:
                    continue
                seen_track_ids.add(track_id)

                search_string = normalize(f"{title} {artist} {album}")

                tracks.append(
                    {
                        "id": track_id,
                        "title": title,
                        "artist": artist,
                        "album": album,
                        "duration": duration,
                        "format": format_,
                        "codec": codec,
                        "container": container,
                        "sampleRate": sample_rate,
                        "bitDepth": bit_depth,
                        "bitrate": bitrate,
                        "track": tag.track,
                        "path": path.resolve(),
                        "_search": search_string,
                    }
                )

            except (OSError, ValueError, TypeError, KeyError, TinyTagException) as e:
                logging.warning(f"Skipping unreadable music file {path}: {e}")
                continue

    return tracks


def get_artwork_for_track(track):
    """Extract embedded artwork from an audio file on demand.
    Returns (image_data: bytes, mime_type: str) or (None, None) if no artwork found.
    """
    global _ARTWORK_CACHE_BYTES
    track_id = track.get("id")
    path = track.get("path")
    if not path or not path.exists():
        return None, None

    current_generation = None
    if track_id is not None:
        with _ARTWORK_CACHE_LOCK:
            current_generation = _CACHE_GENERATION
            cached = _ARTWORK_CACHE.get(track_id)
            if cached is not None and cached[2] == current_generation:
                return cached[0], cached[1]

    try:
        tag = TinyTag.get(path, image=True)
        if tag is None or tag.images is None:
            return None, None

        image = tag.images.front_cover or tag.images.any
        if image is None or not image.data:
            return None, None

        mime_type = image.mime_type
        if not mime_type:
            mime_type = "image/jpeg"
        elif mime_type == "image/jpg":
            mime_type = "image/jpeg"

        image_data = image.data

        if track_id is not None and len(image_data) <= _MAX_CACHE_ITEM_BYTES:
            with _ARTWORK_CACHE_LOCK:
                if _CACHE_GENERATION == current_generation:
                    existing = _ARTWORK_CACHE.pop(track_id, None)
                    if existing is not None:
                        _ARTWORK_CACHE_BYTES = max(
                            0, _ARTWORK_CACHE_BYTES - len(existing[0])
                        )
                    while _ARTWORK_CACHE and (
                        len(_ARTWORK_CACHE) >= _MAX_CACHE_ENTRIES
                        or _ARTWORK_CACHE_BYTES + len(image_data) > _MAX_CACHE_BYTES
                    ):
                        oldest_key = next(iter(_ARTWORK_CACHE))
                        _ARTWORK_CACHE_BYTES -= len(
                            _ARTWORK_CACHE.pop(oldest_key)[0]
                        )
                    _ARTWORK_CACHE[track_id] = (image_data, mime_type, _CACHE_GENERATION)
                    _ARTWORK_CACHE_BYTES += len(image_data)

        return image_data, mime_type

    except (OSError, ValueError, TypeError, KeyError, AttributeError, TinyTagException) as e:
        logging.warning(f"Failed to extract artwork for {path}: {e}")
        return None, None
