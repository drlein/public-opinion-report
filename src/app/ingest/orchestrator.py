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
from app.db import repo
from app.db.models import Department
from app.db.session import get_session
from app.ingest.dedup import build_content_hash, build_url_hash
from app.ingest.matcher import CompanyWatch, match_companies
from app.redisx.state_store import StateStore
from app.sources.gov_site_adapter import GovSiteAdapter
from app.sources.search_adapter import SearchAdapter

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

    def close(self) -> None:
        self.http_client.close()

    def run(self, window_start: datetime, window_end: datetime, dry_run: bool = False) -> RunResult:
        run_uuid = str(uuid.uuid4())
        if not self.state.acquire_lock("weekly"):
            raise RuntimeError("weekly run is already in progress")

        fetched = 0
        stored = 0
        duplicates = 0
        errors = 0

        session = get_session()
        try:
            repo.create_crawl_run(session, run_uuid, window_start, window_end)
            project_root = Path(__file__).resolve().parents[3]
            sources_cfg = self._load_yaml(str(project_root / "configs" / "sources.yaml"))
            watch_cfg = self._load_yaml(str(project_root / "configs" / "watchlists.yaml"))

            for dep in sources_cfg.get("departments", []):
                dep_name = dep["name"]
                dep_db = repo.get_or_create_department(session, dep_name)
                companies = self._build_company_watch(session, dep_db.id, watch_cfg)

                for src in dep.get("sources", []):
                    source_db = repo.get_or_create_source(
                        session,
                        department_id=dep_db.id,
                        name=src["name"],
                        base_url=src["base_url"],
                        source_type=src["source_type"],
                        rate_bucket=src.get("rate_bucket", "default"),
                    )
                    adapter = self._make_adapter(src)
                    keywords = src.get("keywords", [])
                    try:
                        items = adapter.fetch_items(window_start, window_end, keywords=keywords)
                    except Exception:
                        errors += 1
                        continue

                    fetched += len(items)
                    for item in items:
                        url_hash = build_url_hash(item.url)
                        content_hash = build_content_hash(item.content)
                        first_url = self.state.mark_seen_url(url_hash)
                        first_content = self.state.mark_seen_content(content_hash)
                        if not first_url or not first_content:
                            duplicates += 1
                            continue

                        if dry_run:
                            stored += 1
                            continue

                        try:
                            article = repo.insert_article(
                                session,
                                source_id=source_db.id,
                                department_id=dep_db.id,
                                url=item.url,
                                url_hash=url_hash,
                                title=item.title,
                                published_at=item.published_at,
                                content_text=item.content,
                                content_hash=content_hash,
                            )
                            matched = match_companies(f"{item.title}\n{item.content}", companies)
                            for company_id, keyword, confidence in matched:
                                repo.insert_match(
                                    session,
                                    article_id=article.id,
                                    company_id=company_id,
                                    matched_keyword=keyword,
                                    match_type="company",
                                    confidence=confidence,
                                )
                            stored += 1
                        except Exception:
                            errors += 1

            stats = {
                "fetched": fetched,
                "stored": stored,
                "duplicates": duplicates,
                "errors": errors,
            }
            repo.finish_crawl_run(session, run_uuid, "success", stats)
            session.commit()
            self.state.update_run_state(run_uuid, status="success", **stats)
            return RunResult(run_uuid, fetched, stored, duplicates, errors)
        except Exception:
            session.rollback()
            repo.finish_crawl_run(
                session,
                run_uuid,
                "failed",
                {"fetched": fetched, "stored": stored, "duplicates": duplicates, "errors": errors + 1},
            )
            session.commit()
            raise
        finally:
            self.state.release_lock("weekly")
            session.close()

    @staticmethod
    def _load_yaml(path: str) -> dict:
        with open(path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}

    def _make_adapter(self, source_cfg: dict):
        stype = source_cfg.get("source_type", "gov")
        if stype == "search":
            return SearchAdapter(self.http_client)
        return GovSiteAdapter(
            name=source_cfg["name"],
            base_url=source_cfg["base_url"],
            list_path=source_cfg.get("list_path", "/"),
            list_selector=source_cfg.get("list_selector", "a"),
            date_selector=source_cfg.get("date_selector"),
            client=self.http_client,
        )

    @staticmethod
    def _build_company_watch(session, department_id: int, watch_cfg: dict) -> list[CompanyWatch]:
        rows = repo.list_companies_by_department(session, department_id)
        if not rows:
            dep_row = session.get(Department, department_id)
            dep_name = dep_row.name if dep_row else None
            for dep in watch_cfg.get("departments", []):
                if dep.get("name") == dep_name:
                    for item in dep.get("companies", []):
                        repo.upsert_company(
                            session,
                            department_id=department_id,
                            company_name=item["name"],
                            aliases=item.get("aliases", []),
                            watch_type=item.get("watch_type", "positive"),
                        )
                    session.flush()
                    rows = repo.list_companies_by_department(session, department_id)
                    break

        result: list[CompanyWatch] = []
        for row in rows:
            aliases = row.alias_json.get("aliases", []) if isinstance(row.alias_json, dict) else []
            result.append(CompanyWatch(id=row.id, company_name=row.company_name, aliases=aliases))
        return result
