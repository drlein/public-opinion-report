from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import logging
import time
from urllib.parse import urldefrag, urljoin, urlsplit

import trafilatura
from bs4 import BeautifulSoup
from dateutil import parser as date_parser

from app.crawler.http_client import HttpClient
from app.sources.base import RawItem

logger = logging.getLogger(__name__)

class GovSiteAdapter:
    _BINARY_SUFFIXES = (
        ".pdf",
        ".doc",
        ".docx",
        ".xls",
        ".xlsx",
        ".zip",
        ".rar",
        ".jpg",
        ".jpeg",
        ".png",
        ".gif",
        ".svg",
        ".mp4",
        ".mp3",
        ".avi",
        ".mov",
    )

    def __init__(
        self,
        name: str,
        base_url: str,
        list_path: str,
        list_selector: str,
        date_selector: str | None,
        client: HttpClient,
        allowed_domains: list[str] | None = None,
        include_path_keywords: list[str] | None = None,
        exclude_path_keywords: list[str] | None = None,
        article_concurrency: int = 3,
        min_content_length: int = 80,
    ):
        self.name = name
        self.base_url = base_url
        self.list_path = list_path
        self.list_selector = list_selector
        self.date_selector = date_selector
        self.client = client

        base_host = urlsplit(base_url).netloc.lower().strip()
        self.base_host = base_host
        self.allowed_domains = self._normalize_tokens(allowed_domains) or [base_host]
        self.include_path_keywords = self._normalize_tokens(include_path_keywords)
        self.exclude_path_keywords = self._normalize_tokens(exclude_path_keywords) or [
            "beian",
            "registersysteminfo",
            "sitemap",
            "login",
            "mailto",
        ]
        self.article_concurrency = max(1, min(article_concurrency, 3))
        self.min_content_length = max(0, min_content_length)

    @staticmethod
    def _normalize_tokens(values: list[str] | None) -> list[str]:
        if not values:
            return []
        result: list[str] = []
        for value in values:
            token = (value or "").strip().lower()
            if token:
                result.append(token)
        return result

    def _is_allowed_domain(self, host: str) -> bool:
        host_lc = (host or "").lower()
        for domain in self.allowed_domains:
            if host_lc == domain or host_lc.endswith(f".{domain}"):
                return True
        return False

    def _fetch_article_content(self, article_url: str) -> tuple[str, str]:
        try:
            article_resp = self.client.get(article_url)
        except Exception:
            return "request_failed", ""

        content_type = (article_resp.headers.get("content-type") or "").lower()
        if content_type and "html" not in content_type:
            return "non_html", ""

        content = trafilatura.extract(article_resp.text) or ""
        if not content:
            content = BeautifulSoup(article_resp.text, "html.parser").get_text("\n", strip=True)[:10000]

        if self.min_content_length and len(content.strip()) < self.min_content_length:
            return "short_content", ""
        return "ok", content

    def fetch_items(self, since: datetime, until: datetime, keywords: list[str] | None = None) -> list[RawItem]:
        started_at = time.perf_counter()
        page_url = urljoin(self.base_url, self.list_path)
        logger.info("[GovAdapter] fetching list page | source=%s url=%s", self.name, page_url)
        resp = None
        try:
            resp = self.client.get(page_url)
        except Exception:
            parsed_page = urlsplit(page_url)
            fallback_url = ""
            if parsed_page.scheme == "https":
                fallback_url = page_url.replace("https://", "http://", 1)
                try:
                    resp = self.client.get(fallback_url)
                    page_url = fallback_url
                    logger.warning(
                        "[GovAdapter] list page fallback to http succeeded | source=%s url=%s",
                        self.name,
                        fallback_url,
                    )
                except Exception:
                    resp = None

            if resp is None:
                logger.warning("[GovAdapter] skip source: list page request failed | source=%s url=%s", self.name, page_url)
                return []

        soup = BeautifulSoup(resp.text, "html.parser")
        nodes = soup.select(self.list_selector)
        total_nodes = len(nodes)
        invalid_nodes = 0
        skipped_time_window = 0
        skipped_non_domain = 0
        skipped_path_filtered = 0
        skipped_non_html = 0
        skipped_short_content = 0
        failed_article_requests = 0

        logger.info(
            "[GovAdapter] list page parsed | source=%s candidates=%s concurrency=%s",
            self.name,
            total_nodes,
            self.article_concurrency,
        )

        candidates: list[tuple[int, str, str, datetime | None]] = []
        for idx, node in enumerate(nodes, start=1):
            href = (node.get("href") or "").strip()
            title = (node.get_text() or "").strip()
            if not href or not title:
                invalid_nodes += 1
                continue

            href_lower = href.lower()
            if href_lower.startswith(("javascript:", "mailto:", "tel:")):
                invalid_nodes += 1
                continue

            article_url = urljoin(self.base_url, href)
            article_url, _ = urldefrag(article_url)
            parsed = urlsplit(article_url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                invalid_nodes += 1
                continue

            if not self._is_allowed_domain(parsed.netloc):
                skipped_non_domain += 1
                continue

            path_lower = parsed.path.lower()
            if path_lower.endswith(self._BINARY_SUFFIXES):
                skipped_non_html += 1
                continue
            if self.exclude_path_keywords and any(token in path_lower for token in self.exclude_path_keywords):
                skipped_path_filtered += 1
                continue
            if self.include_path_keywords and not any(token in path_lower for token in self.include_path_keywords):
                skipped_path_filtered += 1
                continue

            published_at = None
            if self.date_selector:
                date_node = node.select_one(self.date_selector)
                if date_node:
                    try:
                        published_at = date_parser.parse(date_node.get_text().strip(), fuzzy=True)
                    except (ValueError, TypeError):
                        published_at = None

            if published_at and (published_at < since or published_at > until):
                skipped_time_window += 1
                continue

            candidates.append((idx, title, article_url, published_at))

        accepted_rows: list[tuple[int, RawItem]] = []
        with ThreadPoolExecutor(max_workers=self.article_concurrency) as executor:
            futures = {
                executor.submit(self._fetch_article_content, article_url): (idx, title, article_url, published_at)
                for idx, title, article_url, published_at in candidates
            }
            for done_count, future in enumerate(as_completed(futures), start=1):
                idx, title, article_url, published_at = futures[future]
                status, content = future.result()
                if status == "request_failed":
                    failed_article_requests += 1
                    logger.warning("[GovAdapter] skip failed article request | source=%s url=%s", self.name, article_url)
                    continue
                if status == "non_html":
                    skipped_non_html += 1
                    continue
                if status == "short_content":
                    skipped_short_content += 1
                    continue

                accepted_rows.append(
                    (
                        idx,
                        RawItem(
                            source_name=self.name,
                            source_url=self.base_url,
                            url=article_url,
                            title=title,
                            published_at=published_at,
                            content=content,
                        ),
                    )
                )

                if done_count % 20 == 0:
                    logger.info(
                        "[GovAdapter] processing progress | source=%s fetched=%s/%s accepted=%s invalid=%s non_domain=%s path_filtered=%s non_html=%s short_content=%s time_filtered=%s request_failed=%s",
                        self.name,
                        done_count,
                        len(candidates),
                        len(accepted_rows),
                        invalid_nodes,
                        skipped_non_domain,
                        skipped_path_filtered,
                        skipped_non_html,
                        skipped_short_content,
                        skipped_time_window,
                        failed_article_requests,
                    )

        accepted_rows.sort(key=lambda row: row[0])
        items = [item for _, item in accepted_rows]

        elapsed = time.perf_counter() - started_at
        logger.info(
            "[GovAdapter] fetch summary | source=%s total_nodes=%s candidate_urls=%s invalid_nodes=%s non_domain=%s path_filtered=%s non_html=%s short_content=%s time_filtered=%s request_failed=%s stored=%s elapsed_seconds=%.2f",
            self.name,
            total_nodes,
            len(candidates),
            invalid_nodes,
            skipped_non_domain,
            skipped_path_filtered,
            skipped_non_html,
            skipped_short_content,
            skipped_time_window,
            failed_article_requests,
            len(items),
            elapsed,
        )
        return items
