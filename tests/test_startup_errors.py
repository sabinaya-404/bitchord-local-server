import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import src.server as server


class TestCreateServerErrors(unittest.TestCase):
    def setUp(self):
        self.original_settings = server.SETTINGS

    def tearDown(self):
        server.SETTINGS = self.original_settings

    def test_port_already_in_use_gives_friendly_message(self):
        with socket.socket() as held:
            held.bind(("127.0.0.1", 0))
            held.listen()
            port = held.getsockname()[1]
            server.SETTINGS = {**self.original_settings, "host": "127.0.0.1", "port": port}

            with self.assertRaises(SystemExit) as cm:
                server.create_server()

        self.assertTrue(cm.exception.code)
        self.assertIn("already in use", str(cm.exception))

    def test_invalid_bind_address_gives_friendly_message(self):
        server.SETTINGS = {
            **self.original_settings,
            "host": "256.256.256.256",
            "port": 8765,
        }

        with self.assertRaises(SystemExit) as cm:
            server.create_server()

        self.assertTrue(cm.exception.code)
        self.assertIn("host", str(cm.exception).lower())

    def test_scan_failure_at_startup_gives_friendly_message(self):
        with patch.object(
            server, "scan_music", side_effect=PermissionError(13, "Permission denied")
        ):
            with self.assertRaises(SystemExit) as cm:
                server.main()

        message = str(cm.exception).lower()
        self.assertIn("music", message)
        self.assertIn("music_dirs", message)


class TestImportWithMalformedConfig(unittest.TestCase):
    def test_import_exits_cleanly_with_friendly_message(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            bad_config = Path(tmpdir) / "config.json"
            bad_config.write_text("{not json", encoding="utf-8")
            code = (
                "import sys; from pathlib import Path; "
                "import src.config as c; c.CONFIG_PATH = Path(sys.argv[1]); "
                "import src.server"
            )
            result = subprocess.run(
                [sys.executable, "-c", code, str(bad_config)],
                cwd=Path(__file__).parent.parent,
                capture_output=True,
                text=True,
                timeout=60,
            )

        self.assertNotEqual(result.returncode, 0)
        combined = result.stdout + result.stderr
        self.assertIn("forward slashes", combined)
        self.assertNotIn("Traceback", combined)


if __name__ == "__main__":
    unittest.main()
