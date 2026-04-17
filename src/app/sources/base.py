from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass
class RawItem:
    source_name: str
    source_url: str
    url: str
    title: str
    published_at: datetime | None
    content: str


class SourceAdapter(Protocol):
    def fetch_items(self, since: datetime, until: datetime, keywords: list[str] | None = None) -> list[RawItem]:
        ...
