"""Read-only WebUI index over the same bundled records as the chat commands."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .presentation import record_lines
from .rendering import image_data_url

PAGE_SIZE = 12
CATEGORIES = {
    "all": ("全部", "跨分类查找"),
    "items": ("物品", "获取方式与用途"),
    "crops": ("作物", "种子、品种与生长"),
    "recipes": ("菜谱", "食材与品质要求"),
    "neighbors": ("友邻", "生日、喜好与能力"),
    "creatures": ("生物", "出没地与捕捉条件"),
    "flowers": ("花卉", "花系与杂交亲本"),
    "islands": ("星屿", "各星屿的特产"),
    "starsea": ("星海", "区域与探索点位"),
}
_PRIORITY = {
    "items": ("获取方式", "用途", "品质"),
    "crops": ("种子来源", "生长时间", "获取方式", "作物品种"),
    "recipes": ("食材", "对应菜肴", "厨具", "体力"),
    "neighbors": ("生日", "最喜欢的礼物", "友邻能力", "不喜欢的礼物"),
    "creatures": ("出没地", "出没时间", "季节", "天气"),
    "flowers": ("花系", "杂交亲本", "颜色", "品质"),
    "islands": ("区域", "特产", "资源", "生物"),
    "starsea": ("区域", "特产", "点位", "生物"),
}


def _normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text)


@dataclass(frozen=True)
class _Entry:
    display: dict[str, Any]
    names: tuple[str, ...]
    name_keys: tuple[str, ...]
    values: tuple[str, ...]
    icon: Path | None

    def rank(self, query: str, words: list[str], key: str) -> int | None:
        if query in self.names:
            return 0
        if any(key in name for name in self.name_keys):
            return 1
        values = self.name_keys + self.values
        if any(key in value for value in values) or (
            len(words) > 1
            and all(any(word in value for value in values) for word in words)
        ):
            return 2
        return None


def _format_fields(row: dict[str, Any], category: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    if category == "crops" and row.get("kind"):
        fields["作物品种"] = str(row["kind"])
    if category == "starsea" and row.get("code"):
        fields["区域代号"] = str(row["code"])
    current = ""
    for line in record_lines(row, max_line_chars=960):
        if not line:
            continue
        label, separator, value = line.partition("：")
        if re.match(r"^\d+\. ", line) or line == "…":
            current = current or "步骤"
            fields[current] = "\n".join(filter(None, (fields.get(current), line)))
        elif separator:
            current = ""
            if label not in {"来源", "适用范围"}:
                fields[
                    "杂交亲本"
                    if category == "flowers" and label == "作物亲本"
                    else label
                ] = value
        else:
            current = line
    return fields


def _entry(row: dict[str, Any], name: str, category: str, icon: Path | None) -> _Entry:
    if category == "items":
        details = row.get("details") or {}
        acquisition = next(
            (
                fact["value"]
                for fact in details.get("facts", [])
                if fact.get("label") == "获取方式" and fact.get("value")
            ),
            None,
        )
        if acquisition:
            row = {**row, "acquire": row.get("acquire") or acquisition}
    elif category == "neighbors" and not row.get("description"):
        row = {**row, "description": row.get("intro_text")}
    elif category == "starsea" and not row.get("description"):
        row = {**row, "description": row.get("detail")}

    fields = _format_fields(row, category)
    subtitle = fields.pop("分类", "")
    summary = fields.pop("描述", "") or fields.pop("摘要", "")
    quick = [
        (label, fields.pop(label)) for label in _PRIORITY[category] if label in fields
    ]
    aliases = row.get("aliases") or []
    if isinstance(aliases, str):
        aliases = [aliases]
    names = tuple(
        _normalize(text) for text in [name, *aliases] if isinstance(text, str)
    )
    return _Entry(
        icon=icon,
        display={
            "name": name,
            "category": CATEGORIES[category][0],
            "subtitle": subtitle,
            "summary": summary,
            "quick": quick,
            "details": list(fields.items()),
        },
        names=names,
        name_keys=tuple("".join(_words(text)) for text in names),
        values=tuple(
            "".join(_words(_normalize(value)))
            for value in (
                CATEGORIES[category][0],
                subtitle,
                summary,
                *dict(quick).values(),
                *fields.values(),
            )
            if value
        ),
    )


class Codex:
    def __init__(
        self,
        load: Callable[[str], tuple[str, str, list[dict[str, Any]]] | None],
        name_of: Callable[[dict[str, Any]], str],
        icon_of: Callable[[dict[str, Any]], Path | None],
    ) -> None:
        self._load = load
        self._name_of = name_of
        self._icon_of = icon_of
        self._index: dict[str, list[_Entry]] = {}

    def _entries(self, category: str) -> list[_Entry]:
        if category not in self._index:
            dataset = self._load(CATEGORIES[category][0])
            self._index[category] = [
                _entry(row, name, category, self._icon_of(row))
                for row in (dataset[2] if dataset else [])
                if (name := self._name_of(row))
            ]
        return self._index[category]

    def browse(self, category: str, query: str, page: int) -> dict[str, Any]:
        category_ids = list(CATEGORIES)[1:] if category == "all" else [category]
        query = _normalize(query)
        words = _words(query)
        key = "".join(words)
        ranked: tuple[list[_Entry], ...] = ([], [], [])
        if not query or key:
            for category_id in category_ids:
                for entry in self._entries(category_id):
                    rank = entry.rank(query, words, key) if query else 0
                    if rank is not None:
                        ranked[rank].append(entry)
        matches = ranked[0] + ranked[1] + ranked[2]
        total = len(matches)
        pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        page = min(page, pages)
        start = (page - 1) * PAGE_SIZE
        items = []
        for entry in matches[start : start + PAGE_SIZE]:
            item = dict(entry.display)
            if icon := image_data_url(entry.icon, max_bytes=32 * 1024):
                item["icon"] = icon
            items.append(item)
        return {
            "categories": [
                {"id": key, "name": name, "hint": hint}
                for key, (name, hint) in CATEGORIES.items()
            ],
            "items": items,
            "total": total,
            "page": page,
            "pages": pages,
        }
