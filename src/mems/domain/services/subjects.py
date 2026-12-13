"""Partition-local subject keys. No identity or alias inference."""
from __future__ import annotations

import hashlib
import re
import unicodedata

GENERIC_NAMES = frozenset({
    "i", "me", "my", "myself", "you", "your", "yourself", "he", "she", "it",
    "they", "them", "we", "us", "his", "her", "their", "our", "user", "the user",
    "assistant", "agent", "someone", "person", "speaker", "speaker_a", "speaker_b",
    "我", "你", "他", "她", "我们", "他们", "用户", "助手", "对方", "本人", "@owner",
})


def normalize_subject(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def subject_key(kind: str, name: str | None = None) -> str | None:
    if kind == "legacy_unknown":
        return None
    if kind == "owner":
        return "owner"
    normalized = normalize_subject(name or "")
    if kind != "named" or not normalized or normalized in GENERIC_NAMES:
        raise ValueError("invalid_subject")
    return "named:" + hashlib.sha256(normalized.encode()).hexdigest()


def contains_name(text: str, name: str) -> bool:
    normalized = normalize_subject(name)
    if not normalized:
        return False
    left = r"(?<![\w])" if normalized[0].isascii() and normalized[0].isalnum() else ""
    right = r"(?![\w])" if normalized[-1].isascii() and normalized[-1].isalnum() else ""
    return bool(re.search(left + re.escape(normalized) + right, normalize_subject(text)))
