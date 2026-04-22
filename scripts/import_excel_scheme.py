from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path
import re
from urllib.parse import urlsplit

import openpyxl
import yaml


def clean(v):
    if v is None:
        return ""
    return str(v).strip()


def build_category_terms(raw_text: str) -> list[str]:
    raw = clean(raw_text)
    if not raw:
        return []

    candidates = [raw]
    bracket_match = re.match(r"^(.*?)[（(](.*?)[）)]$", raw)
    if bracket_match:
        base = clean(bracket_match.group(1))
        inside = clean(bracket_match.group(2))
        if base:
            candidates.append(base)
        if inside:
            candidates.extend(re.split(r"[、，,；;。/\s]+", inside))

    candidates.extend(re.split(r"[、，,；;。/\s]+", raw))

    terms: list[str] = []
    seen: set[str] = set()
    for token in candidates:
        token = clean(token).strip("（）()【】[]")
        if len(token) < 2:
            continue
        key = token.lower()
        if key in seen:
            continue
        seen.add(key)
        terms.append(token)
    return terms


def extract_urls(text: str) -> list[str]:
    raw = clean(text)
    if not raw:
        return []

    urls: list[str] = []
    seen: set[str] = set()

    full_urls = re.findall(r"https?://[^\s，。；;）)]+", raw)
    for url in full_urls:
        normalized = url.rstrip("，。；;）)\"]' ")
        if normalized and normalized not in seen:
            seen.add(normalized)
            urls.append(normalized)

    bare_domains = re.findall(r"\b(?:www\.)?[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?:/[^\s，。；;）)]*)?", raw)
    for domain in bare_domains:
        normalized = domain.rstrip("，。；;）)\"]' ")
        if normalized.startswith("http"):
            continue
        candidate = f"https://{normalized}"
        if candidate not in seen:
            seen.add(candidate)
            urls.append(candidate)

    return urls


def infer_source_channel(name: str, url: str) -> str:
    text = f"{clean(name)} {clean(url)}".lower()
    if "douyin" in text or "抖音" in text:
        return "short_video"
    if "xiaohongshu" in text or "xhs" in text or "小红书" in text:
        return "social"
    if "weibo" in text or "微博" in text:
        return "social"
    if "weixin" in text or "公众号" in text or "wechat" in text:
        return "social"
    return "news"


def normalize_base_url(url: str) -> str:
    parsed = urlsplit(url)
    if not parsed.scheme or not parsed.netloc:
        return ""
    scheme = parsed.scheme.lower()
    host = parsed.netloc.lower()
    return f"{scheme}://{host}"


def _source_display_name(name: str, base_url: str) -> str:
    cleaned_name = clean(name)
    if cleaned_name and not cleaned_name.lower().startswith("http"):
        return cleaned_name
    host = urlsplit(base_url).netloc or base_url
    return host


def build_news_source(name: str, base_url: str, keywords: list[str], source_channel: str | None = None) -> dict:
    parsed = urlsplit(base_url)
    allowed_domains = [parsed.netloc] if parsed.netloc else []

    source = {
        "name": _source_display_name(name, base_url),
        "base_url": base_url,
        "source_type": "gov",
        "source_channel": (source_channel or infer_source_channel(name, base_url)),
        "list_path": "/",
        "list_selector": "a",
        "date_selector": None,
        "allowed_domains": allowed_domains,
        "keywords": keywords,
    }

    if source["source_channel"] == "news":
        source["exclude_path_keywords"] = ["beian", "registersysteminfo", "login", "sitemap"]

    return source


def build_platform_search_source(dep_name: str, platform_name: str, query_prefix: str, keywords: list[str], channel: str) -> dict:
    effective_keywords = keywords or [dep_name]
    return {
        "name": f"{dep_name}-{platform_name}",
        "source_type": "search",
        "source_channel": channel,
        "list_path": "/",
        "list_selector": "a",
        "date_selector": None,
        "query_prefix": query_prefix,
        "freshness": "Month",
        "keywords": effective_keywords,
    }


def build_sentiment_search_source(dep_name: str, company_name: str) -> dict:
    return {
        "name": f"{dep_name}-{company_name}",
        "source_type": "search",
        "source_channel": "sentiment",
        "list_path": "/",
        "list_selector": "a",
        "date_selector": None,
        "freshness": "Week",
        "keywords": [company_name],
    }


def parse_excel(excel_path: Path):
    wb = openpyxl.load_workbook(excel_path)
    ws = wb[wb.sheetnames[0]]

    news_sources_by_dep: dict[str, list[dict]] = defaultdict(list)
    sentiment_sources_by_dep: dict[str, list[dict]] = defaultdict(list)
    companies_by_dep: dict[str, list[dict]] = defaultdict(list)
    departments_seen: set[str] = set()

    current_dep = ""
    current_section = ""

    platform_source_templates = [
        ("人民日报", "site:people.com.cn", "social"),
        ("抖音", "site:douyin.com", "short_video"),
        ("小红书", "site:xiaohongshu.com", "social"),
    ]
    platform_added: set[tuple[str, str]] = set()

    for row in ws.iter_rows(min_row=2, values_only=True):
        cells = [clean(v) for v in row]
        if len(cells) >= 6:
            dep, _, industry_category, news_type, source_site, remark = cells[:6]
        elif len(cells) >= 4:
            dep, _, industry_category, source_site = cells[:4]
            news_type = ""
            remark = ""
        else:
            continue

        if dep:
            current_dep = dep
            departments_seen.add(dep)
        if industry_category:
            current_section = industry_category

        if not current_dep:
            continue

        section_text = current_section
        news_like = ("新闻" in section_text) or ("资讯" in section_text)
        sentiment_like = ("舆情" in section_text)

        if news_like:
            urls = extract_urls(source_site)
            terms = build_category_terms(news_type or current_dep)
            if not terms and news_type:
                terms = [news_type]

            for raw_url in urls:
                base_url = normalize_base_url(raw_url)
                if not base_url:
                    continue
                news_sources_by_dep[current_dep].append(
                    build_news_source(news_type or base_url, base_url, terms)
                )

            for platform_name, query_prefix, channel in platform_source_templates:
                key = (current_dep, platform_name)
                if key in platform_added:
                    continue
                news_sources_by_dep[current_dep].append(
                    build_platform_search_source(
                        dep_name=current_dep,
                        platform_name=platform_name,
                        query_prefix=query_prefix,
                        keywords=terms,
                        channel=channel,
                    )
                )
                platform_added.add(key)

        if sentiment_like:
            company_cell = source_site or news_type
            if company_cell and company_cell not in {"企业名称", "例如：XXX公司"}:
                watch_type = "positive"
                if "反向" in remark:
                    watch_type = "negative"
                elif "正向" in remark:
                    watch_type = "positive"

                parts = re.split(r"[、，,；;。\n]+", company_cell)
                for part in parts:
                    name = clean(part)
                    if not name or name in {"企业名称", "例如：XXX公司"}:
                        continue
                    if len(name) < 2:
                        continue
                    companies_by_dep[current_dep].append(
                        {
                            "name": name,
                            "aliases": [],
                            "watch_type": watch_type,
                        }
                    )
                    sentiment_sources_by_dep[current_dep].append(
                        build_sentiment_search_source(current_dep, name)
                    )

    return news_sources_by_dep, sentiment_sources_by_dep, companies_by_dep, departments_seen


def dedup_companies(items: list[dict]) -> list[dict]:
    seen: set[str] = set()
    out: list[dict] = []
    for it in items:
        key = clean(it.get("name"))
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def dedup_sources(items: list[dict]) -> list[dict]:
    seen: set[tuple] = set()
    out: list[dict] = []
    for it in items:
        key = (
            clean(it.get("name")),
            clean(it.get("source_type")),
            clean(it.get("base_url")),
            clean(it.get("source_channel")),
            clean(it.get("query_prefix")),
            tuple(clean(k) for k in it.get("keywords", []) if clean(k)),
        )
        if not key[0] or not key[2] or key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def write_yaml_configs(
    output_dir: Path,
    news_sources_by_dep: dict[str, list[dict]],
    sentiment_sources_by_dep: dict[str, list[dict]],
    companies_by_dep: dict[str, list[dict]],
    departments_seen: set[str],
):
    departments = sorted(
        set(departments_seen)
        | set(news_sources_by_dep.keys())
        | set(sentiment_sources_by_dep.keys())
        | set(companies_by_dep.keys())
    )

    news_departments = []
    sentiment_departments = []
    legacy_departments = []
    watch_departments = []

    for dep in departments:
        dep_news = dedup_sources(news_sources_by_dep.get(dep, []))
        dep_sentiment = dedup_sources(sentiment_sources_by_dep.get(dep, []))
        dep_companies = dedup_companies(companies_by_dep.get(dep, []))

        if not dep_news:
            dep_news = [
                build_news_source(
                    name=f"{dep}默认来源",
                    base_url="https://www.gov.cn",
                    keywords=[],
                )
            ]

        combined_sources = dedup_sources(dep_news + dep_sentiment)

        news_departments.append({"name": dep, "sources": dep_news})
        sentiment_departments.append({"name": dep, "sources": dep_sentiment})
        legacy_departments.append({"name": dep, "sources": combined_sources})
        watch_departments.append(
            {
                "name": dep,
                "sources": combined_sources,
                "companies": dep_companies,
            }
        )

    (output_dir / "sources_news.yaml").write_text(
        yaml.safe_dump({"departments": news_departments}, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    (output_dir / "sources_sentiment.yaml").write_text(
        yaml.safe_dump({"departments": sentiment_departments}, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    # (output_dir / "sources.yaml").write_text(
    #     yaml.safe_dump({"departments": legacy_departments}, allow_unicode=True, sort_keys=False),
    #     encoding="utf-8",
    # )
    # (output_dir / "watchlists.yaml").write_text(
    #     yaml.safe_dump({"departments": watch_departments}, allow_unicode=True, sort_keys=False),
    #     encoding="utf-8",
    # )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--excel", required=True, help="Path to excel file")
    parser.add_argument("--output-dir", default="configs", help="Output config dir")
    args = parser.parse_args()

    excel_path = Path(args.excel)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    news_sources_by_dep, sentiment_sources_by_dep, companies_by_dep, departments_seen = parse_excel(excel_path)
    write_yaml_configs(
        output_dir,
        news_sources_by_dep,
        sentiment_sources_by_dep,
        companies_by_dep,
        departments_seen,
    )

    total_news_sources = sum(len(v) for v in news_sources_by_dep.values())
    total_sentiment_sources = sum(len(v) for v in sentiment_sources_by_dep.values())
    total_companies = sum(len(v) for v in companies_by_dep.values())
    print(
        "Done. "
        f"departments={len(departments_seen)} "
        f"news_sources={total_news_sources} "
        f"sentiment_sources={total_sentiment_sources} "
        f"companies={total_companies}"
    )


if __name__ == "__main__":
    main()
