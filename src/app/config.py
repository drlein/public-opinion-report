from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    mysql_url: str = "mysql+pymysql://root:password@127.0.0.1:3306/zsy_monitor?charset=utf8mb4"
    redis_url: str = "redis://127.0.0.1:6379/0"
    
    # Bing Search API 配置
    bing_api_key: str = ""
    bing_endpoint: str = "https://api.bing.microsoft.com/v7.0/search"
    
    # Baidu Search API 配置
    baidu_api_key: str = ""
    baidu_endpoint: str = "https://aip.baidubce.com/rest/2.0/search/v1/websearch"

    request_timeout: int = 20
    max_retries: int = 2

    global_min_interval_seconds: float = 5.0
    host_min_interval_seconds: float = 10.0
    jitter_min_seconds: float = 0.2
    jitter_max_seconds: float = 0.8

    staging_root_dir: str = "data/staging"
    staging_retention_days: int = 14
    staging_write_batch_size: int = 500

    gov_article_concurrency: int = 3
    gov_min_content_length: int = 80


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
