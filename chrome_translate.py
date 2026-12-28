"""One-shot bridge from Tk to Chrome's on-device Translator API (loopback only)."""
import json
import os
import secrets
import subprocess
import time
from http.server import BaseHTTPRequestHandler
from socketserver import TCPServer
from pathlib import Path

from app_info import RESOURCE_DIR


class TranslationError(Exception):
    """Only fixed, user-facing messages should be raised here."""


def chrome_path():
    for key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        if base := os.environ.get(key):
            path = Path(base, "Google", "Chrome", "Application", "chrome.exe")
            if path.is_file():
                return path
    return None


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Don't log names, requests, or job tokens.

    def _reply(self, status, body=b"", media="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", media + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                         "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get("Host") != self.server.host or self.path != "/":
            return self._reply(404)
        self._reply(200, self.server.page, "text/html")

    def do_POST(self):
        job = self.server
        try:
            size = int(self.headers.get("Content-Length", "-1"))
            if not 0 < size <= 8192:
                return self._reply(413)
            body = self.rfile.read(size)
            if (self.headers.get("Host") != job.host or self.headers.get("Origin") != job.origin
                    or self.headers.get("X-EasyRename") != job.token
                    or self.headers.get_content_type() != "application/json"):
                return self._reply(403)
            data = json.loads(body)
            if not isinstance(data, dict):
                return self._reply(400)
        except (ValueError, RecursionError):
            return self._reply(400)
        if self.path == "/stop":
            job.stopped = True
            return self._reply(200, b"{}")
        if self.path == "/error":
            job.error = True
            return self._reply(200, b"{}")
        if self.path != "/next":
            return self._reply(404)
        index = len(job.results)
        if data:
            value = data.get("value")
            if (type(data.get("index")) is not int or data["index"] != index or index >= len(job.inputs)
                    or not isinstance(value, str) or len(value) > 2048 or "\x00" in value):
                return self._reply(400)
            try:
                value.encode("utf-8")
            except UnicodeError:
                return self._reply(400)
            job.results.append(value.strip())
            index += 1
        job.deadline = time.monotonic() + 120
        self._reply(200, json.dumps({"index": index, "count": len(job.inputs),
                                    "text": job.inputs[index] if index < len(job.inputs) else None}).encode())


class Job(TCPServer):
    allow_reuse_address = False

    def __init__(self, inputs):
        self.page = (RESOURCE_DIR / "translate.html").read_bytes()
        super().__init__(("127.0.0.1", 0), _Handler)
        self.host = f"127.0.0.1:{self.server_address[1]}"
        self.origin = "http://" + self.host
        self.token = secrets.token_urlsafe(32)
        self.inputs = inputs
        self.results = []
        self.timeout = 0.25
        self.deadline = time.monotonic() + 300
        self.stopped = self.error = False

    def get_request(self):
        conn, address = super().get_request()
        conn.settimeout(2)
        return conn, address

    def handle_error(self, request, client_address):
        # A browser can abandon an idle or speculative connection.
        pass

    def run(self, cancel):
        while len(self.results) < len(self.inputs) and not cancel.is_set():
            if self.stopped:
                cancel.set()
                break
            if self.error:
                raise TranslationError("Chromeで翻訳できません。Chromeの更新、言語パックの取得、空き容量を確認してください。")
            if time.monotonic() >= self.deadline:
                raise TranslationError("Chromeでの操作がタイムアウトしました。翻訳をやり直してください。")
            self.handle_request()
        return dict(zip(self.inputs, self.results))


def translate_in_chrome(inputs, cancel):
    if not inputs or cancel.is_set():
        return {}
    chrome = chrome_path()
    if not chrome:
        raise TranslationError("端末内翻訳にはGoogle Chrome 138以降が必要です。Chromeをインストールしてください。")
    with Job(inputs) as job:
        # No filenames on the command line. The fragment never travels in HTTP headers.
        subprocess.Popen([str(chrome), job.origin + "/#" + job.token], close_fds=True)
        return job.run(cancel)
