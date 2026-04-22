from __future__ import annotations

import logging
import time

import httpx

from app.config import get_settings
from app.crawler.rate_limiter import RateLimiter

logger = logging.getLogger(__name__)


class HttpClient:
    def __init__(self, rate_limiter: RateLimiter):
        settings = get_settings()
        self.rate_limiter = rate_limiter
        self.timeout = settings.request_timeout
        self.max_retries = settings.max_retries
        self.client = httpx.Client(timeout=self.timeout, follow_redirects=True)

    def get(self, url: str, headers: dict | None = None, params: dict | None = None) -> httpx.Response:
        attempt = 0
        while True:
            attempt += 1
            self.rate_limiter.wait(url)
            try:
                resp = self.client.get(url, headers=headers, params=params)
                if resp.status_code in {429, 500, 502, 503, 504} and attempt <= self.max_retries:
                    time.sleep(2 * attempt)
                    continue
                resp.raise_for_status()
                return resp
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError) as exc:
                if attempt > self.max_retries:
                    raise
                logger.warning("Transient network error, retrying | url=%s attempt=%s err=%s", url, attempt, exc)
                time.sleep(2 * attempt)
            except httpx.HTTPError:
                if attempt > self.max_retries:
                    raise
                time.sleep(2 * attempt)

    def post(self, url: str, headers: dict | None = None, json: dict | None = None, data: dict | None = None) -> httpx.Response:
        """POST 请求"""
        attempt = 0
        while True:
            attempt += 1
            self.rate_limiter.wait(url)
            try:
                resp = self.client.post(url, headers=headers, json=json, data=data)
                if resp.status_code in {429, 500, 502, 503, 504} and attempt <= self.max_retries:
                    time.sleep(2 * attempt)
                    continue
                resp.raise_for_status()
                return resp
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError) as exc:
                if attempt > self.max_retries:
                    raise
                logger.warning("Transient network error, retrying | url=%s attempt=%s err=%s", url, attempt, exc)
                time.sleep(2 * attempt)
            except httpx.HTTPError:
                if attempt > self.max_retries:
                    raise
                time.sleep(2 * attempt)

    def close(self) -> None:
        self.client.close()
