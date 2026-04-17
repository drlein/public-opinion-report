from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Article, ArticleMatch, CrawlRun, Department, Source, WatchlistCompany


def get_or_create_department(session: Session, name: str) -> Department:
    row = session.scalar(select(Department).where(Department.name == name))
    if row:
        return row
    row = Department(name=name)
    session.add(row)
    session.flush()
    return row


def get_or_create_source(
    session: Session,
    department_id: int,
    name: str,
    base_url: str,
    source_type: str,
    rate_bucket: str = "default",
) -> Source:
    row = session.scalar(
        select(Source).where(
            Source.department_id == department_id,
            Source.name == name,
            Source.base_url == base_url,
        )
    )
    if row:
        return row
    row = Source(
        department_id=department_id,
        name=name,
        base_url=base_url,
        source_type=source_type,
        rate_bucket=rate_bucket,
    )
    session.add(row)
    session.flush()
    return row


def upsert_company(
    session: Session,
    department_id: int,
    company_name: str,
    aliases: list[str],
    watch_type: str = "positive",
) -> WatchlistCompany:
    row = session.scalar(
        select(WatchlistCompany).where(
            WatchlistCompany.department_id == department_id,
            WatchlistCompany.company_name == company_name,
        )
    )
    if row:
        row.alias_json = {"aliases": aliases}
        row.watch_type = watch_type
        return row
    row = WatchlistCompany(
        department_id=department_id,
        company_name=company_name,
        alias_json={"aliases": aliases},
        watch_type=watch_type,
    )
    session.add(row)
    session.flush()
    return row


def create_crawl_run(session: Session, run_uuid: str, window_start: datetime, window_end: datetime, run_type: str = "weekly") -> CrawlRun:
    row = CrawlRun(run_uuid=run_uuid, window_start=window_start, window_end=window_end, run_type=run_type)
    session.add(row)
    session.flush()
    return row


def finish_crawl_run(session: Session, run_uuid: str, status: str, stats: dict) -> None:
    row = session.scalar(select(CrawlRun).where(CrawlRun.run_uuid == run_uuid))
    if not row:
        return
    row.status = status
    row.stats_json = stats
    row.finished_at = datetime.utcnow()


def insert_article(
    session: Session,
    source_id: int,
    department_id: int,
    url: str,
    url_hash: str,
    title: str,
    published_at: datetime | None,
    content_text: str,
    content_hash: str,
    author: str | None = None,
) -> Article:
    row = Article(
        source_id=source_id,
        department_id=department_id,
        url=url,
        url_hash=url_hash,
        title=title,
        published_at=published_at,
        author=author,
        content_text=content_text,
        content_hash=content_hash,
    )
    session.add(row)
    session.flush()
    return row


def insert_match(session: Session, article_id: int, company_id: int | None, matched_keyword: str, match_type: str, confidence: float) -> ArticleMatch:
    row = ArticleMatch(
        article_id=article_id,
        company_id=company_id,
        matched_keyword=matched_keyword,
        match_type=match_type,
        confidence=confidence,
    )
    session.add(row)
    return row


def list_companies_by_department(session: Session, department_id: int) -> list[WatchlistCompany]:
    return list(session.scalars(select(WatchlistCompany).where(WatchlistCompany.department_id == department_id, WatchlistCompany.enabled.is_(True))))
