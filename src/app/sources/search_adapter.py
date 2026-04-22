from __future__ import annotations

from datetime import datetime
import logging

from dateutil import parser as date_parser

from app.config import get_settings
from app.crawler.http_client import HttpClient
from app.sources.base import RawItem

logger = logging.getLogger(__name__)


class SearchAdapter:
    # 搜索引擎 endpoint 映射表
    SEARCH_ENGINES = {
        "bing": {
            "endpoint": "https://api.bing.microsoft.com/v7.0/search",
            "api_key_name": "bing_api_key",
        },
        "baidu": {
            "endpoint": "https://qianfan.baidubce.com/v2/ai_search/web_search",
            "api_key_name": "baidu_api_key",
        },
    }

    def __init__(
        self,
        client: HttpClient,
        source_name: str = "bing_search",
        query_prefix: str = "",
        freshness: str = "Week",
        search_engine: str = "bing",
    ):
        settings = get_settings()
        
        # 根据搜索引擎类型选择配置
        engine = (search_engine or "bing").strip().lower()
        engine_config = self.SEARCH_ENGINES.get(engine, self.SEARCH_ENGINES["bing"])
        
        self.search_engine = engine
        self.endpoint = engine_config["endpoint"]
        self.api_key = getattr(settings, engine_config["api_key_name"], "")
        self.client = client
        self.source_name = source_name
        self.query_prefix = (query_prefix or "").strip()
        self.freshness = (freshness or "Week").strip()

    def fetch_items(self, since: datetime, until: datetime, keywords: list[str] | None = None) -> list[RawItem]:
        if not self.api_key:
            logger.warning("[SearchAdapter] skipped: missing api_key for engine=%s", self.search_engine)
            return []

        query_keywords = [keyword.strip() for keyword in (keywords or []) if (keyword or "").strip()]
        if not query_keywords:
            logger.info("[SearchAdapter] no keywords provided, skipping query")
            return []

        all_items: list[RawItem] = []
        logger.info("[SearchAdapter] start querying | engine=%s keywords=%s", self.search_engine, len(query_keywords))
        
        for keyword in query_keywords:
            try:
                items = self._fetch_by_engine(keyword, since, until)
                all_items.extend(items)
                logger.info("[SearchAdapter] query done | engine=%s keyword=%s results=%s", 
                           self.search_engine, keyword, len(items))
            except Exception as e:
                logger.exception(
                    "[SearchAdapter] query failed | engine=%s keyword=%s err=%s",
                    self.search_engine,
                    keyword,
                    e,
                )

        filtered = [it for it in all_items if it.url and it.title]
        logger.info("[SearchAdapter] fetch completed | engine=%s accepted=%s", self.search_engine, len(filtered))
        return filtered

    def _fetch_by_engine(self, keyword: str, since: datetime, until: datetime) -> list[RawItem]:
        """根据搜索引擎类型调用对应的 API"""
        if self.search_engine == "bing":
            return self._fetch_bing(keyword, since, until)
        elif self.search_engine == "baidu":
            return self._fetch_baidu(keyword, since, until)
        else:
            logger.warning("[SearchAdapter] unknown engine: %s, fallback to bing", self.search_engine)
            return self._fetch_bing(keyword, since, until)

    def _fetch_bing(self, keyword: str, since: datetime, until: datetime) -> list[RawItem]:
        """Bing Search API 调用"""
        query = f"{self.query_prefix} {keyword}".strip() if self.query_prefix else keyword
        logger.info("[SearchAdapter] bing query | q=%s", query)
        
        headers = {"Ocp-Apim-Subscription-Key": self.api_key}
        params = {
            "q": query,
            "count": 10,
            "mkt": "zh-CN",
            "sortBy": "Date",
            "freshness": self.freshness,
        }
        
        resp = self.client.get(self.endpoint, headers=headers, params=params)
        payload = resp.json()
        page_items = payload.get("webPages", {}).get("value", [])
        
        items = []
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

            items.append(
                RawItem(
                    source_name=self.source_name,
                    source_url=self.endpoint,
                    url=row.get("url", ""),
                    title=row.get("name", "").strip(),
                    published_at=published_at,
                    content=row.get("snippet", "").strip(),
                )
            )
        
        return items

    def _fetch_baidu(self, keyword: str, since: datetime, until: datetime) -> list[RawItem]:
        """Baidu Search API 调用(千帆大模型平台)"""
        query = f"{self.query_prefix} {keyword}".strip() if self.query_prefix else keyword
        logger.info("[SearchAdapter] baidu query | q=%s", query)
        
        # 百度千帆 API 使用 Bearer token 鉴权
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "X-Appbuilder-From": "openclaw",
            "Content-Type": "application/json",
        }
        
        # 千帆 API 请求体格式 - 使用 messages 字段
        data = {
            "messages": [
                {
                    "role": "user",
                    "content": query
                }
            ],
            "count": 10,
        }
        
        try:
            resp = self.client.post(self.endpoint, headers=headers, json=data)
            payload = resp.json()
            
            logger.info("[SearchAdapter] baidu response | payload=%s", str(payload)[:500])
            
            # 检查错误
            if payload.get("error_code") or payload.get("error_msg") or payload.get("code") == "InvalidArgument":
                logger.error("[SearchAdapter] baidu api error: %s", payload)
                return []
            
            # 解析结果 - 千帆 API 返回格式
            # 千帆 API 的数据在 references 字段中
            references = payload.get("references", [])
            if not references:
                # 兼容其他可能的格式
                result = payload.get("result", {})
                references = result.get("webPages", [])
            if not references:
                references = payload.get("webPages", [])
            if not references:
                references = result if isinstance(result, list) else []
            
            items = []
            for row in references:
                # 千帆 API 字段映射
                date_text = row.get("date") or row.get("publish_time") or row.get("update_time") or row.get("time") or row.get("datePublished")
                published_at = None
                if date_text:
                    try:
                        published_at = date_parser.parse(date_text)
                    except (ValueError, TypeError):
                        published_at = None
                
                if published_at and (published_at < since or published_at > until):
                    continue

                items.append(
                    RawItem(
                        source_name=self.source_name,
                        source_url=self.endpoint,
                        url=row.get("url", row.get("link", "")),
                        title=row.get("title", row.get("name", "")).strip(),
                        published_at=published_at,
                        content=row.get("content", row.get("snippet", row.get("abs", row.get("abstract", "")))).strip(),
                    )
                )
            
            return items
        except Exception as e:
            logger.exception("[SearchAdapter] baidu request failed: %s", e)
            return []
