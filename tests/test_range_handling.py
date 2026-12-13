import json
import os
import sys
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import src.server as server


class MockHTTPRequest:
    """Mock HTTP request object that mimics the socket interface."""
    def __init__(self, data=b""):
        self.data = data
        self.position = 0

    def makefile(self, mode, bufsize=-1):
        """Return a file-like object for reading request data."""
        return BytesIO(self.data)

    def settimeout(self, timeout):
        """Mock socket settimeout method."""
        pass


class TestRangeHandling(unittest.TestCase):
    """Test HTTP range request handling for audio streaming."""

    def setUp(self):
        """Set up test fixtures for range handling tests."""
        # Create a temporary directory with a test audio file
        self.test_dir = tempfile.TemporaryDirectory()
        # Backup original SETTINGS and update music_dirs to include our temporary directory
        self.original_settings = server.SETTINGS.copy()
        server.SETTINGS = {
            **server.SETTINGS,
            "music_dirs": list(server.SETTINGS["music_dirs"]) + [Path(self.test_dir.name).expanduser()]
        }
        self.test_file_path = os.path.join(self.test_dir.name, "test.mp3")

        # Create a test file with known content
        with open(self.test_file_path, 'wb') as f:

            f.write(b'a' * 1000)  # 1000 bytes of 'a'

        # Create a mock track for this file
        self.mock_track = {
            "id": "test-track-id",
            "title": "Test Track",
            "artist": "Test Artist",
            "album": "Test Album",
            "path": Path(os.path.abspath(self.test_file_path)),
            "format": "mp3",
            "codec": "mp3",
            "container": "mp3",
            "sampleRate": 44100,
            "bitDepth": 16,
            "bitrate": 320
        }

        # Patch the TRACKS global in server module to return our mock track
        self.track_patch = patch.object(server, 'TRACKS', [self.mock_track])
        self.track_patch.start()
        # Also patch TRACKS_BY_ID for get_track_by_id() lookups
        self.tracks_by_id_patch = patch.object(server, 'TRACKS_BY_ID', {self.mock_track["id"]: self.mock_track})
        self.tracks_by_id_patch.start()

        # Create a handler instance for testing
        self.handler = server.Handler(
            request=MockHTTPRequest(),
            client_address=('127.0.0.1', 8080),
            server=Mock()
        )

        self.handler.requestline = ''
        self.handler.raw_requestline = b''
        self.handler.request_version = 'HTTP/1.1'

        self.handler._status_code = 200
        self.handler.headers_sent = {}
        # Override the wfile to capture output
        self.handler.wfile = BytesIO()

    def tearDown(self):
        """Clean up test fixtures."""
        # Restore original SETTINGS
        server.SETTINGS = self.original_settings
        self.track_patch.stop()
        self.tracks_by_id_patch.stop()
        self.test_dir.cleanup()

    def _create_range_request(self, range_value=None):
        """Create a mock request with optional Range header."""
        self.handler.request = MockHTTPRequest()
        self.handler.headers = {}
        if range_value is not None:
            self.handler.headers['Range'] = range_value
        self.handler.path = f"/audio/{self.mock_track['id']}"

    def _get_response(self):
        """Execute the handler's do_GET method and return the response."""
        self.handler.wfile = BytesIO()
        self.handler.do_GET()

        response_data = self.handler.wfile.getvalue()

        # Find the end of headers (blank line)
        header_end = response_data.find(b'\r\n\r\n')
        if header_end == -1:
            # No headers found, return everything as body
            return response_data

        return response_data[header_end + 4:]

    def test_normal_range_request(self):
        """Test normal range request like bytes=0-99."""
        self._create_range_request("bytes=0-99")

        # Process the request to get the response
        response_body = self._get_response()


        self.assertEqual(self.handler._status_code, 206)

        self.assertIn('Content-Range', self.handler.headers_sent)
        self.assertEqual(self.handler.headers_sent['Content-Range'], 'bytes 0-99/1000')

        self.assertEqual(len(response_body), 100)

    def test_open_ended_range_request(self):
        """Test open-ended range request like bytes=500-."""
        self._create_range_request("bytes=500-")

        # Process the request to get the response
        response_body = self._get_response()


        self.assertEqual(self.handler._status_code, 206)

        self.assertIn('Content-Range', self.handler.headers_sent)
        self.assertEqual(self.handler.headers_sent['Content-Range'], 'bytes 500-999/1000')

        self.assertEqual(len(response_body), 500)

    def test_suffix_range_request(self):
        """Test suffix range request like bytes=-100."""
        self._create_range_request("bytes=-100")

        # Process the request to get the response
        response_body = self._get_response()


        self.assertEqual(self.handler._status_code, 206)

        self.assertIn('Content-Range', self.handler.headers_sent)
        self.assertEqual(self.handler.headers_sent['Content-Range'], 'bytes 900-999/1000')

        self.assertEqual(len(response_body), 100)

    def test_oversized_suffix_range(self):
        """Test oversized suffix like bytes=-2000 on 1000-byte file."""
        self._create_range_request("bytes=-2000")

        # Process the request to get the response
        response_body = self._get_response()


        self.assertEqual(self.handler._status_code, 206)

        self.assertIn('Content-Range', self.handler.headers_sent)
        self.assertEqual(self.handler.headers_sent['Content-Range'], 'bytes 0-999/1000')

        self.assertEqual(len(response_body), 1000)

    def test_invalid_range_request(self):
        """Test invalid range like bytes=200-100."""
        self._create_range_request("bytes=200-100")

        # Process the request to get the response
        self._get_response()


        self.assertEqual(self.handler._status_code, 416)

        self.assertIn('Content-Range', self.handler.headers_sent)
        self.assertEqual(self.handler.headers_sent['Content-Range'], 'bytes */1000')

    def test_out_of_bounds_range(self):
        """Test out-of-bounds range like bytes=2000-3000."""
        self._create_range_request("bytes=2000-3000")

        # Process the request to get the response
        self._get_response()


        self.assertEqual(self.handler._status_code, 416)

        self.assertIn('Content-Range', self.handler.headers_sent)
        self.assertEqual(self.handler.headers_sent['Content-Range'], 'bytes */1000')

    def test_zero_length_file_range(self):
        """Test range requests on zero-length file return 416."""

        zero_file_path = Path(self.test_dir.name) / "zero.mp3"
        zero_file_path.touch()


        zero_track = self.mock_track.copy()
        zero_track["id"] = "zero-track"
        zero_track["path"] = zero_file_path


        server.TRACKS = [zero_track]
        server.TRACKS_BY_ID = {zero_track["id"]: zero_track}

        self.handler.path = f"/audio/{zero_track['id']}"
        self.handler.headers = {"Range": "bytes=0-0"}

        # Process the request to get the response
        self._get_response()


        self.assertEqual(self.handler._status_code, 416)
        self.assertIn("Content-Range", self.handler.headers_sent)
        self.assertEqual(self.handler.headers_sent["Content-Range"], "bytes */0")

    def test_zero_length_file_without_range(self):
        """Test request on zero-length file without range returns 200 with 0 bytes."""
        zero_file_path = Path(self.test_dir.name) / "zero_empty.mp3"
        zero_file_path.touch()

        zero_track = self.mock_track.copy()
        zero_track["id"] = "zero-empty-track"
        zero_track["path"] = zero_file_path

        server.TRACKS = [zero_track]
        server.TRACKS_BY_ID = {zero_track["id"]: zero_track}

        self.handler.path = f"/audio/{zero_track['id']}"
        self.handler.headers = {}

        response_body = self._get_response()

        self.assertEqual(self.handler._status_code, 200)
        self.assertEqual(self.handler.headers_sent["Content-Length"], "0")
        self.assertEqual(len(response_body), 0)

    def test_nonexistent_track_returns_404(self):
        """Test request for nonexistent track returns 404."""
        self.handler.path = "/audio/nonexistent-track-id"
        self.handler.headers = {}
        self._get_response()
        self.assertEqual(self.handler._status_code, 404)

    def test_head_audio_request_returns_headers_without_body(self):
        """HEAD returns the same headers as GET but no body."""
        self.handler.path = f"/audio/{self.mock_track['id']}"
        self.handler.headers = {}
        self.handler.wfile = BytesIO()
        self.handler.do_HEAD()

        self.assertEqual(self.handler._status_code, 200)
        self.assertEqual(self.handler.headers_sent['Content-Length'], '1000')
        self.assertEqual(self.handler.headers_sent['Accept-Ranges'], 'bytes')
        body = self.handler.wfile.getvalue().split(b'\r\n\r\n', 1)[1]
        self.assertEqual(body, b'')

    def test_head_audio_range_request_returns_range_headers_without_body(self):
        """HEAD with a Range header returns 206 headers and no body."""
        self.handler.path = f"/audio/{self.mock_track['id']}"
        self.handler.headers = {'Range': 'bytes=0-99'}
        self.handler.wfile = BytesIO()
        self.handler.do_HEAD()

        self.assertEqual(self.handler._status_code, 206)
        self.assertEqual(self.handler.headers_sent['Content-Range'], 'bytes 0-99/1000')
        self.assertEqual(self.handler.headers_sent['Content-Length'], '100')
        body = self.handler.wfile.getvalue().split(b'\r\n\r\n', 1)[1]
        self.assertEqual(body, b'')

    def test_invalid_range_response_has_zero_content_length(self):
        """416 responses carry an explicit Content-Length of 0."""
        self._create_range_request("bytes=200-100")
        self._get_response()

        self.assertEqual(self.handler._status_code, 416)
        self.assertEqual(self.handler.headers_sent['Content-Length'], '0')

    def test_range_unit_is_case_insensitive(self):
        """The bytes range unit is matched case-insensitively."""
        self._create_range_request("Bytes=0-99")
        response_body = self._get_response()

        self.assertEqual(self.handler._status_code, 206)
        self.assertEqual(len(response_body), 100)

    def test_audio_file_closed_when_header_write_fails_unexpectedly(self):
        """An unexpected error while sending audio headers still closes the file."""
        class TrackingFile:
            def __init__(self, fh):
                self.fh = fh
                self.closed = False

            def seek(self, offset):
                return self.fh.seek(offset)

            def read(self, size=-1):
                return self.fh.read(size)

            def close(self):
                self.closed = True
                return self.fh.close()

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.close()
                return False

        class FailingWfile(BytesIO):
            def write(self, data):
                raise RuntimeError("unexpected write failure")

        tracking = TrackingFile(Path(self.test_file_path).open("rb"))
        self.handler.path = f"/audio/{self.mock_track['id']}"
        self.handler.headers = {}
        self.handler.wfile = FailingWfile()

        with patch.object(Path, "open", return_value=tracking):
            with self.assertRaises(RuntimeError):
                self.handler.do_GET()

        self.assertTrue(tracking.closed)

    def test_stalled_client_timeout_during_audio_write_does_not_raise(self):
        """A socket timeout while sending audio is treated as a disconnect."""
        class FailingWfile(BytesIO):
            def write(self, data):
                raise TimeoutError("timed out")

        self.handler.path = f"/audio/{self.mock_track['id']}"
        self.handler.headers = {}
        self.handler.wfile = FailingWfile()

        self.handler.do_GET()


class TestSymlinkProtectionIntegration(unittest.TestCase):
    """Integration test for symlink protection blocking access to files outside music directories."""

    def setUp(self):
        """Set up test fixtures with a temporary file outside music directories."""
        # Create a temporary directory outside configured music directories
        self.test_dir = tempfile.TemporaryDirectory()
        self.test_file_path = Path(self.test_dir.name) / "test.mp3"

        # Create a test file with known content
        with open(self.test_file_path, 'wb') as f:
            f.write(b'a' * 1000)  # 1000 bytes of 'a'

        # Create a mock track for this file
        self.mock_track = {
            "id": "test-track-outside",
            "title": "Test Track Outside",
            "artist": "Test Artist",
            "album": "Test Album",
            "path": self.test_file_path.resolve(),
            "format": "mp3",
            "codec": "mp3",
            "container": "mp3",
            "sampleRate": 44100,
            "bitDepth": 16,
            "bitrate": 320,
        }

        # Patch the TRACKS global in server module to return our mock track
        self.track_patch = patch.object(server, 'TRACKS', [self.mock_track])
        self.track_patch.start()
        # Also patch TRACKS_BY_ID for get_track_by_id() lookups
        self.tracks_by_id_patch = patch.object(server, 'TRACKS_BY_ID', {self.mock_track["id"]: self.mock_track})
        self.tracks_by_id_patch.start()

        # Create a handler instance for testing
        self.handler = server.Handler(
            request=MockHTTPRequest(),
            client_address=('127.0.0.1', 8080),
            server=Mock()
        )

        self.handler.requestline = ''
        self.handler.raw_requestline = b''
        self.handler.request_version = 'HTTP/1.1'

        self.handler._status_code = 200
        self.handler.headers_sent = {}
        # Override the wfile to capture output
        self.handler.wfile = BytesIO()

    def tearDown(self):
        """Clean up test fixtures."""
        self.track_patch.stop()
        self.tracks_by_id_patch.stop()
        self.test_dir.cleanup()

    def _create_range_request(self, range_value=None):
        """Create a mock request with optional Range header."""
        self.handler.request = MockHTTPRequest()
        self.handler.headers = {}
        if range_value is not None:
            self.handler.headers['Range'] = range_value
        self.handler.path = f"/audio/{self.mock_track['id']}"

    def _get_response(self):
        """Execute the handler's do_GET method and return the response."""
        self.handler.wfile = BytesIO()
        self.handler.do_GET()

        response_data = self.handler.wfile.getvalue()

        # Find the end of headers (blank line)
        header_end = response_data.find(b'\r\n\r\n')
        if header_end == -1:
            # No headers found, return everything as body
            return response_data

        return response_data[header_end + 4:]

    def test_outside_path_blocked_normal_range(self):
        """Test that a file outside music directories is blocked for normal range request."""
        self._create_range_request("bytes=0-99")
        response_body = self._get_response()
        # Should be blocked by symlink protection, returning 404
        self.assertEqual(self.handler._status_code, 404)

    def test_outside_path_blocked_open_ended_range(self):
        """Test that a file outside music directories is blocked for open-ended range request."""
        self._create_range_request("bytes=500-")
        response_body = self._get_response()
        self.assertEqual(self.handler._status_code, 404)

    def test_outside_path_blocked_suffix_range(self):
        """Test that a file outside music directories is blocked for suffix range request."""
        self._create_range_request("bytes=-100")
        response_body = self._get_response()
        self.assertEqual(self.handler._status_code, 404)

    def test_outside_path_blocked_invalid_range(self):
        """Test that a file outside music directories is blocked for invalid range request."""
        self._create_range_request("bytes=200-100")
        self._get_response()
        self.assertEqual(self.handler._status_code, 404)

    def test_outside_path_blocked_out_of_bounds_range(self):
        """Test that a file outside music directories is blocked for out-of-bounds range request."""
        self._create_range_request("bytes=2000-3000")
        self._get_response()
        self.assertEqual(self.handler._status_code, 404)

    def test_outside_path_blocked_zero_length_file_range(self):
        """Test that a zero-length file outside music directories is blocked."""

        zero_file_path = Path(self.test_dir.name) / "zero.mp3"
        zero_file_path.touch()


        zero_track = self.mock_track.copy()
        zero_track["id"] = "zero-track-outside"
        zero_track["path"] = zero_file_path.resolve()


        server.TRACKS = [zero_track]
        server.TRACKS_BY_ID = {zero_track["id"]: zero_track}

        self.handler.path = f"/audio/{zero_track['id']}"
        self.handler.headers = {"Range": "bytes=0-0"}

        # Process the request to get the response
        self._get_response()


        self.assertEqual(self.handler._status_code, 404)

    def test_outside_path_blocked_zero_length_file_without_range(self):
        """Test that a zero-length file outside music directories without range is blocked."""
        zero_file_path = Path(self.test_dir.name) / "zero_empty.mp3"
        zero_file_path.touch()

        zero_track = self.mock_track.copy()
        zero_track["id"] = "zero-empty-track-outside"
        zero_track["path"] = zero_file_path.resolve()

        server.TRACKS = [zero_track]
        server.TRACKS_BY_ID = {zero_track["id"]: zero_track}

        self.handler.path = f"/audio/{zero_track['id']}"
        self.handler.headers = {}

        response_body = self._get_response()

        self.assertEqual(self.handler._status_code, 404)

    def test_symlink_inside_music_dir_pointing_outside_blocked_via_audio_endpoint(self):
        """Test that a symlink inside an allowed music directory pointing to a file outside is blocked via audio endpoint."""
        with tempfile.TemporaryDirectory() as music_dir:
            music_dir_path = Path(music_dir)
            with tempfile.TemporaryDirectory() as outside_dir:
                outside_dir_path = Path(outside_dir)

                target_file = outside_dir_path / "target.mp3"
                target_file.write_bytes(b'a' * 1000)
                # Inside the music directory, create a symlink pointing to the target file
                symlink_path = music_dir_path / "link.mp3"
                try:
                    os.symlink(target_file, symlink_path)
                except OSError as e:
                    self.skipTest(f"Cannot create symlink: {e}")
                else:
                    # Backup original SETTINGS and TRACKS
                    original_settings = server.SETTINGS.copy()
                    original_tracks = server.TRACKS
                    original_tracks_by_id = server.TRACKS_BY_ID
                    try:

                        server.SETTINGS = {
                            **server.SETTINGS,
                            "music_dirs": [music_dir_path]
                        }
                        # The scanner rejects outside-pointing symlinks at scan
                        # time (covered by the scanner tests), so build the
                        # track the way the scanner would store it — with the
                        # resolved target path — and check the endpoint itself
                        # also refuses it.
                        track = {
                            "id": "symlink-outside-track",
                            "title": "Target",
                            "artist": "Artist",
                            "album": "Album",
                            "path": symlink_path.resolve(),
                            "format": "mp3",
                            "codec": "mp3",
                            "container": "mp3",
                            "sampleRate": 44100,
                            "bitDepth": 16,
                            "bitrate": 320,
                        }
                        server.TRACKS = [track]
                        server.TRACKS_BY_ID = {track["id"]: track}

                        handler = server.Handler(
                            request=MockHTTPRequest(),
                            client_address=('127.0.0.1', 8080),
                            server=Mock()
                        )
                        handler.requestline = ''
                        handler.raw_requestline = b''
                        handler.request_version = 'HTTP/1.1'
                        handler._status_code = 200
                        handler.headers_sent = {}
                        handler.wfile = BytesIO()
                        # Make a request to the audio endpoint for this track
                        handler.path = f"/audio/{track['id']}"
                        handler.headers = {}
                        # Process the request
                        handler.do_GET()
                        # Should be blocked because the resolved path is outside music directories
                        self.assertEqual(handler._status_code, 404)
                    finally:
                        # Restore SETTINGS and TRACKS
                        server.SETTINGS = original_settings
                        server.TRACKS = original_tracks
                        server.TRACKS_BY_ID = original_tracks_by_id


class TestTimeout(unittest.TestCase):
    """Test socket timeout behavior for slow-client protection."""

    def test_handler_has_timeout_attribute(self):
        """Test that Handler class has timeout attribute set."""
        self.assertEqual(server.Handler.timeout, 30)

    def test_audio_route_keeps_timeout(self):
        """Test that audio route keeps inactivity timeout for slow-client protection.

        Socket timeout is an inactivity timeout, not a total transfer duration limit.
        It resets on each successful write, so normal audio streaming (even slow)
        will not hit the timeout. Only stalled clients that stop receiving data
        will be disconnected after 30s of inactivity.
        """
        # Create a temporary directory with a test audio file
        test_dir = tempfile.TemporaryDirectory()
        test_file_path = Path(test_dir.name) / "test.mp3"
        with open(test_file_path, 'wb') as f:
            f.write(b'a' * 1000)  # 1000 bytes of 'a'

        mock_track = {
            "id": "test-track-id",
            "title": "Test Track",
            "artist": "Test Artist",
            "album": "Test Album",
            "path": test_file_path.resolve(),
            "format": "mp3",
            "codec": "mp3",
            "container": "mp3",
            "sampleRate": 44100,
            "bitDepth": 16,
            "bitrate": 320
        }

        original_settings = server.SETTINGS.copy()
        server.SETTINGS = {
            **server.SETTINGS,
            "music_dirs": list(server.SETTINGS["music_dirs"]) + [Path(test_dir.name).expanduser()]
        }

        try:
            # Patch the TRACKS global
            track_patch = patch.object(server, 'TRACKS', [mock_track])
            track_patch.start()
            tracks_by_id_patch = patch.object(server, 'TRACKS_BY_ID', {mock_track["id"]: mock_track})
            tracks_by_id_patch.start()

            handler = server.Handler(
                request=MockHTTPRequest(),
                client_address=('127.0.0.1', 8080),
                server=Mock()
            )
            handler.requestline = ''
            handler.raw_requestline = b''
            handler.request_version = 'HTTP/1.1'
            handler._status_code = 200
            handler.headers_sent = {}
            handler.wfile = BytesIO()
            handler.path = f"/audio/{mock_track['id']}"
            handler.headers = {}

            # Track if settimeout(None) was called on the request
            settimeout_calls = []
            original_settimeout = handler.request.settimeout
            def mock_settimeout(value):
                settimeout_calls.append(value)
                original_settimeout(value)
            handler.request.settimeout = mock_settimeout

            handler.do_GET()

            # Verify that settimeout(None) was NOT called for audio streaming
            # The inactivity timeout should remain active to protect against stalled clients
            self.assertNotIn(None, settimeout_calls, "Audio route should NOT disable timeout; inactivity timeout protects against stalled clients")

            track_patch.stop()
            tracks_by_id_patch.stop()
        finally:
            server.SETTINGS = original_settings
            test_dir.cleanup()

    def test_non_audio_routes_keep_timeout(self):
        """Test that non-audio routes keep the default timeout."""
        handler = server.Handler(
            request=MockHTTPRequest(),
            client_address=('127.0.0.1', 8080),
            server=Mock()
        )
        handler.requestline = ''
        handler.raw_requestline = b''
        handler.request_version = 'HTTP/1.1'
        handler._status_code = 200
        handler.headers_sent = {}
        handler.wfile = BytesIO()
        handler.path = "/search?q=test"
        handler.headers = {}

        # Track if settimeout was called with non-None value
        settimeout_calls = []
        original_settimeout = handler.request.settimeout
        def mock_settimeout(value):
            settimeout_calls.append(value)
            original_settimeout(value)
        handler.request.settimeout = mock_settimeout

        handler.do_GET()

        # For non-audio routes, the default timeout (30) is set during setup
        # Note: The BaseHTTPRequestHandler.setup() calls settimeout(self.timeout) which is 30
        # We can't easily test this without a real socket, but we can verify the class attribute
        self.assertEqual(server.Handler.timeout, 30)

        # Both audio and non-audio routes use the same inactivity timeout