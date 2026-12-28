"""Explicit, bounded requests for optional Wikipedia title lookup."""
import threading
import time

import requests

from app_info import USER_AGENT

TIMEOUT = (5, 15)
WIKIPEDIA_API_URL = "https://en.wikipedia.org/w/api.php"


class ServiceError(Exception):
    pass


class ServiceSession(requests.Session):
    def __init__(self, cancel_event=None):
        super().__init__()
        self.headers.update({"User-Agent": USER_AGENT})
        self.cancel_event = cancel_event or threading.Event()
        self._last_request = 0.0

    def get(self, url, **kwargs):
        if url != WIKIPEDIA_API_URL:
            raise ServiceError("Unexpected service URL")
        delay = max(0.0, 1.0 - (time.monotonic() - self._last_request))
        if self.cancel_event.wait(delay):
            raise ServiceError("Cancelled")
        self._last_request = time.monotonic()
        kwargs["timeout"] = TIMEOUT
        kwargs["allow_redirects"] = False
        kwargs["stream"] = True
        response = super().get(url, **kwargs)
        try:
            response.raise_for_status()
            if response.is_redirect:
                raise ServiceError("Service redirected the request")
            chunks, length = [], 0
            for chunk in response.iter_content(65536):
                if self.cancel_event.is_set():
                    raise ServiceError("Cancelled")
                length += len(chunk)
                if length > 2_000_000:
                    raise ServiceError("Oversized response")
                chunks.append(chunk)
            response._content = b"".join(chunks)
            response._content_consumed = True
        except BaseException:
            response.close()
            raise
        return response


def wikipedia_pages(session, params):
    with session.get(WIKIPEDIA_API_URL, params={**params, "maxlag": 5}) as response:
        try:
            data = response.json()
        except ValueError as exc:
            raise ServiceError("Invalid Wikipedia JSON") from exc
    if not isinstance(data, dict) or "error" in data:
        raise ServiceError("Wikipedia API error")
    query = data.get("query", {})
    if not isinstance(query, dict):
        raise ServiceError("Invalid Wikipedia query")
    pages = query.get("pages", [])
    if not isinstance(pages, list) or any(not isinstance(p, dict) for p in pages):
        raise ServiceError("Invalid Wikipedia pages")
    for page in pages:
        links = page.get("langlinks", [])
        if not isinstance(links, list) or any(not isinstance(link, dict) for link in links):
            raise ServiceError("Invalid Wikipedia language links")
    return pages
