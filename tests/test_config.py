import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import src.config as config


class TestLoadSettings(unittest.TestCase):
    def _load_with_config(self, data):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = Path(tmpdir) / "config.json"
            config_path.write_text(json.dumps(data), encoding="utf-8")
            with patch.object(config, "CONFIG_PATH", config_path):
                return config.load_settings()

    def _load_with_missing_config(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            missing_path = Path(tmpdir) / "config.json"
            with patch.object(config, "CONFIG_PATH", missing_path):
                return config.load_settings()

    def test_missing_config_uses_defaults(self):
        settings = self._load_with_missing_config()

        self.assertEqual(settings["music_dirs"], [Path.home() / "Music"])
        self.assertEqual(settings["host"], "127.0.0.1")
        self.assertEqual(settings["port"], 8765)
        self.assertEqual(settings["base_url"], "http://127.0.0.1:8765")
        self.assertEqual(settings["refresh_interval_minutes"], 0)

    def test_valid_config_is_parsed_and_expanded(self):
        settings = self._load_with_config(
            {
                "music_dirs": ["~/Music", "/srv/music"],
                "host": "127.0.0.1",
                "port": 9000,
                "base_url": "https://example.invalid/",
            }
        )

        self.assertEqual(settings["music_dirs"][0], Path.home() / "Music")
        self.assertEqual(len(settings["music_dirs"]), 2)
        self.assertEqual(settings["host"], "127.0.0.1")
        self.assertEqual(settings["port"], 9000)
        # Trailing slash is stripped so URL joins stay well-formed.
        self.assertEqual(settings["base_url"], "https://example.invalid")

    def test_default_base_url_uses_configured_port(self):
        settings = self._load_with_config({"port": 9123})

        self.assertEqual(settings["base_url"], "http://127.0.0.1:9123")

    def test_music_dirs_must_be_a_list_of_non_empty_strings(self):
        for bad_value in ["~/Music", [123], [""], ["  "], [None]]:
            with self.subTest(music_dirs=bad_value):
                with self.assertRaises(ValueError):
                    self._load_with_config({"music_dirs": bad_value})

    def test_host_must_be_a_non_empty_string(self):
        for bad_value in ["", "  ", 123, None]:
            with self.subTest(host=bad_value):
                with self.assertRaises(ValueError):
                    self._load_with_config({"host": bad_value})

    def test_port_must_be_an_int_in_range(self):
        for bad_value in [0, -1, 65536, "8765", 8765.0, True, None]:
            with self.subTest(port=bad_value):
                with self.assertRaises(ValueError):
                    self._load_with_config({"port": bad_value})

    def test_base_url_must_be_an_http_url(self):
        for bad_value in [
            "ftp://example.invalid", "127.0.0.1:8765", 123, None,
            "http-invalid", "https://", "http://", "http://:8765",
            "http://example.com:99999",
        ]:
            with self.subTest(base_url=bad_value):
                with self.assertRaises(ValueError):
                    self._load_with_config({"base_url": bad_value})

    def test_refresh_interval_minutes_parsed_and_validated(self):
        settings = self._load_with_config({"refresh_interval_minutes": 15})
        self.assertEqual(settings["refresh_interval_minutes"], 15)

        for bad_value in [-1, "15", 1.5, True, None]:
            with self.subTest(refresh_interval_minutes=bad_value):
                with self.assertRaises(ValueError):
                    self._load_with_config(
                        {"refresh_interval_minutes": bad_value}
                    )

    def test_malformed_json_raises_value_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = Path(tmpdir) / "config.json"
            config_path.write_text("{not json", encoding="utf-8")
            with patch.object(config, "CONFIG_PATH", config_path):
                with self.assertRaises(ValueError) as cm:
                    config.load_settings()
            message = str(cm.exception)
            self.assertIn("config.json", message)
            self.assertIn("JSON", message)
            self.assertIn("forward slashes", message)

    def test_windows_backslash_path_in_json_gives_friendly_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = Path(tmpdir) / "config.json"
            config_path.write_text(r'{"music_dirs": ["D:\Music"]}', encoding="utf-8")
            with patch.object(config, "CONFIG_PATH", config_path):
                with self.assertRaises(ValueError) as cm:
                    config.load_settings()
            self.assertIn("forward slashes", str(cm.exception))
            self.assertIn("C:/Music", str(cm.exception))

    def test_non_object_json_gives_friendly_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = Path(tmpdir) / "config.json"
            config_path.write_text('["not", "an", "object"]', encoding="utf-8")
            with patch.object(config, "CONFIG_PATH", config_path):
                with self.assertRaises(ValueError) as cm:
                    config.load_settings()
            self.assertIn("JSON object", str(cm.exception))

    def test_unreadable_config_path_gives_friendly_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(config, "CONFIG_PATH", Path(tmpdir)):
                with self.assertRaises(ValueError) as cm:
                    config.load_settings()
            self.assertIn("Could not read", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
