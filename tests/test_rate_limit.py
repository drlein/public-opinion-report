import time
from urllib.parse import urlparse

from app.redisx.keys import RedisKeys


def test_redis_key_format():
    assert RedisKeys.global_next_ts() == "ratelimit:global:next_ts"
    assert RedisKeys.host_next_ts("example.com") == "ratelimit:host:example.com:next_ts"


def test_host_extract():
    assert urlparse("https://www.miit.gov.cn/a").netloc == "www.miit.gov.cn"
    assert time.time() > 0
