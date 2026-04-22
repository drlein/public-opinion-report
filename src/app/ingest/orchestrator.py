from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import redis
import yaml

from app.config import get_settings
from app.crawler.http_client import HttpClient
from app.crawler.rate_limiter import RateLimiter
from app.redisx.state_store import StateStore
from app.sources.gov_site_adapter import GovSiteAdapter
from app.sources.search_adapter import SearchAdapter
from app.storage import StagingWriter

logger = logging.getLogger(__name__)


@dataclass
class RunResult:
    run_uuid: str
    fetched: int
    stored: int
    duplicates: int
    errors: int


class IngestOrchestrator:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.state = StateStore(self.settings.redis_url)
        self.redis_client = redis.Redis.from_url(self.settings.redis_url, decode_responses=True)
        self.http_client = HttpClient(RateLimiter(self.redis_client))
        self.staging_writer = StagingWriter(
            root_dir=self.settings.staging_root_dir,
            retention_days=self.settings.staging_retention_days,
            write_batch_size=self.settings.staging_write_batch_size,
        )

    def close(self) -> None:
        self.http_client.close()

    def run(
            self,
            window_start: datetime,
            window_end: datetime,
            dry_run: bool = False,
            source_channels: set[str] | None = None,
            source_departments: set[str] | None = None,
    ) -> RunResult:
        run_uuid = str(uuid.uuid4())
        if not self.state.acquire_lock("weekly"):
            raise RuntimeError("weekly run is already in progress")

        fetched = 0
        stored = 0
        duplicates = 0
        errors = 0

        try:
            removed_dirs = self.staging_writer.cleanup_expired()
            if removed_dirs:
                logger.info("[Ingest] staging cleanup completed | removed_dirs=%s", removed_dirs)

            project_root = Path(__file__).resolve().parents[3]
            sources_cfg = self._load_sources_config(project_root)

            for dep in sources_cfg.get("departments", []):
                dep_name = dep.get("name", "unknown")

                # 过滤处室
                if source_departments and dep_name not in source_departments:
                    logger.info("[Ingest] skip department | department=%s", dep_name)
                    continue

                for src in dep.get("sources", []):
                    source_channel = (src.get("source_channel") or "news").strip().lower()
                    if source_channels and source_channel not in source_channels:
                        continue
                    source_name = src.get("name", "unknown")
                    source_type = src.get("source_type", "gov")
                    source_url = src.get("base_url", "")
                    adapter = self._make_adapter(src)
                    keywords = self._resolve_keywords(src)
                    try:
                        items = adapter.fetch_items(window_start, window_end, keywords=keywords)
                    except Exception:
                        logger.exception(
                            "[Ingest] fetch failed | department=%s source=%s", dep_name, source_name
                        )
                        errors += 1
                        continue

                    fetched += len(items)
                    if dry_run:
                        stored += len(items)
                        continue

                    try:
                        written = self.staging_writer.write_source_items(
                            run_uuid=run_uuid,
                            window_start=window_start,
                            window_end=window_end,
                            department_name=dep_name,
                            source_name=source_name,
                            source_type=source_type,
                            source_url=source_url,
                            keywords=keywords,
                            items=items,
                        )
                        stored += written
                    except Exception:
                        logger.exception(
                            "[Ingest] staging write failed | department=%s source=%s", dep_name, source_name
                        )
                        errors += 1

            stats = {
                "fetched": fetched,
                "stored": stored,
                "duplicates": duplicates,
                "errors": errors,
            }
            self.state.update_run_state(run_uuid, status="success", **stats)
            return RunResult(run_uuid, fetched, stored, duplicates, errors)
        except Exception:
            errors += 1
            self.state.update_run_state(
                run_uuid,
                status="failed",
                fetched=fetched,
                stored=stored,
                duplicates=duplicates,
                errors=errors,
            )
            raise
        finally:
            self.state.release_lock("weekly")

    @staticmethod
    def _make_source_key(src: dict, default_channel: str) -> tuple:
        """生成数据源唯一键"""
        source_type = (src.get("source_type") or "gov").strip()
        if source_type == "search":
            return (
                src.get("name", "").strip(),
                source_type,
                (src.get("source_channel") or default_channel).strip().lower(),
            )
        else:
            return (
                src.get("name", "").strip(),
                src.get("base_url", "").strip(),
                source_type,
                (src.get("source_channel") or default_channel).strip().lower(),
            )

    @staticmethod
    def _load_yaml(path: str) -> dict:
        with open(path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}

    def _load_sources_config(self, project_root: Path) -> dict:
        config_dir = project_root / "configs"
        news_file = config_dir / "sources_news.yaml"
        sentiment_file = config_dir / "sources_sentiment.yaml"

        merged_sources: dict[str, dict] = {}

        def _merge_from_file(file_path: Path, default_channel: str) -> int:
            if not file_path.exists():
                return 0
            data = self._load_yaml(str(file_path))
            added = 0
            for dep in data.get("departments", []):
                dep_name = dep.get("name")
                if not dep_name:
                    continue
                dep_entry = merged_sources.setdefault(dep_name, {"name": dep_name, "sources": []})
                for src in dep.get("sources", []):
                    source_type = (src.get("source_type") or "gov").strip()
                    
                    # 对于 search 类型,使用 name + source_type + source_channel 作为唯一键
                    # 对于 gov 类型,使用 name + base_url + source_type + source_channel 作为唯一键
                    if source_type == "search":
                        source_key = (
                            src.get("name", "").strip(),
                            source_type,
                            (src.get("source_channel") or default_channel).strip().lower(),
                        )
                    else:
                        source_key = (
                            src.get("name", "").strip(),
                            src.get("base_url", "").strip(),
                            source_type,
                            (src.get("source_channel") or default_channel).strip().lower(),
                        )
                    
                    # 过滤空键
                    if source_type == "search":
                        if not source_key[0]:  # search 类型只需要 name
                            continue
                    else:
                        if not source_key[0] or not source_key[1]:  # gov 类型需要 name 和 base_url
                            continue
                    
                    # 去重检查
                    if any(
                            self._make_source_key(item, default_channel) == source_key
                            for item in dep_entry["sources"]
                    ):
                        continue
                    
                    src_copy = dict(src)
                    src_copy["source_channel"] = (src_copy.get("source_channel") or default_channel).strip().lower()
                    dep_entry["sources"].append(src_copy)
                    added += 1
            return added

        added_news = _merge_from_file(news_file, "news")
        added_sentiment = _merge_from_file(sentiment_file, "sentiment")

        if added_news or added_sentiment:
            logger.info(
                "[Ingest] loaded source configs | news=%s sentiment=%s",
                added_news,
                added_sentiment,
            )
            return {"departments": list(merged_sources.values())}

        raise FileNotFoundError(
            "No valid source config found. Expected configs/sources_news.yaml and/or configs/sources_sentiment.yaml, or legacy sources.yaml/watchlists.yaml with departments[].sources[]."
        )

    @staticmethod
    def _resolve_keywords(source_cfg: dict) -> list[str]:
        raw_keywords = source_cfg.get("keywords", [])
        keywords = [keyword.strip() for keyword in raw_keywords if (keyword or "").strip()]
        source_type = source_cfg.get("source_type", "gov")
        if source_type in ("search", "apify") and not keywords:
            source_name = (source_cfg.get("name") or "").strip()
            if source_name:
                keywords = [source_name]
        return keywords

    def _make_adapter(self, source_cfg: dict):
        stype = source_cfg.get("source_type", "gov")
        if stype == "search":
            return SearchAdapter(
                self.http_client,
                source_name=source_cfg.get("name", "search"),
                query_prefix=source_cfg.get("query_prefix", ""),
                freshness=source_cfg.get("freshness", "Week"),
                search_engine=source_cfg.get("search_engine", "bing"),  # 从配置读取,默认 bing
            )
        return GovSiteAdapter(
            name=source_cfg["name"],
            base_url=source_cfg["base_url"],
            list_path=source_cfg.get("list_path", "/"),
            list_selector=source_cfg.get("list_selector", "a"),
            date_selector=source_cfg.get("date_selector"),
            client=self.http_client,
            allowed_domains=source_cfg.get("allowed_domains"),
            include_path_keywords=source_cfg.get("include_path_keywords"),
            exclude_path_keywords=source_cfg.get("exclude_path_keywords"),
            article_concurrency=source_cfg.get("article_concurrency", self.settings.gov_article_concurrency),
            min_content_length=source_cfg.get("min_content_length", self.settings.gov_min_content_length),
        )
