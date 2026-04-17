from __future__ import annotations

from datetime import datetime
import logging

from dateutil import parser as date_parser

from app.config import get_settings
from app.crawler.http_client import HttpClient
from app.sources.base import RawItem

logger = logging.getLogger(__name__)


class SearchAdapter:
    def __init__(self, client: HttpClient):
        settings = get_settings()
        self.api_key = settings.bing_api_key
        self.endpoint = settings.bing_endpoint
        self.client = client

    def fetch_items(self, since: datetime, until: datetime, keywords: list[str] | None = None) -> list[RawItem]:
        if not self.api_key or not keywords:
            logger.warning("[SearchAdapter] skipped: missing api_key or keywords")
            return []

        all_items: list[RawItem] = []
        headers = {"Ocp-Apim-Subscription-Key": self.api_key}
        logger.info("[SearchAdapter] start querying | keywords=%s", len(keywords))
        for keyword in keywords:
            logger.info("[SearchAdapter] querying keyword | q=%s", keyword)
            params = {
                "q": keyword,
                "count": 10,
                "mkt": "zh-CN",
                "sortBy": "Date",
                "freshness": "Week",
            }
            resp = self.client.get(self.endpoint, headers=headers, params=params)
            payload = resp.json()
            page_items = payload.get("webPages", {}).get("value", [])
            logger.info("[SearchAdapter] query done | q=%s results=%s", keyword, len(page_items))
            for row in page_items:
                date_text = row.get("dateLastCrawled") or row.get("datePublished")
                published_at = None
                if date_text:
                    try:
                        published_at = date_parser.parse(date_text)
                    except (ValueError, TypeError):
                        published_at = None
                if published_at and (published_at < since or published_at > until):
                    continue

                all_items.append(
                    RawItem(
                        source_name="bing_search",
                        source_url=self.endpoint,
                        url=row.get("url", ""),
                        title=row.get("name", "").strip(),
                        published_at=published_at,
                        content=row.get("snippet", "").strip(),
                    )
                )

        filtered = [it for it in all_items if it.url and it.title]
        logger.info("[SearchAdapter] fetch completed | accepted=%s", len(filtered))
        return filtered
