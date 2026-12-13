import errno
import hashlib
import json
import logging
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from src.config import load_settings
from src.scanner import scan_music, get_artwork_for_track, normalize, is_path_under_music_dirs, clear_artwork_cache

MANIFEST_PATH = Path(__file__).with_name("manifest.json")
try:
    SETTINGS = load_settings()
except ValueError as e:
    raise SystemExit(f"Could not start server: {e}") from e
TRACKS = []
TRACKS_BY_ID = {}


def initialize_library():
    """Scan the configured music directories and populate the track index.

    Called once at startup; importing this module does not scan the library.
    """
    global TRACKS, TRACKS_BY_ID
    TRACKS = scan_music(SETTINGS["music_dirs"])
    TRACKS_BY_ID = {t["id"]: t for t in TRACKS}
    print(f"Indexed {len(TRACKS)} tracks.")


def _auto_refresh_loop(interval_seconds, stop_event=None):
    """Refresh the library every interval_seconds until stopped (daemon use)."""
    if stop_event is None:
        stop_event = threading.Event()
    while not stop_event.wait(interval_seconds):
        state, message, count = refresh_tracks()
        if state == "ok":
            print(f"Auto-refresh: indexed {count} tracks.")
        elif state == "busy":
            logging.info("Auto-refresh skipped: %s", message)
        else:
            logging.warning("Auto-refresh failed: %s", message)

MAX_SEARCH_RESULTS = 50

ALLOWED_SEARCH_FIELDS = {
    "id",
    "title",
    "artist",
    "album",
    "duration",
    "format",
    "codec",
    "container",
    "sampleRate",
    "bitDepth",
    "bitrate",
    "track",
}

_TRACKS_LOCK = threading.Lock()
_REFRESH_LOCK = threading.Lock()


def get_track_by_id(track_id):
    """Find a track by its ID, or return None if not found."""
    with _TRACKS_LOCK:
        return TRACKS_BY_ID.get(track_id)


def refresh_tracks():
    """Scan music directories and atomically replace the track index.
    Returns (state, message, new_count) where state is "ok", "busy"
    (another refresh is already running; no scan was started), or "error".
    """
    global TRACKS, TRACKS_BY_ID
    if not _REFRESH_LOCK.acquire(blocking=False):
        return "busy", "Refresh already in progress", 0
    try:
        try:
            new_tracks = scan_music(SETTINGS["music_dirs"])
        except Exception as e:
            logging.warning("Library refresh scan failed: %s", e)
            return "error", "Scan failed", 0

        new_tracks_by_id = {t["id"]: t for t in new_tracks}

        with _TRACKS_LOCK:
            TRACKS = new_tracks
            TRACKS_BY_ID = new_tracks_by_id
        clear_artwork_cache()
        return "ok", "OK", len(new_tracks)
    finally:
        _REFRESH_LOCK.release()


def get_content_type(path):
    return {
        ".mp3": "audio/mpeg",
        ".flac": "audio/flac",
        ".m4a": "audio/mp4",
        ".aac": "audio/aac",
        ".ogg": "audio/ogg",
        ".opus": "audio/ogg",
        ".wav": "audio/wav",
        ".wma": "audio/x-ms-wma",
        ".aiff": "audio/aiff",
        ".aif": "audio/aiff",
    }.get(path.suffix.lower(), "application/octet-stream")


def _is_path_under_music_dirs(path):
    """Check if an absolute path is under any of the configured music directories.
    Resolves symlinks to prevent directory traversal via symlinks.
    """
    return is_path_under_music_dirs(path, SETTINGS.get("music_dirs", []))


def track_quality(track):
    """Return the quality tier for a track: LOSSLESS for FLAC, HIGH for everything else."""
    return "LOSSLESS" if track.get("format") == "flac" else "HIGH"


# Tiered forgiving search, adapted from rairulyle/bitchord-selfhosted-addon
# (MIT License, Copyright (c) 2026 Lyle Vince Dela Cuesta): exact whole-word
# matching first, then last-word prefix, noise-stripped retry, substring,
# and finally typo-tolerant matching. First tier with results wins.
_NOISE_WORDS = {
    "live", "remaster", "remastered", "feat", "ft", "featuring",
    "deluxe", "edition", "bonus", "track", "acoustic", "instrumental",
    "official", "video", "audio", "version", "edit", "mix", "remix",
    "pt", "part", "vol", "volume",
}

_TOKEN_SYNONYMS = {
    "ft": {"feat", "featuring"},
    "feat": {"ft", "featuring"},
    "featuring": {"feat", "ft"},
    "pt": {"part"},
    "part": {"pt"},
    "vol": {"volume"},
    "volume": {"vol"},
    "ost": {"soundtrack"},
    "soundtrack": {"ost"},
    "vs": {"versus"},
    "versus": {"vs"},
}


def _track_tokens(track):
    search = track.get("_search")
    if search is None:
        search = normalize(
            f"{track.get('title', '')} {track.get('artist', '')} {track.get('album', '')}"
        )
    return frozenset(search.split())


def _token_matches(token, tokens):
    return token in tokens or bool(_TOKEN_SYNONYMS.get(token, set()) & tokens)


def _damerau_levenshtein(a, b, max_dist):
    """Bounded Damerau-Levenshtein distance; max_dist+1 means 'too far'."""
    if a == b:
        return 0
    len_a, len_b = len(a), len(b)
    if abs(len_a - len_b) > max_dist:
        return max_dist + 1
    prev_prev = None
    prev = list(range(len_b + 1))
    for i in range(1, len_a + 1):
        cur = [i] + [0] * len_b
        row_min = cur[0]
        for j in range(1, len_b + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cur[j] = min(cur[j], prev_prev[j - 2] + 1)
            row_min = min(row_min, cur[j])
        if row_min > max_dist:
            return max_dist + 1
        prev_prev, prev = prev, cur
    return prev[len_b]


def _max_typos(token):
    # No typo allowance for short words: one edit turns most of them into
    # other real words (love/live/lose/dove).
    if len(token) > 8:
        return 2
    if len(token) >= 5:
        return 1
    return 0


def _is_year(token):
    return len(token) == 4 and token.isdigit() and "1900" <= token <= "2099"


def search_tracks(tracks, query_words):
    """Return tracks matching query_words, best tier first (see tiers above)."""
    indexed = [(track, _track_tokens(track)) for track in tracks]

    def exact(words, tokens):
        return all(_token_matches(word, tokens) for word in words)

    def last_word_prefix(words, tokens):
        last = words[-1]
        if len(last) < 2:
            return False
        if not all(_token_matches(word, tokens) for word in words[:-1]):
            return False
        return _token_matches(last, tokens) or any(
            token.startswith(last) for token in tokens
        )

    def substring(words, tokens):
        return all(
            len(word) >= 3 and any(word in token for token in tokens)
            for word in words
        )

    def fuzzy(words, tokens):
        for word in words:
            if _token_matches(word, tokens):
                continue
            max_dist = _max_typos(word)
            if max_dist == 0:
                return False
            if not any(
                abs(len(token) - len(word)) <= max_dist
                and _damerau_levenshtein(token, word, max_dist) <= max_dist
                for token in tokens
            ):
                return False
        return True

    def collect(predicate, words):
        return [track for track, tokens in indexed if predicate(words, tokens)]

    result = collect(exact, query_words)
    if result:
        return result
    result = collect(last_word_prefix, query_words)
    if result:
        return result
    cleaned = [
        word for word in query_words
        if word not in _NOISE_WORDS and not _is_year(word)
    ]
    if cleaned and len(cleaned) < len(query_words):
        result = collect(exact, cleaned)
        if result:
            return result
        result = collect(last_word_prefix, cleaned)
        if result:
            return result
    if all(len(word) >= 3 for word in query_words):
        result = collect(substring, query_words)
        if result:
            return result
    return collect(fuzzy, query_words)


class Handler(BaseHTTPRequestHandler):
    command = None
    # Per-request socket timeout in seconds.
    # 30s for headers/initial response; disabled for audio streaming to allow
    # legitimate long-running transfers (large FLAC files over slow networks).
    timeout = 30

    def _write_body(self, body):
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError):
            pass

    def send_json(self, data, status=200):
        body = json.dumps(data).encode("utf-8")

        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self._write_body(body)

    def log_message(self, format, *args):
        ua = self.headers.get("User-Agent", "-")
        print(f"{self.log_date_time_string()} {format % args} | UA: {ua}")

    def send_response(self, code, message=None):
        self._status_code = code
        self.log_request(code)
        self.send_response_only(code, message)
        self.send_header("Date", self.date_time_string())

    def send_header(self, keyword, value):
        if not hasattr(self, "headers_sent"):
            self.headers_sent = {}
        self.headers_sent[keyword] = value
        super().send_header(keyword, value)

    def send_error(self, code, message=None, explain=None):
        """Override to prevent disclosure of server version in error messages."""
        # Call the parent method but with limited information to avoid server fingerprinting
        self.send_response(code, message)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Connection", "close")
        # Provide a minimal explanation to avoid empty responses
        if explain is None:
            explain = self.responses.get(code, ("Unknown", ""))[0]
        error_body = f"{code}: {explain}".encode('utf-8')
        self.send_header("Content-Length", str(len(error_body)))
        self.end_headers()
        if self.wfile and not getattr(self, "_head_only", False):
            self._write_body(error_body)

    def do_GET(self):
        request = urlsplit(self.path)
        route = request.path

        if route == "/manifest.json":
            manifest = json.loads(
                MANIFEST_PATH.read_text(encoding="utf-8-sig")
            )
            self.send_json(manifest)
            return

        if route == "/search":
            raw_query = parse_qs(request.query).get("q", [""])[0].strip()
            if not raw_query:
                self.send_json({"tracks": []})
                return

            query_words = normalize(raw_query).split()
            if not query_words:
                self.send_json({"tracks": []})
                return

            # TRACKS is replaced atomically on refresh, so iterating the
            # current list reference always sees a complete index.
            tracks = search_tracks(TRACKS, query_words)

            # Include artworkURL only when base_url is HTTPS (required by BitChord add-on contract)
            base_url_https = SETTINGS["base_url"].startswith("https://")

            # Limit search results to prevent excessively large responses
            limited_tracks = tracks[:MAX_SEARCH_RESULTS]

            self.send_json(
                {
                    "tracks": [
                        {
                            **{
                                key: value
                                for key, value in track.items()
                                if key in ALLOWED_SEARCH_FIELDS
                                and not (key == "artist" and value == "Unknown Artist")
                                and not (key == "album" and value == "Unknown Album")
                            },
                            "audioQuality": track_quality(track),
                            **(
                                {"artworkURL": f"{SETTINGS['base_url']}/artwork/{track['id']}"}
                                if base_url_https
                                else {}
                            ),
                        }
                        for track in limited_tracks
                    ]
                }
            )
            return

        if route.startswith("/stream/"):
            track_id = route.removeprefix("/stream/")
            requested_quality = (
                parse_qs(request.query)
                .get("quality", ["LOSSLESS"])[0]
                .upper()
            )

            # Log the requested quality for debugging Android app compatibility
            logging.info("Stream request for track %s with requested quality: %s", track_id, requested_quality)

            track = get_track_by_id(track_id)
            if track is None:
                self.send_error(404)
                return

            # Report the file's actual quality regardless of requested quality
            actual_quality = track_quality(track)

            self.send_json(
                {
                    "url": f"{SETTINGS['base_url']}/audio/{track_id}",
                    "format": track["format"],
                    "quality": actual_quality,
                    "codec": track["codec"],
                    "container": track["container"],
                    "manifest": "none",
                    "encrypted": False,
                    "sampleRate": track["sampleRate"],
                    "bitDepth": track["bitDepth"],
                    "bitrate": track["bitrate"],
                }
            )
            return

        if route.startswith("/audio/"):
            track_id = route.removeprefix("/audio/")

            track = get_track_by_id(track_id)
            if track is None:
                self.send_error(404)
                return

            if not _is_path_under_music_dirs(track["path"]):
                self.send_error(404)
                return

            path = track["path"]

            # Keep the 30s inactivity timeout for audio streaming.
            # It protects against stalled clients while allowing normal/slow
            # transfers (timeout resets on each successful write).
            # No settimeout(None) needed - inactivity timeout is the correct
            # behavior for slow-client protection.

            try:
                file_size = path.stat().st_size
                range_header = self.headers.get("Range")

                start = 0
                end = file_size - 1
                status = 200

                if range_header:
                    if (
                        range_header[:6].lower() != "bytes="
                        or "," in range_header
                    ):
                        self.send_response(416)
                        self.send_header(
                            "Content-Range",
                            f"bytes */{file_size}",
                        )
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return

                    try:
                        start_text, end_text = range_header[6:].split("-", 1)

                        if not start_text:
                            length = int(end_text)
                            if length <= 0:
                                raise ValueError
                            start = max(0, file_size - length)
                        else:
                            start = int(start_text)
                            if start < 0:
                                raise ValueError

                            if end_text:
                                end = int(end_text)

                        if start >= file_size or start > end:
                            raise ValueError

                        end = min(end, file_size - 1)

                    except ValueError:
                        self.send_response(416)
                        self.send_header(
                            "Content-Range",
                            f"bytes */{file_size}",
                        )
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return

                    status = 206

                length = end - start + 1


                try:
                    audio_file = path.open("rb")
                    audio_file.seek(start)
                except OSError:
                    self.send_error(404)
                    return

                with audio_file:
                    try:
                        self.send_response(status)
                        self.send_header("Content-Type", get_content_type(path))
                        self.send_header("Content-Length", str(length))
                        self.send_header("Accept-Ranges", "bytes")

                        if status == 206:
                            self.send_header(
                                "Content-Range",
                                f"bytes {start}-{end}/{file_size}",
                            )

                        self.end_headers()

                        CHUNK_SIZE = 64 * 1024
                        remaining = length

                        try:
                            while remaining > 0 and not getattr(self, "_head_only", False):
                                chunk = audio_file.read(min(CHUNK_SIZE, remaining))
                                if not chunk:
                                    break
                                self.wfile.write(chunk)
                                remaining -= len(chunk)
                        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError):
                            # Client disconnected or stalled - suppress traceback
                            pass
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError):
                        # Client disconnected or stalled before/during headers
                        return
                return
            except OSError:
                self.send_error(404)
                return

        _ARTWORK_MIME_TYPES = {"image/jpeg", "image/png", "image/gif", "image/bmp"}

        if route.startswith("/artwork/"):
            track_id = route.removeprefix("/artwork/")

            track = get_track_by_id(track_id)
            if track is None:
                self.send_error(404)
                return

            if not _is_path_under_music_dirs(track["path"]):
                self.send_error(404)
                return

            image_data, mime_type = get_artwork_for_track(track)
            if image_data is None:
                self.send_error(404)
                return

            if mime_type not in _ARTWORK_MIME_TYPES:
                logging.warning("Rejected unsupported artwork MIME type: %s", mime_type)
                self.send_error(404)
                return

            etag = '"' + hashlib.sha256(image_data).hexdigest()[:32] + '"'
            if_none_match = self.headers.get("If-None-Match", "")
            if if_none_match.strip() == "*" or etag in if_none_match:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "public, max-age=86400")
                self.end_headers()
                return

            self.send_response(200)
            self.send_header("Content-Type", mime_type)
            self.send_header("Content-Length", str(len(image_data)))
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "public, max-age=86400")
            self.end_headers()
            self._write_body(image_data)
            return

        self.send_error(404)

    def do_HEAD(self):
        self._head_only = True
        if urlsplit(self.path).path.startswith("/audio/"):
            self.do_GET()
            return
        self.send_error(404)

    def do_POST(self):
        request = urlsplit(self.path)
        route = request.path

        if route == "/refresh":
            state, message, count = refresh_tracks()
            if state == "ok":
                self.send_json({"status": "ok", "message": message, "tracks": count})
            elif state == "busy":
                self.send_json({"status": "busy", "message": message}, status=202)
            else:
                self.send_json({"status": "error", "message": message}, status=500)
            return

        self.send_error(404)


def create_server():
    host = SETTINGS["host"]
    port = SETTINGS["port"]
    try:
        return ThreadingHTTPServer((host, port), Handler)
    except OSError as e:
        if e.errno == errno.EADDRINUSE:
            hint = (
                f"Port {port} is already in use. Stop the other program using it, "
                'or change "port" in config.json.'
            )
        elif isinstance(e, socket.gaierror):
            hint = (
                f'"{host}" is not a valid address. Check the "host" setting '
                'in config.json (for example "127.0.0.1").'
            )
        elif e.errno == errno.EACCES:
            hint = (
                f"Port {port} could not be bound. It is already in use "
                "by another program, or permission was denied (try a port above 1024)."
            )
        else:
            hint = 'Check the "host" and "port" settings in config.json.'
        raise SystemExit(
            f"Could not start server on {host}:{port}: {e}. {hint}"
        ) from e


def main():
    try:
        initialize_library()
    except OSError as e:
        raise SystemExit(
            f"Could not read your music folders: {e}. "
            'Check the "music_dirs" paths in config.json, '
            "and that the folders or drives exist."
        ) from e
    refresh_interval = SETTINGS.get("refresh_interval_minutes", 0)
    if refresh_interval > 0:
        threading.Thread(
            target=_auto_refresh_loop,
            args=(refresh_interval * 60,),
            daemon=True,
        ).start()
        print(f"Auto-refresh every {refresh_interval} minute(s) enabled.")
    server = create_server()
    print(f"Local Music server: {SETTINGS['base_url']}")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()