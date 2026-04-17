from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path
import re

import openpyxl
import yaml


def clean(v):
    if v is None:
        return ""
    return str(v).strip()


def build_category_terms(news_type: str) -> list[str]:
    raw = clean(news_type)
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

    terms = []
    seen = set()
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


def parse_excel(excel_path: Path):
    wb = openpyxl.load_workbook(excel_path)
    ws = wb[wb.sheetnames[0]]

    sources_by_dep = defaultdict(list)
    companies_by_dep = defaultdict(list)
    departments_seen = set()

    current_dep = ""
    current_section = ""

    for row in ws.iter_rows(min_row=2, values_only=True):
        dep, _, industry_category, news_type, source_site, remark = row
        dep = clean(dep)
        industry_category = clean(industry_category)
        news_type = clean(news_type)
        source_site = clean(source_site)
        remark = clean(remark)

        if dep:
            current_dep = dep
            departments_seen.add(dep)
        if industry_category:
            current_section = industry_category

        if not current_dep:
            continue

        if current_section == "新闻咨询类":
            if source_site and "http" in source_site:
                urls = re.findall(r"https?://[^\s，。；;）)]+", source_site)
                for url in urls:
                    if not url.startswith("http"):
                        continue
                    host = re.match(r"https?://[^/]+", url)
                    if not host:
                        continue
                    category_terms = build_category_terms(news_type)

                    sources_by_dep[current_dep].append(
                        {
                            "name": news_type or "新闻来源",
                            "base_url": host.group(0),
                            "source_type": "gov",
                            "list_path": "/",
                            "list_selector": "a",
                            "date_selector": None,
                            "keywords": category_terms,
                        }
                    )

        if current_section == "舆情信息类":
            if news_type and news_type not in {"企业名称", "例如：XXX公司"}:
                watch_type = "positive"
                if "反向" in remark:
                    watch_type = "negative"
                elif "正向" in remark:
                    watch_type = "positive"

                parts = re.split(r"[、，,；;。\n]+", news_type)
                for part in parts:
                    name = part.strip()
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

    return sources_by_dep, companies_by_dep, departments_seen


def dedup_items(items, key):
    seen = set()
    out = []
    for it in items:
        k = it[key]
        if not k or k in seen:
            continue
        seen.add(k)
        out.append(it)
    return out


def write_yaml_configs(output_dir: Path, sources_by_dep, companies_by_dep, departments_seen):
    departments = sorted(set(departments_seen) | set(sources_by_dep.keys()) | set(companies_by_dep.keys()))

    sources_payload = {"departments": []}
    watch_payload = {"departments": []}

    for dep in departments:
        dep_sources = dedup_items(sources_by_dep.get(dep, []), "base_url")
        dep_companies = dedup_items(companies_by_dep.get(dep, []), "name")

        if not dep_sources:
            dep_sources = [
                {
                    "name": f"{dep}默认来源",
                    "base_url": "https://www.gov.cn",
                    "source_type": "gov",
                    "list_path": "/",
                    "list_selector": "a",
                    "date_selector": None,
                    "keywords": [],
                }
            ]

        sources_payload["departments"].append({"name": dep, "sources": dep_sources})
        watch_payload["departments"].append({"name": dep, "companies": dep_companies})

    (output_dir / "sources.yaml").write_text(yaml.safe_dump(sources_payload, allow_unicode=True, sort_keys=False), encoding="utf-8")
    (output_dir / "watchlists.yaml").write_text(yaml.safe_dump(watch_payload, allow_unicode=True, sort_keys=False), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--excel", required=True, help="Path to excel file")
    parser.add_argument("--output-dir", default="configs", help="Output config dir")
    args = parser.parse_args()

    excel_path = Path(args.excel)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    sources_by_dep, companies_by_dep, departments_seen = parse_excel(excel_path)
    write_yaml_configs(output_dir, sources_by_dep, companies_by_dep, departments_seen)

    total_sources = sum(len(v) for v in sources_by_dep.values())
    total_companies = sum(len(v) for v in companies_by_dep.values())
    print(f"Done. departments={len(departments_seen)} sources={total_sources} companies={total_companies}")


if __name__ == "__main__":
    main()
