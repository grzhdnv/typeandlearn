"""Bounded, read-only web extraction. Never runs NLP, inference or saves a text."""
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import subprocess
import tempfile
import threading
import time
from typing import Literal
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import BeautifulSoup

from schemas.imports import ImportPreview, SourceImport
from services.caption_text import CaptionError, parse_vtt

MAX_BYTES = 4_000_000
MAX_TEXT = 200_000
LANGUAGES = {"German": "de", "French": "fr", "Italian": "it", "Spanish": "es", "English": "en"}
NAMES = {value: key for key, value in LANGUAGES.items()}
_SLOTS = threading.BoundedSemaphore(2)


class ImportFailure(ValueError):
    """Safe, actionable message for the import screen."""


def public_url(url: str) -> tuple[str, str]:
    """Validate every destination, including redirects, and pin the resolved address."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.port not in (None, 443):
        raise ImportFailure("Use a public HTTPS article or individual YouTube video URL.")
    try:
        addresses = socket.getaddrinfo(parts.hostname, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ImportFailure("Cannot reach this website. Check the URL or paste the text instead.") from exc
    ips = [str(entry[4][0]) for entry in addresses]
    if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):
        raise ImportFailure("Only public websites can be imported.")
    return parts.hostname, ips[0]


class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host: str, address: str):
        self.tls_context = ssl.create_default_context()
        super().__init__(host, timeout=15, context=self.tls_context)
        self.address = address

    def connect(self):
        raw = socket.create_connection((self.address, 443), timeout=self.timeout)
        try:
            self.sock = self.tls_context.wrap_socket(raw, server_hostname=self.host)
        except Exception:
            raw.close()
            raise


def fetch_page(url: str) -> tuple[str, bytes, str]:
    deadline = time.monotonic() + 45
    for _ in range(5):
        host, address = public_url(url)
        parts = urlsplit(url)
        connection = PinnedHTTPS(host, address)
        try:
            connection.request("GET", (parts.path or "/") + ("?" + parts.query if parts.query else ""), headers={
                "User-Agent": "TypeAndLearn/0.1 (article import)", "Accept": "text/html", "Accept-Encoding": "identity",
            })
            response = connection.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                location = response.getheader("Location")
                if not location:
                    raise ImportFailure("The website returned an invalid redirect.")
                url = urljoin(url, location)
                continue
            if response.status != 200:
                raise ImportFailure("This page is unavailable or requires access. Paste the article text instead.")
            if "text/html" not in (response.getheader("Content-Type") or "").lower():
                raise ImportFailure("This URL is not an HTML article. Paste the text instead.")
            if response.getheader("Content-Encoding", "identity") != "identity":
                raise ImportFailure("The page returned an unsupported encoding. Paste the text instead.")
            chunks = bytearray()
            while True:
                if time.monotonic() > deadline:
                    raise ImportFailure("The website took too long. Try again or paste the text.")
                chunk = response.read1(65536)
                if not chunk:
                    break
                chunks.extend(chunk)
                if len(chunks) > MAX_BYTES:
                    raise ImportFailure("The page is too large. Paste a shorter excerpt instead.")
            return url, bytes(chunks), response.headers.get_content_charset() or "utf-8"
        finally:
            connection.close()
    raise ImportFailure("The website redirected too many times. Paste the text instead.")


def article_preview(url: str) -> ImportPreview:
    final_url, body, encoding = fetch_page(url)
    soup = BeautifulSoup(body.decode(encoding, errors="replace"), "html.parser")
    def meta(key: str) -> str:
        tag = soup.find("meta", attrs={"property": key}) or soup.find("meta", attrs={"name": key})
        return str(tag.get("content", "")).strip() if tag else ""
    title = meta("og:title") or (soup.title.get_text(" ", strip=True) if soup.title else "")
    author = meta("author")
    language = NAMES.get(str(soup.html.get("lang", "")).split("-")[0].lower(), "") if soup.html else ""
    for node in soup.select("script, style, nav, header, footer, aside, form, button, noscript, [hidden], [aria-hidden='true']"):
        node.decompose()
    candidates = soup.select("[itemprop='articleBody']") or soup.select("article") or soup.select("main")
    if not candidates and soup.body and len(soup.body.select("p")) >= 3:
        candidates = [soup.body]
    if not candidates:
        raise ImportFailure("Cannot identify the article body. Paste the article text instead.")
    container = max(candidates, key=lambda node: len(node.get_text(" ", strip=True)))
    paragraphs = [" ".join(node.get_text().split()) for node in container.select("p, h2, h3, blockquote") if not node.find_parent(["p", "blockquote"])]
    text = "\n\n".join(p for p in paragraphs if p)
    if len(text) < 100:
        raise ImportFailure("No readable article found. This page may require a subscription or JavaScript; paste its text instead.")
    if len(text) > MAX_TEXT:
        raise ImportFailure("The article is too long. Paste a shorter excerpt instead.")
    return ImportPreview(text=text, source=SourceImport(url=final_url, kind="article", title=title[:1000], author=author[:1000], language=language, original_text=text), warning="Review the extracted text and remove any menus, captions or subscription notices before importing.")


def video_id(url: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host in {"youtu.be", "www.youtu.be"}:
        value = parts.path.strip("/")
    elif host in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        if parts.path == "/watch":
            value = parse_qs(parts.query).get("v", [""])[0]
        elif re.fullmatch(r"/(shorts|embed|live)/[^/]+/?", parts.path):
            value = parts.path.rstrip("/").split("/")[-1]
        else:
            value = ""
    else:
        value = ""
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", value):
        raise ImportFailure("Paste an individual YouTube video link. Channel and playlist import are not supported yet.")
    return value


def run_ytdlp(arguments: list[str], directory: str) -> str:
    executable = os.getenv("YTDLP_PATH", "")
    if not executable or not Path(executable).is_absolute() or not Path(executable).is_file():
        raise ImportFailure("YouTube import needs yt-dlp. Configure YTDLP_PATH to its approved absolute executable path, or paste a transcript.")
    # Files rather than pipes bound memory; all files are confined to a disposable folder.
    output = Path(directory) / "command-output"
    error = Path(directory) / "command-error"
    try:
        with output.open("wb") as stdout, error.open("wb") as stderr:
            subprocess.run([executable, "--ignore-config", "--no-update", "--no-playlist", "--no-cache-dir", "--ignore-no-formats-error", "--socket-timeout", "10", "--retries", "0", "--extractor-retries", "0", *arguments], cwd=directory, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr, timeout=60, check=True)
        if output.stat().st_size > MAX_BYTES:
            raise ImportFailure("YouTube returned too much data. Try a shorter video.")
        return output.read_text()
    except subprocess.TimeoutExpired as exc:
        raise ImportFailure("YouTube took too long. Try again or paste the transcript.") from exc
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ImportFailure("Could not retrieve YouTube captions. The video may be unavailable or YouTube may be blocking requests. Paste its transcript instead.") from exc


def youtube_preview(url: str, language: str) -> ImportPreview:
    canonical = "https://www.youtube.com/watch?v=" + video_id(url)
    code = LANGUAGES[language]
    with tempfile.TemporaryDirectory(prefix="typeandlearn-captions-") as directory:
        metadata = json.loads(run_ytdlp(["--skip-download", "--dump-single-json", "--", canonical], directory))
        manual = metadata.get("subtitles") or {}
        automatic = metadata.get("automatic_captions") or {}
        # Never silently substitute machine-translated captions for the source language.
        original_code = str(metadata.get("language") or "").split("-")[0]
        track = next((key for key in manual if key == code or key.startswith(code + "-")), None)
        kind: Literal["manual", "automatic"] = "manual"
        if not track:
            kind = "automatic"
            track = next((key for key in automatic if key.startswith(code + "-orig")), None)
            if not track and original_code == code and code in automatic:
                track = code
        if not track:
            raise ImportFailure(f"No original {language} captions found. Choose the video's language or paste a transcript.")
        run_ytdlp(["--skip-download", "--write-subs" if kind == "manual" else "--write-auto-subs", "--sub-langs", re.escape(track), "--sub-format", "vtt", "--max-filesize", "4M", "-o", "captions.%(ext)s", "--", canonical], directory)
        files = list(Path(directory).glob("captions.*.vtt"))
        if len(files) != 1 or files[0].stat().st_size > MAX_BYTES:
            raise ImportFailure("Could not retrieve a usable caption track. Paste the transcript instead.")
        try:
            text, cues = parse_vtt(files[0].read_text(encoding="utf-8"))
        except CaptionError as exc:
            raise ImportFailure(str(exc)) from exc
        return ImportPreview(text=text, source=SourceImport(url=canonical, kind="youtube", title=str(metadata.get("title") or "")[:1000], author=str(metadata.get("channel") or metadata.get("uploader") or "")[:1000], language=language, caption_type=kind, original_text=text, cues=cues), warning=("Automatic captions may contain spelling and punctuation errors. Paragraph breaks are inferred; review before importing." if kind == "automatic" else "Review the transcript before importing."))


def preview_url(url: str, language: str) -> ImportPreview:
    if not _SLOTS.acquire(blocking=False):
        raise ImportFailure("Other imports are running. Try again shortly.")
    try:
        parts = urlsplit(url.strip())
        if parts.scheme != "https" or parts.username or parts.password or parts.port not in (None, 443):
            raise ImportFailure("Use a public HTTPS URL.")
        if (parts.hostname or "").lower() in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "www.youtu.be"}:
            return youtube_preview(url.strip(), language)
        return article_preview(url.strip())
    except ImportFailure:
        raise
    except (OSError, ValueError, LookupError, http.client.HTTPException) as exc:
        raise ImportFailure("Could not read this URL. Check the link or paste the text instead.") from exc
    finally:
        _SLOTS.release()
