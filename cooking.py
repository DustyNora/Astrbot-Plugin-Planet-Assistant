"""Match recipe slots to catalog food tags without changing recipe terminology."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from typing import Any

# Player-facing labels can differ from the tags in the bundled recipe export.
RECIPE_TAGS = {
    "鱼类": "鱼",
    "河鱼": "淡水鱼",
    "水果类": "水果",
    "蔬菜类": "蔬菜",
    "谷物类": "谷物",
    "虾类": "虾",
    "蟹类": "蟹",
    "素食": "素菜",
}
CROP_TAGS = {"水果作物": "水果", "蔬菜作物": "蔬菜", "谷类作物": "谷物"}
CATEGORY_TAGS = {
    *RECIPE_TAGS.values(),
    "海鱼",
    "淡水鱼",
    "蘑菇",
    "鲜花",
    "贝类",
    "海鲜",
    "海胆",
    "荤菜",
    "龙虾",
    "蛋",
    "奶",
    "肉",
    "主食",
    "炖菜",
    "烧烤",
    "炒菜",
    "甜点",
    "汤羹",
    "饮品",
    "炸物",
}
SEAFOOD_TAGS = {"虾", "龙虾", "蟹", "贝类", "海胆"}
QUALITY_TAGS = {"紫色", "金色"}
# In the bundled recipe table, B has no color predicate; A and S use exact tags.
SLOT_QUALITY = {"B": "", "A": "紫色", "S": "金色", "普通": "", "稀有": "紫色"}
DISPLAY_TAGS = {tag: label for label, tag in RECIPE_TAGS.items() if label != "河鱼"}
DISPLAY_TAGS["竹子"] = "竹笋"  # Never substitute the material or tree named 竹子.
RULE_QUALITY = {"": "B", "紫色": "A", "金色": "S"}
EXAMPLE_QUALITY_ORDER = {"蓝色": 0, "白色": 1, "紫色": 2, "金色": 3}
CookingData = tuple[list[dict[str, Any]], dict[str, dict[str, list[str]]]]

# Previous catalog names for the same recipe IDs, including legacy display aliases.
LEGACY_RECIPE_NAMES = {
    2110025: "甜瓜花茶",
    2110031: "梦幻鲜风龙虾锅",
    2110102: "恬恬莓米酿",
    2110116: "梦幻百香满溢杯",
    2110302: "菠香烤鱼串",
    2110306: "水果烤虾拼盘",
    2110310: "梦幻奇迹蔬龙虾",
    2110338: "阳光波波蛋糕",
}
# Prefer the player-facing category slots for this dish, both in display and reverse lookup.
# The raw client ingredient list is preserved in the snapshot, not treated as substitutions.
CATEGORY_RECIPES = {2110033}
# Extra searchable aliases when the client recipe name differs from the guide name.
RECIPE_ALIASES = {2110117: ("梦幻甜瓜莓梦汁",)}


def _recipe_rows(
    recipes: list[dict[str, Any]],
    catalog_dishes: dict[str, dict[str, Any]],
    client_recipes: list[dict[str, Any]],
) -> Iterator[tuple[dict[str, Any], bool]]:
    by_name = {row["name"]: row for row in recipes if row.get("name")}
    merged = dict(by_name)
    for client_row in client_recipes:
        name = client_row.get("name")
        if not name:
            continue
        rid = client_row["recipeId"]
        old_name = LEGACY_RECIPE_NAMES.get(rid, name)
        old = by_name.get(old_name, {})
        aliases = list(
            dict.fromkeys(
                [
                    *(old.get("aliases") or []),
                    old_name,
                    *RECIPE_ALIASES.get(rid, ()),
                ]
            )
        )
        category_slots = rid in CATEGORY_RECIPES and bool(old.get("ingredients"))
        slots = (
            old["ingredients"]
            if category_slots
            else _exported_slots(client_row["materials"], old.get("ingredients") or [])
        )
        if not slots:
            continue
        source = {
            "site": "随包菜谱图鉴" if category_slots else "客户端菜谱",
            "scope": (
                "食材按图鉴的水果颜色分类展示，不把客户端原始材料视为可互换食材。"
                if category_slots
                else "配方来自 revision 1774107，以游戏内当前资料为准。"
            ),
        }
        merged[old_name] = {
            **old,
            "name": name,
            "recipeId": rid,
            "outputId": client_row["outputId"],
            "aliases": [alias for alias in aliases if alias != name],
            "ingredients": slots,
            "cooker": client_row["cooker"],
            "quality": client_row["quality"],
            "cookingLevel": client_row.get("cookingLevel"),
            "source": source,
        }
    for key, row in merged.items():
        if row.get("source", {}).get("site") == "客户端菜谱":
            yield row, True
            continue
        if "recipeId" in row or not isinstance(row.get("ingredients"), list):
            yield row, False
            continue
        dish = catalog_dishes.get(key, {})
        exports = [
            r
            for r in (dish.get("details") or {}).get("recipes", ())
            if r.get("type") == "dish"
        ]
        slots = (
            _exported_slots(exports[0].get("materials"), row["ingredients"])
            if len(exports) == 1
            else None
        )
        yield ({**row, "ingredients": slots}, True) if slots else (row, False)


def _item_facts(row: dict[str, Any]) -> dict[str, Any]:
    return {
        fact["label"]: fact["value"]
        for fact in (row.get("details") or {}).get("facts", [])
        if isinstance(fact, dict) and "label" in fact and "value" in fact
    }


def _item_tags(row: dict[str, Any], facts: dict[str, Any]) -> set[str]:
    tags = set(str(facts.get("食材标签") or "").split("、")) - {""}
    if "毒性" in tags:
        return set()
    if crop_tag := CROP_TAGS.get(facts.get("作物类别")):
        tags.add(crop_tag)
    if tags & {"淡水鱼", "海鱼"}:
        tags.add("鱼")
    if tags & SEAFOOD_TAGS:
        tags.add("海鲜")
    if tags & {"鱼", "海鲜", "肉", "蛋", "奶"}:
        tags.add("荤菜")
    if tags & {"水果", "蔬菜", "谷物", "鲜花"}:
        tags.add("素菜")
    return tags


def _tag(label: str) -> str:
    return "竹子" if label == "竹笋" else RECIPE_TAGS.get(label, label)


def _exported_slots(materials: Any, readable: list[dict]) -> list[dict] | None:
    """Use a complete, understood rule set; never fill an uncertain slot by guessing."""
    if not isinstance(materials, list) or not materials:
        return None
    known = defaultdict(list)
    for slot in readable:
        known[frozenset(map(_tag, slot.get("names") or ()))].append(slot)
    display = []
    for material in materials:
        kind = material.get("kind")
        quantity = material.get("quantity")
        if type(quantity) is not int or not 1 <= quantity <= 99:
            return None
        if kind == "fixed" and material.get("id") and material.get("name"):
            tags = [material["name"]]
            quality = "B"
        elif kind == "tag" and isinstance(rule := material.get("rule"), str):
            grades = set()
            tags = []
            for branch in rule.split("|"):
                terms = branch.split("&")
                if not all(
                    token.startswith("食材_") and len(token) > 3 for token in terms
                ):
                    return None
                tokens = {token.removeprefix("食材_") for token in terms}
                labels, colors = tokens - QUALITY_TAGS, tokens & QUALITY_TAGS
                if len(labels) != 1 or len(colors) > 1:
                    return None
                tags.extend(labels)
                grades.add(RULE_QUALITY[next(iter(colors), "")])
            if len(grades) != 1:
                return None
            quality = grades.pop()
        else:
            return None
        slots = known[frozenset(map(_tag, tags))]
        previous = slots.pop(0) if slots else {}
        names = previous.get("names") or [DISPLAY_TAGS.get(tag, tag) for tag in tags]
        display.append(
            {
                **previous,
                "names": names,
                "quality": quality,
                "quantity": quantity,
                **({"fixedId": material["id"]} if kind == "fixed" else {}),
            }
        )
    return display


def ingredient_tags(row: dict[str, Any]) -> list[str]:
    facts = _item_facts(row)
    if "毒性" in str(facts.get("食材标签", "")).split("、"):
        return ["毒性（不作食材）"]
    tags = _item_tags(row, facts)
    return sorted(DISPLAY_TAGS.get(tag, tag) for tag in tags - QUALITY_TAGS)


def _is_category(tag: str) -> bool:
    return tag in CATEGORY_TAGS or tag.endswith(("水果", "蔬菜"))


def _examples(candidates: list[tuple[dict[str, Any], str]]) -> list[str]:
    """Prefer common items and different crops rather than several variants of one."""
    examples = {}
    for row, family in sorted(
        candidates,
        key=lambda match: EXAMPLE_QUALITY_ORDER.get(match[0].get("quality"), 4),
    ):
        examples.setdefault(family, row["name"])
        if len(examples) == 3:
            break
    return list(examples.values())


def index_recipes(
    recipes: list[dict[str, Any]],
    catalog: list[dict[str, Any]],
    *,
    client_recipes: list[dict[str, Any]] | None = None,
) -> CookingData:
    """Return display recipes and per-item uses, grouped by the original slot label."""
    foods: dict[str, list[tuple[dict[str, Any], set[str], str]]] = defaultdict(list)
    dishes: dict[str, dict[str, Any]] = {}
    items_by_id = {}
    items_by_name = defaultdict(list)
    for item in catalog:
        if not item.get("name"):
            continue
        items_by_id[str(item.get("id", "")).removeprefix("xinggu:")] = item
        items_by_name[item["name"]].append(item)
        if item.get("category") == "菜肴":
            dishes[item["name"]] = item
        facts = _item_facts(item)
        tags = _item_tags(item, facts)
        family = facts.get("作物品种") or item["name"]
        for tag in tags - QUALITY_TAGS:
            foods[tag].append((item, tags, family))

    display = []
    uses: dict[str, dict[str, list[str]]] = {}
    for recipe, from_export in _recipe_rows(recipes, dishes, client_recipes or []):
        recipe_name = recipe.get("name")
        if not recipe_name or not isinstance(recipe.get("ingredients"), list):
            display.append(recipe)
            continue
        dish = items_by_id.get(str(recipe.get("outputId")), {})
        if dish.get("category") == "菜肴" and dish.get("icon"):
            recipe = {**recipe, "icon": dish["icon"]}
        slots = []
        for slot in recipe["ingredients"]:
            labels = slot.get("names") or []
            tags = [_tag(label) for label in labels]
            quality = slot.get("quality")
            if quality not in SLOT_QUALITY:
                slots.append(slot)
                continue
            required = SLOT_QUALITY[quality]
            examples = {}
            for label, tag in zip(labels, tags):
                category = label if _is_category(tag) else ""
                if fixed_id := slot.get("fixedId"):
                    fixed = items_by_id.get(str(fixed_id))
                    candidates = [(fixed, fixed["name"])] if fixed else []
                else:
                    candidates = [
                        (row, family)
                        for row, item_tags, family in foods.get(tag, ())
                        if not required or required in item_tags
                    ]
                    if not category and tag != "竹子" and not from_export:
                        candidates.extend(
                            (row, label)
                            for row in items_by_name[label]
                            if (
                                not required
                                or required in _item_tags(row, _item_facts(row))
                            )
                            and "毒性" not in str(_item_facts(row).get("食材标签", ""))
                        )
                if category and candidates:
                    examples[label] = _examples(candidates)
                for item, _ in candidates:
                    names = uses.setdefault(item["name"], {}).setdefault(category, [])
                    if recipe_name not in names:
                        names.append(recipe_name)
            slots.append({**slot, "examples": examples})
        display.append({**recipe, "ingredients": slots})
    return display, uses
