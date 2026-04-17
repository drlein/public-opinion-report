from __future__ import annotations

import hashlib


def sha1_text(value: str) -> str:
    return hashlib.sha1(value.encode("utf-8", errors="ignore")).hexdigest()


def normalize_content(value: str) -> str:
    return " ".join((value or "").split())


def build_url_hash(url: str) -> str:
    return sha1_text((url or "").strip())


def build_content_hash(content: str) -> str:
    return sha1_text(normalize_content(content))
