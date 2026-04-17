from __future__ import annotations

import random
import time
from urllib.parse import urlparse

from redis import Redis

from app.config import get_settings
from app.redisx.keys import RedisKeys


class RateLimiter:
    def __init__(self, redis_client: Redis):
        settings = get_settings()
        self.redis = redis_client
        self.global_min_interval = settings.global_min_interval_seconds
        self.host_min_interval = settings.host_min_interval_seconds
        self.jitter_min = settings.jitter_min_seconds
        self.jitter_max = settings.jitter_max_seconds

    def wait(self, url: str) -> None:
        host = urlparse(url).netloc or "default"
        now = time.time()

        global_key = RedisKeys.global_next_ts()
        host_key = RedisKeys.host_next_ts(host)

        next_global = float(self.redis.get(global_key) or 0)
        next_host = float(self.redis.get(host_key) or 0)

        sleep_for = max(0.0, next_global - now, next_host - now)
        if sleep_for > 0:
            time.sleep(sleep_for)

        jitter = random.uniform(self.jitter_min, self.jitter_max)
        now = time.time() + jitter
        self.redis.set(global_key, str(now + self.global_min_interval))
        self.redis.set(host_key, str(now + self.host_min_interval))

        if jitter > 0:
            time.sleep(jitter)
