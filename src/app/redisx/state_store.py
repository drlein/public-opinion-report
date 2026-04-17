from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import redis

from app.config import get_settings
from app.redisx.keys import RedisKeys


class StateStore:
    def __init__(self, redis_url: str | None = None):
        settings = get_settings()
        self.client = redis.Redis.from_url(redis_url or settings.redis_url, decode_responses=True)

    def acquire_lock(self, run_type: str, ttl_seconds: int = 7200) -> bool:
        key = RedisKeys.run_lock(run_type)
        return bool(self.client.set(key, "1", nx=True, ex=ttl_seconds))

    def release_lock(self, run_type: str) -> None:
        self.client.delete(RedisKeys.run_lock(run_type))

    def mark_seen_url(self, url_hash: str, ttl_days: int = 90) -> bool:
        return bool(self.client.set(RedisKeys.dedup_url(url_hash), "1", nx=True, ex=timedelta(days=ttl_days)))

    def mark_seen_content(self, content_hash: str, ttl_days: int = 180) -> bool:
        return bool(self.client.set(RedisKeys.dedup_content(content_hash), "1", nx=True, ex=timedelta(days=ttl_days)))

    def update_run_state(self, run_uuid: str, **fields: Any) -> None:
        key = RedisKeys.run_state(run_uuid)
        payload = {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v) for k, v in fields.items()}
        if payload:
            for field, value in payload.items():
                self.client.hset(key, field, value)

    def get_run_state(self, run_uuid: str) -> dict[str, str]:
        return self.client.hgetall(RedisKeys.run_state(run_uuid))

    def set_cursor(self, source_id: int, cursor_value: str) -> None:
        self.client.set(RedisKeys.run_cursor(source_id), cursor_value)

    def get_cursor(self, source_id: int) -> str | None:
        return self.client.get(RedisKeys.run_cursor(source_id))
