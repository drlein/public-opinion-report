from __future__ import annotations

from dataclasses import dataclass


@dataclass
class CompanyWatch:
    id: int
    company_name: str
    aliases: list[str]


def match_companies(text: str, companies: list[CompanyWatch]) -> list[tuple[int, str, float]]:
    haystack = text or ""
    matches: list[tuple[int, str, float]] = []
    for company in companies:
        candidates = [company.company_name] + [a for a in company.aliases if a]
        for token in candidates:
            token = token.strip()
            if token and token in haystack:
                confidence = 1.0 if token == company.company_name else 0.8
                matches.append((company.id, token, confidence))
                break
    return matches
