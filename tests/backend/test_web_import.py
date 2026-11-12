"""Network-boundary tests for source fidelity, caption selection and safe fetching."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.append(str(Path(__file__).resolve().parents[2] / "apps/backend"))
from schemas.imports import SourceImport
from services import web_import as web


VTT = """WEBVTT

00:00:00.000 --> 00:00:02.000
<c>Guten Morgen</c>

00:00:01.500 --> 00:00:04.000
Guten Morgen aus München.

00:00:05.000 --> 00:00:06.000
München.
"""


class WebImportTests(unittest.TestCase):
    def test_rolling_captions_overlap_but_separate_repetitions_survive(self):
        text, cues = web.parse_vtt(VTT)
        self.assertEqual(text, "Guten Morgen aus München. München.")
        self.assertEqual(len(cues), 3)
        self.assertEqual(cues[1].text, "Guten Morgen aus München.")
        self.assertEqual(cues[1].start, 1.5)

    def test_contiguous_genuine_repetition_and_long_pause_are_preserved(self):
        text, _ = web.parse_vtt("WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nJa.\n\n00:00:01.000 --> 00:00:02.000\nJa.\n\n00:00:04.000 --> 00:00:05.000\nWeiter.\n")
        self.assertEqual(text, "Ja. Ja.\n\nWeiter.")

    def test_vtt_entities_multiline_and_timestamp_tags(self):
        text, _ = web.parse_vtt("WEBVTT\n\n00:00:01.000 --> 00:00:03.000 align:start\n<00:00:01.000>Er sagt: &quot;Ja&quot;\nund geht.\n")
        self.assertEqual(text, 'Er sagt: "Ja" und geht.')
        with self.assertRaises(web.CaptionError):
            web.parse_vtt("WEBVTT")
        with self.assertRaises(web.CaptionError):
            web.parse_vtt("WEBVTT\n\n00:00:03.000 --> 00:00:01.000\nHallo\n")

    def test_reported_touching_redraws_are_removed_and_pause_forms_paragraph(self):
        fixture = Path(__file__).resolve().parents[1] / "fixtures/captions/youtube-rolling.vtt"
        text, cues = web.parse_vtt(fixture.read_text())
        self.assertEqual(text, "Eines der wichtigsten und wertvollsten Unternehmen der Welt steckt in der Krise. Ein Test.\n\nDer nächste Absatz.")
        self.assertEqual(text.count("Eines der wichtigsten und wertvollsten"), 1)
        self.assertEqual(len(cues), 7)
        self.assertEqual(cues[0].text, "[musik]")
        self.assertIn("Eines der wichtigsten und wertvollsten Unternehmen", cues[3].text)

    def test_rolling_redraws_preserve_newly_spoken_identical_bottom_line(self):
        vtt = "WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nJa,<00:00:00.200><c> wirklich.</c>\n\n00:00:01.000 --> 00:00:01.010\nJa, wirklich.\n\n00:00:01.010 --> 00:00:02.000\nJa, wirklich.\nJa,<00:00:01.200><c> wirklich.</c>\n"
        text, _ = web.parse_vtt(vtt)
        self.assertEqual(text, "Ja, wirklich. Ja, wirklich.")

    def test_sound_markers_removed_without_removing_bracketed_words(self):
        vtt = "WEBVTT\n\n00:00:00.000 --> 00:00:01.000\n[music] [Applaus]\n\n00:00:02.000 --> 00:00:03.000\nDas [Beispiel] bleibt [musik] hier.\n"
        text, cues = web.parse_vtt(vtt)
        self.assertEqual(text, "Das [Beispiel] bleibt hier.")
        self.assertIn("[musik]", cues[-1].text)
        with self.assertRaises(web.CaptionError):
            web.parse_vtt("WEBVTT\n\n00:00:00.000 --> 00:00:01.000\n[musik]\n")

    def test_long_unpunctuated_speech_gets_bounded_paragraphs_without_rewriting(self):
        words = [f"Wort{index}" for index in range(310)]
        text, _ = web.parse_vtt("WEBVTT\n\n00:00:00.000 --> 00:01:00.000\n" + " ".join(words) + "\n")
        self.assertEqual(text.split(), words)
        self.assertGreaterEqual(len(text.split("\n\n")), 3)
        self.assertLessEqual(max(len(p.split()) for p in text.split("\n\n")), 140)

    def test_speaker_changes_form_paragraphs_and_crlf_is_supported(self):
        vtt = "WEBVTT\n\n00:00:00.000 --> 00:00:01.000\n<v Anna>Guten Morgen.</v>\n\n00:00:01.000 --> 00:00:02.000\n<v Ben>Hallo Anna.</v>\n"
        text, _ = web.parse_vtt(vtt.replace("\n", "\r\n"))
        self.assertEqual(text, "Guten Morgen.\n\nHallo Anna.")

    def test_video_urls_are_canonicalized_and_channels_rejected(self):
        for url in ["https://youtu.be/abcdefghijk?t=2", "https://www.youtube.com/watch?v=abcdefghijk&list=ignored", "https://youtube.com/shorts/abcdefghijk"]:
            self.assertEqual(web.video_id(url), "abcdefghijk")
        for url in ["https://www.youtube.com/@sueddeutsche/videos", "https://youtube.com/playlist?list=x", "https://youtube.com.evil.test/watch?v=abcdefghijk"]:
            with self.assertRaises(web.ImportFailure):
                web.video_id(url)

    def test_private_and_mixed_destinations_rejected_before_connection(self):
        for ips in [["127.0.0.1"], ["::1"], ["169.254.169.254"], ["93.184.216.34", "10.0.0.1"]]:
            answers = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443)) for ip in ips]
            with patch.object(web.socket, "getaddrinfo", return_value=answers), self.assertRaises(web.ImportFailure):
                web.public_url("https://article.test/news")
        for url in ["http://example.com", "file:///etc/passwd", "https://user:pass@example.com", "https://example.com:8000"]:
            with self.assertRaises(web.ImportFailure):
                web.preview_url(url, "German")

    def test_redirect_is_revalidated(self):
        response = Mock(status=302)
        response.getheader.return_value = "https://127.0.0.1/private"
        connection = Mock()
        connection.getresponse.return_value = response
        with patch.object(web, "public_url", side_effect=[("example.com", "93.184.216.34"), web.ImportFailure("private")]) as validate, patch.object(web, "PinnedHTTPS", return_value=connection):
            with self.assertRaisesRegex(web.ImportFailure, "private"):
                web.fetch_page("https://example.com/article")
            self.assertEqual(validate.call_count, 2)
            connection.close.assert_called_once()

    def test_connection_pins_ip_and_uses_original_hostname_for_tls(self):
        context, raw = Mock(), Mock()
        with patch.object(web.ssl, "create_default_context", return_value=context), patch.object(web.socket, "create_connection", return_value=raw) as connect:
            client = web.PinnedHTTPS("example.com", "93.184.216.34")
            client.connect()
            connect.assert_called_once_with(("93.184.216.34", 443), timeout=15)
            context.wrap_socket.assert_called_once_with(raw, server_hostname="example.com")

    def test_article_extracts_metadata_and_body_without_navigation(self):
        body = ('<html lang="de-DE"><head><meta property="og:title" content="Die Nachricht"><meta name="author" content="Redaktion"></head><body><nav>MENÜ</nav><article><h1>Title</h1><p>' + 'Dies ist eine Nachricht. ' * 8 + '</p><aside>Werbung</aside><p>Ein <em>zweiter</em> Absatz.</p><script>evil()</script></article></body></html>').encode()
        with patch.object(web, "fetch_page", return_value=("https://example.com/final", body, "utf-8")):
            preview = web.article_preview("https://example.com/start")
        self.assertEqual(preview.source.title, "Die Nachricht")
        self.assertEqual(preview.source.language, "German")
        self.assertEqual(preview.source.author, "Redaktion")
        self.assertIn("\n\nEin zweiter Absatz.", preview.text)
        self.assertNotIn("Werbung", preview.text)
        self.assertNotIn("MENÜ", preview.text)
        self.assertEqual(preview.source.original_text, preview.text)

    def test_unreadable_article_and_non_html_are_actionable(self):
        with patch.object(web, "fetch_page", return_value=("https://example.com", b"<html>Subscribe</html>", "utf-8")), self.assertRaises(web.ImportFailure):
            web.article_preview("https://example.com")
        response = Mock(status=200)
        response.getheader.return_value = "application/pdf"
        connection = Mock()
        connection.getresponse.return_value = response
        with patch.object(web, "public_url", return_value=("example.com", "93.184.216.34")), patch.object(web, "PinnedHTTPS", return_value=connection), self.assertRaisesRegex(web.ImportFailure, "not an HTML"):
            web.fetch_page("https://example.com")

    def test_youtube_prefers_manual_and_retains_raw_cues(self):
        calls = []
        def run(arguments, directory):
            calls.append(arguments)
            if "--dump-single-json" in arguments:
                return json.dumps({"title": "News", "channel": "SZ", "language": "de", "subtitles": {"de": [{}]}, "automatic_captions": {"de-orig": [{}]}})
            (Path(directory) / "captions.de.vtt").write_text(VTT)
            return ""
        with patch.object(web, "run_ytdlp", side_effect=run):
            preview = web.youtube_preview("https://youtu.be/abcdefghijk", "German")
        self.assertEqual(preview.source.caption_type, "manual")
        self.assertIn("--write-subs", calls[1])
        self.assertIn("--skip-download", calls[1])
        self.assertEqual(preview.source.url, "https://www.youtube.com/watch?v=abcdefghijk")
        self.assertEqual(preview.source.cues[1].text, "Guten Morgen aus München.")

    def test_youtube_automatic_original_only_and_no_translated_substitution(self):
        def run(arguments, directory):
            if "--dump-single-json" in arguments:
                return json.dumps({"automatic_captions": {"de-orig": [{}], "en": [{}]}})
            (Path(directory) / "captions.de-orig.vtt").write_text(VTT)
            return ""
        with patch.object(web, "run_ytdlp", side_effect=run):
            preview = web.youtube_preview("https://youtu.be/abcdefghijk", "German")
            self.assertEqual(preview.source.caption_type, "automatic")
            with self.assertRaisesRegex(web.ImportFailure, "No original English"):
                web.youtube_preview("https://youtu.be/abcdefghijk", "English")

    def test_cli_uses_no_config_no_cookies_no_media_and_handles_timeout(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"YTDLP_PATH": sys.executable}):
            with patch.object(web.subprocess, "run") as run:
                web.run_ytdlp(["--skip-download", "--", "https://youtube.com/watch?v=abcdefghijk"], directory)
                args = run.call_args.args[0]
                self.assertIn("--ignore-config", args)
                self.assertIn("--no-playlist", args)
                self.assertNotIn("--cookies-from-browser", args)
                self.assertNotIn("shell", run.call_args.kwargs)
            with patch.object(web.subprocess, "run", side_effect=subprocess.TimeoutExpired("yt-dlp", 60)), self.assertRaisesRegex(web.ImportFailure, "too long"):
                web.run_ytdlp([], directory)
        with patch.dict(os.environ, {"YTDLP_PATH": ""}), tempfile.TemporaryDirectory() as directory, self.assertRaisesRegex(web.ImportFailure, "YTDLP_PATH"):
            web.run_ytdlp([], directory)

    def test_invalid_charset_is_recoverable_and_import_slot_is_released(self):
        with patch.object(web, "fetch_page", return_value=("https://example.com", b"x", "invalid-charset")), self.assertRaisesRegex(web.ImportFailure, "Could not read"):
            web.preview_url("https://example.com", "German")
        self.assertTrue(web._SLOTS.acquire(blocking=False))
        self.assertTrue(web._SLOTS.acquire(blocking=False))
        try:
            with self.assertRaisesRegex(web.ImportFailure, "Other imports"):
                web.preview_url("https://example.com", "German")
        finally:
            web._SLOTS.release()
            web._SLOTS.release()

    def test_source_link_cannot_execute_script(self):
        with self.assertRaises(ValueError):
            SourceImport(url="javascript:alert(1)", kind="article", original_text="x")
