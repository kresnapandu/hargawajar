"""Polite fetcher: obeys robots.txt, waits between requests per host, retries with backoff.

Makes no attempt to bypass bot protection: repeated 403/429 means stop.
"""
from __future__ import annotations

import re
import time
import urllib.robotparser
from urllib.parse import urlsplit

import httpx

from ..config import DEFAULT_DELAY, HOST_DELAY, USER_AGENT


class Blocked(RuntimeError):
    """The site refuses the crawler; stop, do not work around it."""


class Fetcher:
    def __init__(self, timeout: float = 30.0):
        self.client = httpx.Client(
            headers={"User-Agent": USER_AGENT, "Accept-Language": "id,en;q=0.8"},
            timeout=timeout,
            follow_redirects=True,
        )
        self._last: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._consecutive_blocks = 0

    def close(self) -> None:
        self.client.close()

    def _wait(self, host: str) -> None:
        delay = HOST_DELAY.get(host, DEFAULT_DELAY)
        elapsed = time.monotonic() - self._last.get(host, 0.0)
        if elapsed < delay:
            time.sleep(delay - elapsed)
        self._last[host] = time.monotonic()

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        host = parts.netloc
        if host not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                self._wait(host)
                r = self.client.get(f"{parts.scheme}://{host}/robots.txt")
                if r.status_code == 200:
                    rp.parse(r.text.splitlines())
                    self._robots[host] = rp
                else:
                    self._robots[host] = None
            except httpx.HTTPError:
                self._robots[host] = None
        rp = self._robots[host]
        return True if rp is None else rp.can_fetch(USER_AGENT, url)

    def get(self, url: str, *, check_robots: bool = True, retries: int = 3) -> httpx.Response | None:
        """Return a 200 response, None on 404/410; raise Blocked if refused repeatedly."""
        if check_robots and not self.allowed(url):
            raise PermissionError(f"robots.txt disallows: {url}")
        host = urlsplit(url).netloc
        for attempt in range(retries):
            self._wait(host)
            try:
                r = self.client.get(url)
            except httpx.HTTPError:
                time.sleep(5 * (attempt + 1))
                continue
            if r.status_code == 200:
                self._consecutive_blocks = 0
                return r
            if r.status_code in (404, 410):
                return None
            if r.status_code in (403, 429):
                self._consecutive_blocks += 1
                if self._consecutive_blocks >= 5:
                    raise Blocked(f"{host} refuses the crawler (HTTP {r.status_code})")
                retry_after = r.headers.get("retry-after", "")
                time.sleep(float(retry_after) if retry_after.isdigit() else 30 * (attempt + 1))
                continue
            time.sleep(5 * (attempt + 1))
        return None


_TAG = re.compile(r"<[^>]+>")
_PHONE = re.compile(r"(?:\+?62|0)8[\d\s\-.]{7,14}\d")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_WS = re.compile(r"\s+")


def clean_text(html: str | None, limit: int = 2000) -> str | None:
    """Strip HTML tags and personal contacts (phone/email) from a description."""
    if not html:
        return None
    t = _TAG.sub(" ", html)
    t = _PHONE.sub("[phone]", t)
    t = _EMAIL.sub("[email]", t)
    return _WS.sub(" ", t).strip()[:limit] or None
