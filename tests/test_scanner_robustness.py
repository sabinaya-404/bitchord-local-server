import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.scanner import get_artwork_for_track, scan_music

STRICT_EXTENSIONS = [".flac", ".wav", ".ogg", ".opus", ".wma", ".aiff", ".aac"]


class TestScanSkipsCorruptFiles(unittest.TestCase):
    def test_corrupt_files_are_skipped_and_valid_files_still_scanned(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            music_dir = Path(tmpdir)
            for ext in STRICT_EXTENSIONS:
                (music_dir / f"corrupt{ext}").write_bytes(b"x" * 2000)
            (music_dir / "good.mp3").write_bytes(b"x" * 100)

            tracks = scan_music([music_dir])

            self.assertEqual(len(tracks), 1)
            self.assertEqual(tracks[0]["title"], "good")

    def test_zero_byte_files_are_skipped(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            music_dir = Path(tmpdir)
            (music_dir / "empty.flac").write_bytes(b"")
            (music_dir / "good.mp3").write_bytes(b"x" * 100)

            tracks = scan_music([music_dir])

            self.assertEqual(len(tracks), 1)
            self.assertEqual(tracks[0]["title"], "good")

    def test_artwork_for_corrupt_file_returns_none_instead_of_raising(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            corrupt_path = Path(tmpdir) / "corrupt.wav"
            corrupt_path.write_bytes(b"x" * 2000)

            result = get_artwork_for_track({"id": "t1", "path": corrupt_path})

            self.assertEqual(result, (None, None))


class TestMissingMusicDirectory(unittest.TestCase):
    def test_missing_directory_logs_warning_and_returns_no_tracks(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            missing = Path(tmpdir) / "does-not-exist"

            with self.assertLogs(level="WARNING") as logs:
                tracks = scan_music([missing])

            self.assertEqual(tracks, [])
            self.assertTrue(any("not found" in message for message in logs.output))


class TestScanDeduplication(unittest.TestCase):
    def test_same_directory_listed_twice_yields_one_track(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            music_dir = Path(tmpdir)
            (music_dir / "a.mp3").write_bytes(b"x" * 100)

            tracks = scan_music([music_dir, music_dir])

            self.assertEqual(len(tracks), 1)

    def test_overlapping_parent_and_child_directories_yield_no_duplicates(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            music_dir = Path(tmpdir)
            (music_dir / "a.mp3").write_bytes(b"x" * 100)
            sub_dir = music_dir / "sub"
            sub_dir.mkdir()
            (sub_dir / "b.mp3").write_bytes(b"y" * 100)

            tracks = scan_music([music_dir, sub_dir])

            self.assertEqual(len(tracks), 2)
            self.assertEqual(len({t["id"] for t in tracks}), 2)


if __name__ == "__main__":
    unittest.main()
