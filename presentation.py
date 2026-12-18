"""Player-facing formatting for the bundled game data."""

from __future__ import annotations

from itertools import groupby
from typing import Any

# The bundled datasets mix display fields with import metadata and raw game IDs.
# Only known player-facing fields belong in a chat reply.
FIELDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("分类", ("subcategory", "category", "creatureType")),
    ("品质", ("quality", "grade")),
    ("收获等级", ("harvestGrades",)),
    ("花系", ("family",)),
    ("颜色", ("colors",)),
    ("描述", ("description",)),
    ("摘要", ("summary",)),
    ("步骤", ("posterSteps",)),
    ("作物亲本", ("parents", "inputs")),
    ("杂交结果", ("outputs",)),
    ("种植方法", ("layout",)),
    ("前提", ("precondition",)),
    ("杂交提示", ("probNote",)),
    (
        "获取方式",
        (
            "acquire",
            "acquisition",
            "details.acquisition",
            "obtain",
            "giteeDetail.crops_way",
        ),
    ),
    ("种子来源", ("giteeDetail.seeds_way",)),
    ("生长时间", ("giteeDetail.time",)),
    ("用途", ("usage", "derivedUsage")),
    ("售价", ("sellPrice",)),
    ("购买价", ("buyPrice",)),
    ("价格说明", ("priceSource",)),
    ("兑换码", ("code",)),
    ("奖励", ("reward",)),
    ("适用服务器", ("scope", "server")),
    ("有效期", ("validUntil",)),
    ("归属", ("issuer",)),
    ("厨具", ("cooker",)),
    ("烹饪等级", ("cookingLevel",)),
    ("食材", ("ingredients", "slots")),
    ("食材分类", ("foodTags",)),
    ("体力", ("stamina", "strength")),
    ("效果", ("effects", "buff")),
    ("风味", ("cuisine",)),
    ("解锁条件", ("unlock", "unlockNote")),
    ("职业", ("job",)),
    ("生日", ("birthday",)),
    ("家乡", ("origin",)),
    ("最喜欢的礼物", ("giftGuide.喜爱", "giftLikes", "likes")),
    ("好感礼物", ("giftGuide.好感",)),
    ("不喜欢的礼物", ("giftGuide.反感", "giftDislikes")),
    ("友邻能力", ("giftGuide.功能",)),
    ("区域", ("region", "area")),
    ("季节", ("season",)),
    ("出没地", ("habitat",)),
    ("出没时间", ("time",)),
    ("天气", ("weather",)),
    ("特产", ("specialty", "specialties")),
    ("资源", ("resources",)),
    ("生物", ("creature", "creatures")),
    ("树木", ("trees",)),
    ("花卉", ("flowers",)),
    ("星屿", ("islands",)),
    ("点位", ("points",)),
    ("任务", ("tasks",)),
    ("每日必做", ("dailyMustDo",)),
    ("注意", ("pitfalls", "note", "notes", "kind_note")),
    ("提示", ("tip",)),
    ("来源", ("source.site",)),
    ("适用范围", ("source.scope",)),
)
LIST_FIELDS = {"任务", "每日必做", "注意"}
MAX_REPLY_CHARS = 1400
OFFICIAL_SITES = {
    "《星布谷地》官方网站",
    "《星布谷地》官方兑换页面",
    "《星布谷地》官方网站首页与活动页",
    "《星布谷地》官方网站 · PTPL1204 兑换页",
    "星布谷地官网首页",
    "星布谷地官方公告",
    "星布谷地官方活动",
}
OFFICIAL_PREFIXES = ("《星布谷地》官方", "星布谷地官方", "星布谷地官网")


def is_official_source(row: dict) -> bool:
    source = row.get("source")
    site = source.get("site") if isinstance(source, dict) else ""
    text = source if isinstance(source, str) else ""
    return bool(
        row.get("official") is True
        or row.get("verified") == "official"
        or site in OFFICIAL_SITES
        or (isinstance(site, str) and site.startswith(OFFICIAL_PREFIXES))
        or text.startswith(("官方公告", "官方公开资料", "官方"))
    )


def source_label(row: dict) -> str:
    """Collapse every non-official source into one community label."""
    return "官方来源" if is_official_source(row) else "社区来源"


def _get(row: dict, path: str) -> Any:
    value: Any = row
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def _text(value: Any) -> str:
    if isinstance(value, str):
        return " ".join(value.split())
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, list):
        parts = [_text(item) for item in value[:12]]
        result = "、".join(dict.fromkeys(part for part in parts if part))
        return result + "等" if result and len(value) > 12 else result
    if isinstance(value, dict):
        for key in ("names", "anyOf"):
            if names := _text(value.get(key)):
                if quality := _text(value.get("quality")):
                    return f"{names}（{quality}）"
                return names
        if place := _text(value.get("place")):
            return " · ".join(
                filter(
                    None, (place, _text(value.get("time")), _text(value.get("weather")))
                )
            )
        if title := _text(value.get("title")):
            if condition := _text(value.get("doneCondition")):
                return f"{title}（{condition}）"
            return title
        if name := _text(value.get("name")):
            if desc := _text(value.get("desc")):
                return f"{name}：{desc}"
            if tier := _text(value.get("tier")):
                return f"{name} {tier}"
            return name
        return _text(value.get("desc"))
    return ""


def _ingredient_text(slot: Any) -> str:
    if not isinstance(slot, dict):
        return _text(slot)
    quality = _text(slot.get("quality"))
    details = [quality] if quality else []
    if names := slot.get("names"):
        label = " 或 ".join(_text(name) for name in names)
        for name, examples in slot.get("examples", {}).items():
            prefix = f"{name}例如：" if len(names) > 1 else "例如："
            details.append(prefix + _text(examples))
    elif label := _text(slot.get("type")):
        if alternatives := slot.get("anyOf"):
            details.append("可选：" + " 或 ".join(_text(name) for name in alternatives))
    else:
        return _text(slot)
    return f"{label}（{'；'.join(details)}）" if details else label


def _ingredient_lines(slots: list, *, label: str = "食材") -> list[str]:
    parts = []
    for slot, same_slots in groupby(map(_ingredient_text, slots)):
        count = len(list(same_slots))
        if slot:
            parts.append(f"{slot} ×{count}" if count > 1 else slot)
    lines = [f"{label}：" + " ＋ ".join(parts)] if parts else []
    notes = dict.fromkeys(
        note
        for slot in slots
        if isinstance(slot, dict)
        if (note := _text(slot.get("note")))
    )
    if notes:
        lines.append("食材说明：" + "；".join(notes))
    return lines


def _poster_step_text(value: Any) -> str:
    if not isinstance(value, dict):
        return _text(value)
    title = _text(value.get("title"))
    detail = _text(value.get("detail"))
    return f"{title}：{detail}" if title and detail else title or detail


def record_lines(row: dict, *, max_line_chars: int = 240) -> list[str]:
    lines: list[str] = []
    for label, paths in FIELDS:
        if label == "用途":
            usage = list(
                dict.fromkeys(
                    value
                    for path in paths
                    if (raw_value := _get(row, path))
                    for value in (
                        [_text(item) for item in raw_value]
                        if isinstance(raw_value, list)
                        else [_text(raw_value)]
                    )
                    if value
                )
            )
            if usage:
                lines.append(f"用途：{'；'.join(usage)}")
            continue
        for path in paths:
            raw = _get(row, path)
            if label == "来源":
                if _text(raw) or row.get("source") or row.get("verified"):
                    lines.append(f"{label}：{source_label(row)}")
                    break
                continue
            if label == "效果" and raw:
                value = _text(raw)
                if chance := _text(row.get("buffChance")):
                    value = f"{value}（触发概率 {chance}）"
                if value:
                    lines.append(f"{label}：{value}")
                    break
                continue
            if label == "食材" and isinstance(raw, list):
                ingredient_label = (
                    "对应菜肴" if row.get("category") == "奇迹盛宴" else label
                )
                if ingredients := _ingredient_lines(raw, label=ingredient_label):
                    lines.extend(ingredients)
                    break
                continue
            if label == "步骤" and isinstance(raw, list):
                items = [_poster_step_text(item) for item in raw[:8]]
                items = [item for item in items if item]
            elif label in LIST_FIELDS and isinstance(raw, list):
                items = [_text(item) for item in raw[:8]]
            else:
                items = []
            if items:
                items = list(dict.fromkeys(items))
                if lines:
                    lines.append("")
                if label != "步骤":
                    lines.append(label)
                lines.extend(f"{index}. {item}" for index, item in enumerate(items, 1))
                if len(raw) > 8:
                    lines.append("…")
                break
            if value := _text(raw):
                lines.append(f"{label}：{value}")
                break
    return [
        line[: max_line_chars - 1].rstrip() + "…"
        if len(line) > max_line_chars
        else line
        for line in lines
    ]


def join_reply(blocks: list[str]) -> str:
    """Keep whole lines rather than cutting a field mid-sentence."""
    lines = "\n\n".join(blocks).splitlines()
    suffix = "内容较多，试试更具体的名称。"
    if len("\n".join(lines)) <= MAX_REPLY_CHARS:
        return "\n".join(lines)
    kept = []
    length = 0
    for line in lines:
        if length + len(line) + 1 > MAX_REPLY_CHARS - len(suffix) - 2:
            break
        kept.append(line)
        length += len(line) + 1
    return "\n".join(kept).rstrip() + "\n\n" + suffix
