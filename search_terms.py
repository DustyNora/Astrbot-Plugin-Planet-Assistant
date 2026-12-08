"""Conservative spelling and vocabulary assistance, never used in exact mode."""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

try:
    from pypinyin import lazy_pinyin
except ImportError:  # Existing installations can still use aliases and local data.
    lazy_pinyin = None

_SYNONYMS = (
    ("淡水鱼", "河鱼", "湖鱼"),
    ("海鱼", "咸水鱼"),
    ("鱼类", "鱼肉"),
    ("番茄", "西红柿"),
    ("土豆", "马铃薯", "洋芋"),
    ("玉米", "苞米"),
    ("卷心菜", "包菜", "洋白菜", "圆白菜"),
    ("胡萝卜", "红萝卜"),
    ("菠萝", "凤梨"),
    ("百香果", "西番莲"),
    ("稻米", "水稻", "大米"),
    ("谷物类", "谷物", "谷类"),
    ("蔬菜类", "蔬菜"),
    ("水果类", "水果"),
    ("贝类", "贝壳类"),
    ("蘑菇", "菌菇", "菌类"),
    ("电脑", "计算机"),
    ("笔记本电脑", "手提电脑", "笔电"),
    ("钓鱼", "垂钓"),
    ("杂交", "培育杂交"),
    ("工具升级", "升级工具"),
    ("竹夜之屿", "竹叶之屿"),
)
_CANONICAL = {term: group[0] for group in _SYNONYMS for term in group}
_TERMS = re.compile("|".join(sorted(_CANONICAL, key=len, reverse=True)))
_HAN = re.compile(r"[\u3400-\u9fff]{2,40}")


def compact(text: str) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


def canonical(text: str) -> str:
    return _TERMS.sub(lambda m: _CANONICAL[m[0]], text)


def meaning_match(words: list[str], values: list[str] | tuple[str, ...]) -> bool:
    normalized = [canonical(value) for value in values if value]
    return all(any(canonical(word) in value for value in normalized) for word in words)


@lru_cache(maxsize=8192)
def _sounds(text: str) -> tuple[str, ...]:
    if lazy_pinyin is None or not _HAN.fullmatch(text):
        return ()
    return tuple(lazy_pinyin(text))


def sound_rank(query: str, names: list[str] | tuple[str, ...]) -> int | None:
    target = _sounds(query)
    if not target:
        return None
    partial = False
    for name in names:
        syllables = _sounds(name)
        if target == syllables:
            return 0
        if len(target) >= 3 and any(
            syllables[i : i + len(target)] == target
            for i in range(len(syllables) - len(target) + 1)
        ):
            partial = True
    return 1 if partial else None
