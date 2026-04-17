from __future__ import annotations

from datetime import datetime
from difflib import SequenceMatcher
import logging
import re
from urllib.parse import urljoin

import trafilatura
from bs4 import BeautifulSoup
from dateutil import parser as date_parser

from app.crawler.http_client import HttpClient
from app.sources.base import RawItem

logger = logging.getLogger(__name__)

_SPLIT_RE = re.compile(r"[、，,；;。/|]+")


class GovSiteAdapter:
    def __init__(self, name: str, base_url: str, list_path: str, list_selector: str, date_selector: str | None, client: HttpClient):
        self.name = name
        self.base_url = base_url
        self.list_path = list_path
        self.list_selector = list_selector
        self.date_selector = date_selector
        self.client = client

    @staticmethod
    def _normalize_text(text: str) -> str:
        return re.sub(r"\s+", "", (text or "")).lower()

    @classmethod
    def _split_category_expression(cls, expression: str) -> list[str]:
        raw = (expression or "").strip()
        if not raw:
            return []

        candidates = [raw]
        bracket_match = re.match(r"^(.*?)[（(](.*?)[）)]$", raw)
        if bracket_match:
            base = bracket_match.group(1).strip()
            inside = bracket_match.group(2).strip()
            if base:
                candidates.append(base)
            if inside:
                candidates.extend(_SPLIT_RE.split(inside))

        parts: list[str] = []
        for item in candidates:
            for token in _SPLIT_RE.split(item):
                cleaned = token.strip().strip("（）()【】[]")
                if len(cleaned) >= 2:
                    parts.append(cleaned)

        dedup: list[str] = []
        seen: set[str] = set()
        for token in parts:
            key = cls._normalize_text(token)
            if not key or key in seen:
                continue
            seen.add(key)
            dedup.append(token)
        return dedup

    @classmethod
    def _build_match_terms(cls, source_name: str, keywords: list[str] | None) -> tuple[list[str], list[str], list[str]]:
        labels: list[str] = []
        if keywords:
            labels.extend([k for k in keywords if (k or "").strip()])
        if source_name.strip():
            labels.append(source_name.strip())

        dedup_labels: list[str] = []
        label_seen: set[str] = set()
        for label in labels:
            key = cls._normalize_text(label)
            if not key or key in label_seen:
                continue
            label_seen.add(key)
            dedup_labels.append(label)

        terms: list[str] = []
        for label in dedup_labels:
            terms.extend(cls._split_category_expression(label))

        dedup_terms: list[str] = []
        term_seen: set[str] = set()
        for term in terms:
            key = cls._normalize_text(term)
            if not key or key in term_seen:
                continue
            term_seen.add(key)
            dedup_terms.append(term)

        normalized_terms = [cls._normalize_text(term) for term in dedup_terms]
        return dedup_labels, dedup_terms, normalized_terms

    @classmethod
    def _label_similarity(cls, title_norm: str, label: str) -> float:
        label_norm = cls._normalize_text(label)
        if not title_norm or not label_norm:
            return 0.0
        if label_norm in title_norm:
            return 1.0

        matcher = SequenceMatcher(None, title_norm, label_norm)
        longest = matcher.find_longest_match(0, len(title_norm), 0, len(label_norm)).size
        return longest / len(label_norm)

    @classmethod
    def _is_relevant_item(
        cls,
        title: str,
        href: str,
        content: str,
        category_labels: list[str],
        normalized_terms: list[str],
    ) -> bool:
        if not normalized_terms:
            return True

        title_norm = cls._normalize_text(title)
        href_norm = cls._normalize_text(href)
        content_norm = cls._normalize_text(content[:10000])

        title_hits = {term for term in normalized_terms if term in title_norm}
        href_hits = {term for term in normalized_terms if term in href_norm}
        content_hits = {term for term in normalized_terms if term in content_norm}

        if title_hits or href_hits:
            return True

        score = 0
        score += min(len(content_hits), 6)

        if normalized_terms:
            coverage = len(content_hits) / len(normalized_terms)
            if coverage >= 0.30:
                score += 3
            elif coverage >= 0.15:
                score += 2
            elif coverage >= 0.08:
                score += 1

        if any(cls._label_similarity(title_norm, label) >= 0.7 for label in category_labels):
            score += 2

        return score >= 4

    def fetch_items(self, since: datetime, until: datetime, keywords: list[str] | None = None) -> list[RawItem]:
        page_url = urljoin(self.base_url, self.list_path)
        logger.info("[GovAdapter] fetching list page | source=%s url=%s", self.name, page_url)
        resp = self.client.get(page_url)
        soup = BeautifulSoup(resp.text, "html.parser")
        items: list[RawItem] = []

        category_labels, match_terms, normalized_terms = self._build_match_terms(self.name, keywords)

        nodes = soup.select(self.list_selector)
        logger.info(
            "[GovAdapter] list page parsed | source=%s candidates=%s categories=%s terms=%s",
            self.name,
            len(nodes),
            len(category_labels),
            len(match_terms),
        )

        for idx, node in enumerate(nodes, start=1):
            href = node.get("href")
            title = (node.get_text() or "").strip()
            if not href or not title:
                continue

            article_url = urljoin(self.base_url, href)
            published_at = None
            if self.date_selector:
                date_node = node.select_one(self.date_selector)
                if date_node:
                    try:
                        published_at = date_parser.parse(date_node.get_text().strip(), fuzzy=True)
                    except (ValueError, TypeError):
                        published_at = None

            if published_at and (published_at < since or published_at > until):
                continue

            article_resp = self.client.get(article_url)
            content = trafilatura.extract(article_resp.text) or ""
            if not content:
                content = BeautifulSoup(article_resp.text, "html.parser").get_text("\n", strip=True)[:10000]

            if not self._is_relevant_item(title, href, content, category_labels, normalized_terms):
                continue

            items.append(
                RawItem(
                    source_name=self.name,
                    source_url=self.base_url,
                    url=article_url,
                    title=title,
                    published_at=published_at,
                    content=content,
                )
            )

            if idx % 20 == 0:
                logger.info("[GovAdapter] processing progress | source=%s checked=%s accepted=%s", self.name, idx, len(items))

        logger.info("[GovAdapter] fetch completed | source=%s accepted=%s", self.name, len(items))
        return items
