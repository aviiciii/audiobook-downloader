"""Offline regression tests for download retries and completion reporting."""

import io
import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from rich.console import Console

import main


class DownloadTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.output = io.StringIO()
        self.console = Console(file=self.output, width=200, color_system=None)
        self.book = {
            "title": "Test Book",
            "site": "goldenaudiobook.net",
            "chapters": [
                {"title": f"Chapter {i:03}", "url": f"https://example.test/{i}"}
                for i in (1, 2)
            ],
        }
        self.book_dir = self.root / "Audiobooks" / "Test Book"
        self.progress = MagicMock()
        self.progress.__enter__.return_value = self.progress
        self.progress.log.side_effect = self.console.print
        for target, replacement in (
            ("main.os.getcwd", lambda: str(self.root)),
            ("main.console", self.console),
            ("main.Progress", lambda: self.progress),
            ("main.time.sleep", MagicMock()),
        ):
            patcher = patch(target, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def write_part(session, url, path, headers):
        Path(path).write_bytes(b"audio data")

    def test_retries_failed_part_before_next_part(self):
        calls = []

        def download(session, url, path, headers):
            calls.append(url)
            Path(path).write_bytes(b"partial" if len(calls) == 1 else b"audio data")
            if len(calls) == 1:
                raise main.requests.ConnectionError("connection lost")

        with patch("main.download_chapters_session", side_effect=download):
            self.assertTrue(main.download_and_tag_audiobook(self.book))
        self.assertEqual(
            calls,
            [
                "https://example.test/1",
                "https://example.test/1",
                "https://example.test/2",
            ],
        )
        self.assertEqual(len(list(self.book_dir.glob("*.mp3"))), 2)
        self.assertEqual(self.output.getvalue().count("Completed Chapter 001"), 1)
        self.assertIn("All selected chapters", self.output.getvalue())

    def test_exhaustion_reports_failure_but_downloads_remaining_parts(self):
        def download(session, url, path, headers):
            self.write_part(session, url, path, headers)
            if url.endswith("/1"):
                raise main.requests.ConnectionError("connection lost")

        with patch(
            "main.download_chapters_session", side_effect=download
        ) as downloader:
            self.assertFalse(main.download_and_tag_audiobook(self.book))
        self.assertEqual(downloader.call_count, 6)
        self.assertFalse((self.book_dir / "Chapter 001.mp3").exists())
        self.assertTrue((self.book_dir / "Chapter 002.mp3").exists())
        self.assertFalse(list(self.book_dir.glob("*.partial.mp3")))
        self.assertIn("1/2 chapters failed: Chapter 001", self.output.getvalue())
        self.assertNotIn("Completed Chapter 001", self.output.getvalue())
        self.assertNotIn("All selected chapters", self.output.getvalue())

    def test_tagging_failure_does_not_publish_file(self):
        self.book["chapters"] = self.book["chapters"][:1]
        with (
            patch("main.download_chapters_session", side_effect=self.write_part),
            patch("main.ID3", side_effect=OSError("tagging failed")),
        ):
            self.assertFalse(main.download_and_tag_audiobook(self.book))
        self.assertFalse(list(self.book_dir.glob("*.mp3")))

    def test_empty_download_is_failure(self):
        self.book["chapters"] = self.book["chapters"][:1]
        with patch(
            "main.download_chapters_session",
            side_effect=lambda session, url, path, headers: Path(path).touch(),
        ):
            self.assertFalse(main.download_and_tag_audiobook(self.book))
        self.assertIn("Downloaded audio file is empty", self.output.getvalue())

    def test_existing_downloads_are_skipped(self):
        self.book_dir.mkdir(parents=True)
        for chapter in self.book["chapters"]:
            (self.book_dir / f"{chapter['title']}.mp3").write_bytes(b"existing audio")
        with patch("main.download_chapters_session") as downloader:
            self.assertTrue(main.download_and_tag_audiobook(self.book))
        downloader.assert_not_called()

    def test_tokybook_conversion_failure_preserves_existing_file(self):
        self.book["site"] = "tokybook.com"
        self.book["chapters"] = self.book["chapters"][:1]
        self.book_dir.mkdir(parents=True)
        final = self.book_dir / "Chapter 001.mp3"
        final.write_bytes(b"previous audio")
        with (
            patch.object(main.TokybookScraper, "download_chapter"),
            patch(
                "main.subprocess.run",
                side_effect=subprocess.CalledProcessError(1, "ffmpeg"),
            ) as converter,
        ):
            self.assertFalse(main.download_and_tag_audiobook(self.book))
        self.assertEqual(converter.call_count, 5)
        self.assertEqual(final.read_bytes(), b"previous audio")

    def test_generic_downloader_retries_and_reports_stderr(self):
        self.book["site"] = "bigaudiobooks.net"
        self.book["chapters"] = self.book["chapters"][:1]
        with patch(
            "main.subprocess.run",
            return_value=subprocess.CompletedProcess(
                [], 1, stderr="server unavailable"
            ),
        ) as downloader:
            self.assertFalse(main.download_and_tag_audiobook(self.book))
        self.assertEqual(downloader.call_count, 5)
        self.assertIn("server unavailable", self.output.getvalue())

    def test_generic_downloader_recovers_after_failure(self):
        self.book["site"] = "bigaudiobooks.net"
        self.book["chapters"] = self.book["chapters"][:1]
        self.book_dir.mkdir(parents=True)
        stale = self.book_dir / "Chapter 001.partial.mp3"
        stale.write_bytes(b"interrupted conversion")
        calls = []

        def run(command, **kwargs):
            self.assertFalse(stale.exists())
            calls.append(command)
            if len(calls) == 1:
                return subprocess.CompletedProcess(command, 1, stderr="temporary error")
            template = command[command.index("-o") + 1]
            Path(template.replace("%(ext)s", "mp3")).write_bytes(b"audio data")
            return subprocess.CompletedProcess(command, 0)

        with patch("main.subprocess.run", side_effect=run):
            self.assertTrue(main.download_and_tag_audiobook(self.book))
        self.assertEqual(len(calls), 2)
        self.assertTrue((self.book_dir / "Chapter 001.mp3").exists())

    def test_cli_exit_status_matches_download_result(self):
        for succeeds in (True, False):
            with self.subTest(succeeds=succeeds):
                # Exercise the entry point, including its real download result.
                with (
                    patch.object(
                        main.GoldenAudiobookScraper,
                        "fetch_book_data",
                        return_value=self.book,
                    ),
                    patch("rich.console.Console", return_value=self.console),
                    patch.object(
                        self.console,
                        "input",
                        side_effect=["https://goldenaudiobook.net/book", "n", ""],
                    ),
                    patch("rich.progress.Progress", return_value=self.progress),
                    patch(
                        "subprocess.run",
                        return_value=subprocess.CompletedProcess([], 0),
                    ),
                    patch("requests.Session") as session,
                ):
                    response = (
                        session.return_value.__enter__.return_value.get.return_value.__enter__.return_value
                    )
                    if succeeds:
                        response.iter_content.return_value = [b"audio data"]
                    else:
                        response.raise_for_status.side_effect = (
                            main.requests.ConnectionError("offline")
                        )
                        # Use a separate title so existing files cannot hide failure.
                        self.book["title"] = "Failed Book"
                    with self.assertRaises(SystemExit) as result:
                        runpy.run_path(str(Path(main.__file__)), run_name="__main__")
                self.assertEqual(result.exception.code, 0 if succeeds else 1)

    def test_http_stream_failure_propagates_to_retry_loop(self):
        session = MagicMock()
        response = session.get.return_value.__enter__.return_value

        def chunks(**kwargs):
            yield b"partial audio"
            raise main.requests.ConnectionError("stream interrupted")

        response.iter_content.side_effect = chunks
        with self.assertRaises(main.requests.ConnectionError):
            main.download_chapters_session(
                session, "https://example.test/1", self.root / "part.mp3", {}
            )
        session.get.assert_called_once()

    def test_empty_selection_is_not_success(self):
        self.book["chapters"] = []
        self.assertFalse(main.download_and_tag_audiobook(self.book))


if __name__ == "__main__":
    unittest.main()
