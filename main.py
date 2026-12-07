# Adapted from the original Yunzai implementation in this repository.
# Keep the supported feature list accurate as additional subsystems are ported.
from __future__ import annotations

import base64
import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star

from .api_client import PlanetApiClient, PlanetApiError
from .community import query_prices, query_rankings
from .official_market import (
    COOKIE_ENV,
    MarketCookieInvalid,
    MarketLoginRequired,
    OfficialMarketClient,
    render_crop_board,
    render_own_prices,
    render_shop,
)
from .presentation import join_reply, record_lines
from .rendering import (
    BACKGROUND_MIME_TYPES,
    DEFAULT_BACKGROUNDS,
    SCENES,
    background_file,
    image_data_url,
    image_document,
    markdown_text,
)

PREFIX_RE = re.compile(
    r"(?i)^(?:#星布谷地|#杏鲍菇|#星布|planet(?=[\s\u4e00-\u9fff]|$)|"
    r"pp(?=[\s\u4e00-\u9fff]|$)|p(?=[\s\u4e00-\u9fff]|$))",
)
DISPATCHED_KEY = "astrbot_plugin_planet_assistant.dispatched"
OFFICIAL_MARKET_ACTIONS = {"官方菜价", "官方商店", "菜市看板"}
ONLINE_ACTIONS = {
    "菜价": query_prices,
    "今日菜价": query_prices,
    "排行": query_rankings,
    "巨物榜": query_rankings,
}
PLUGIN_ROOT = Path(__file__).parent
PLUGIN_NAME = "astrbot_plugin_planet_assistant"
DATA_DIR = PLUGIN_ROOT / "resources" / "data"
FULL_DATA_DIR = PLUGIN_ROOT / "resources" / "data-full"
BRAND_ICON = PLUGIN_ROOT / "resources" / "branding" / "planet-app-icon.png"
COVER_ART = PLUGIN_ROOT / "resources" / "branding" / "planet-apk-cover.jpg"
GUIDE_FIELDS = (
    "category",
    "tasks",
    "pitfalls",
    "dailyMustDo",
    "description",
    "summary",
    "posterSteps",
)
DEFAULT_SEARCH_FIELDS = ("ingredients", "effects", "cooker", "category")

DATASET_MAP: dict[str, tuple[str, str, str | None]] = {
    "图鉴": ("catalog.json", "综合图鉴", "items"),
    "物品": ("catalog.json", "物品图鉴", "items"),
    "items": ("catalog.json", "综合图鉴", "items"),
    "菜谱": ("recipes.json", "菜谱", None),
    "食谱": ("recipes.json", "菜谱", None),
    "recipes": ("recipes.json", "菜谱", None),
    "友邻": ("neighbors.json", "友邻", "items"),
    "好友": ("neighbors.json", "友邻", "items"),
    "neighbors": ("neighbors.json", "友邻", "items"),
    "星屿": ("island-maps.json", "星屿", "islands"),
    "岛屿": ("island-maps.json", "星屿", "islands"),
    "islands": ("island-maps.json", "星屿", "islands"),
    "花卉": ("flowers.json", "花卉", "flowers"),
    "花": ("flowers.json", "花卉", "flowers"),
    "creatures": ("creatures.json", "生物", "items"),
    "生物": ("creatures.json", "生物", "items"),
    "作物": ("crops.json", "作物", "crops"),
    "crops": ("crops.json", "作物", "crops"),
    "星海": ("ref_starsea.json", "星海", "species"),
    "攻略": ("guides.json", "新手攻略", None),
    "站点资料": ("community-reference.json", "站点离线资料", "items"),
    "游戏资料": ("game-reference.json", "游戏资料", "items"),
}


def _normalize(text: str) -> str:
    return " ".join(text.strip().split())


def _parse_command(message: str) -> str | None:
    text = _normalize(message)
    match = PREFIX_RE.match(text)
    return text[match.end() :].strip() if match else None


def _load_json(filename: str, *, full: bool = False) -> Any:
    base = FULL_DATA_DIR if full else DATA_DIR
    path = base / filename
    try:
        with path.open("r", encoding="utf-8") as fp:
            return json.load(fp)
    except FileNotFoundError:
        logger.warning("Planet Assistant data file missing: %s", path)
    except (OSError, json.JSONDecodeError) as exc:
        logger.error("Unable to read Planet Assistant data %s: %s", path, exc)
    return {}


def _records(value: Any, nested_key: str | None = None) -> list[dict[str, Any]]:
    if (
        nested_key
        and isinstance(value, dict)
        and isinstance(value.get(nested_key), list)
    ):
        return [row for row in value[nested_key] if isinstance(row, dict)]
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    if isinstance(value, dict):
        for key in ("data", "list", "items", "result"):
            nested = value.get(key)
            if isinstance(nested, list):
                return [row for row in nested if isinstance(row, dict)]
        return [row for row in value.values() if isinstance(row, dict)]
    return []


def _merge_records(
    primary: list[dict[str, Any]], secondary: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Merge records by display name, keeping richer primary fields on conflicts."""
    merged: list[dict[str, Any]] = []
    index: dict[str, dict[str, Any]] = {}
    for record in [*primary, *secondary]:
        name = _record_name(record).casefold()
        if not name:
            merged.append(record)
            continue
        existing = index.get(name)
        if existing is None:
            clone = dict(record)
            index[name] = clone
            merged.append(clone)
        else:
            for key, value in record.items():
                if key == "aliases":
                    existing[key] = list(
                        dict.fromkeys(
                            _as_text_list(existing.get(key)) + _as_text_list(value)
                        )
                    )
                elif key not in existing or existing[key] in (None, "", [], {}):
                    existing[key] = value
    return merged


def _crop_records(value: Any) -> list[dict[str, Any]]:
    """Flatten crop kinds and their varieties into searchable records."""
    records: list[dict[str, Any]] = []
    for crop in _records(value, "crops"):
        kind = str(crop.get("kind", "")).strip()
        for variety in _records(crop, "varieties"):
            records.append({"kind": kind, **variety})
    return records


def _flower_records(value: Any) -> list[dict[str, Any]]:
    return _merge_records(_records(value, "flowers"), _records(value, "crossbreed"))


def _island_records(value: Any) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for region in _records(value, "regions"):
        islands = _records(region, "islands")
        records.append(
            {
                **{key: item for key, item in region.items() if key != "islands"},
                "islands": [island["name"] for island in islands if island.get("name")],
            }
        )
        for island in islands:
            records.append(
                {
                    "region": region.get("name", ""),
                    "season": region.get("season", ""),
                    **island,
                }
            )
    return records


def _starsea_records(value: Any) -> list[dict[str, Any]]:
    records = _records(value, "species")
    for map_record in _records(value, "maps"):
        points = _records(map_record, "points")
        records.append(
            {
                "name": map_record.get("name"),
                "code": map_record.get("code"),
                "note": map_record.get("note"),
                "points": [point["name"] for point in points if point.get("name")],
            }
        )
        records.extend(
            {"region": map_record.get("name", ""), **point} for point in points
        )
    return records


def _record_name(row: dict[str, Any]) -> str:
    for key in (
        "name",
        "名称",
        "title",
        "item_name",
        "food_name",
        "result",
        "display_name",
        "kind",
    ):
        value = row.get(key)
        if value is not None and str(value).strip():
            return _normalize(str(value))
    return ""


def _full_data_rows(filename: str) -> list[dict[str, Any]]:
    value = _load_json(filename, full=True)
    if filename == "crops.json":
        return _crop_records(value)
    if filename == "flowers.json":
        return _flower_records(value)
    if filename == "island-maps.json":
        return _island_records(value)
    if filename == "ref_starsea.json":
        return _starsea_records(value)
    return _records(value)


class PlanetAssistantPlugin(Star):
    """AstrBot-native migration of the original Planet Assistant."""

    def __init__(self, context: Context, config: AstrBotConfig | None = None):
        super().__init__(context)
        self.config = config
        self._datasets: dict[tuple[str, bool], Any] = {}
        self._api = PlanetApiClient()
        self._market = OfficialMarketClient()
        self._market_enabled = (
            config is not None and config.get("official_market_enabled") is True
        )
        groups = config.get("enabled_group_ids", []) if config else []
        self._enabled_group_ids = self._normalize_group_ids(groups)
        self._reply_mode = str(config.get("reply_mode", "text")) if config else "text"
        if self._reply_mode not in {"text", "image", "markdown"}:
            self._reply_mode = "text"
        configured_backgrounds = config.get("scene_backgrounds", {}) if config else {}
        self._scene_backgrounds = {
            **DEFAULT_BACKGROUNDS,
            **(
                {
                    key: value
                    for key, value in configured_backgrounds.items()
                    if isinstance(value, str)
                }
                if isinstance(configured_backgrounds, dict)
                else {}
            ),
        }
        self._plugin_data = {
            "enabled_group_ids": sorted(self._enabled_group_ids),
            "reply_mode": self._reply_mode,
            "scene_backgrounds": dict(self._scene_backgrounds),
        }
        self._web_api_registered = False
        register = getattr(context, "register_web_api", None) if context else None
        if callable(register):
            self._register_settings_api(context)

    @staticmethod
    def _normalize_group_ids(value: Any) -> set[str]:
        if isinstance(value, str):
            values = re.split(r"[,，\s]+", value)
        elif isinstance(value, (list, tuple, set)):
            values = list(value)
        else:
            values = []
        normalized: set[str] = set()
        for item in values:
            group_id = str(item).strip()
            if group_id:
                normalized.add(group_id)
        return normalized

    def _register_settings_api(self, context: Context) -> None:
        register = getattr(context, "register_web_api", None)
        if not callable(register):
            return
        register(
            f"/{PLUGIN_NAME}/settings", self._get_settings, ["GET"], "星布谷地助手设置"
        )
        register(
            f"/{PLUGIN_NAME}/settings",
            self._save_settings,
            ["POST"],
            "保存星布谷地助手设置",
        )
        register(
            f"/{PLUGIN_NAME}/backgrounds/<scene>",
            self._get_background,
            ["GET"],
            "读取场景背景预览",
        )
        register(
            f"/{PLUGIN_NAME}/guide-media/<key>",
            self._get_guide_media,
            ["GET"],
            "读取攻略封面或图文卡",
        )
        self._web_api_registered = True

    async def _get_background(self, scene: str):
        from astrbot.api.web import error_response, json_response, request

        scenes = list(DEFAULT_BACKGROUNDS)
        try:
            index = int(scene)
        except (TypeError, ValueError):
            return error_response("背景不存在", status_code=404)
        if not 0 <= index < len(scenes):
            return error_response("背景不存在", status_code=404)
        scene_name = scenes[index]
        custom_path = request.query.get("path", "")
        source_map = (
            {scene_name: custom_path} if custom_path else self._scene_backgrounds
        )
        image = background_file(PLUGIN_ROOT, source_map, scene_name)
        if image is None:
            return error_response("背景文件不可用", status_code=404)
        mime = BACKGROUND_MIME_TYPES.get(image.suffix.lower())
        if not mime:
            return error_response("不支持的背景格式", status_code=415)
        try:
            if image.stat().st_size > 5 * 1024 * 1024:
                return error_response("背景文件过大", status_code=404)
            encoded = base64.b64encode(image.read_bytes()).decode("ascii")
        except OSError:
            return error_response("背景文件暂时无法读取", status_code=500)
        return json_response({"image_url": f"data:{mime};base64,{encoded}"})

    def _poster_records(self) -> list[dict[str, Any]]:
        return _records(self._dataset("game-reference.json"), "items")

    @staticmethod
    def _guide_card_path(key: str) -> Path | None:
        if re.fullmatch(r"[a-z0-9-]{1,48}", key):
            return PLUGIN_ROOT / "resources" / "guide-cards" / f"{key}.png"
        return None

    async def _get_guide_media(self, key: str):
        from astrbot.api.web import error_response, json_response

        path = {"brand": BRAND_ICON, "cover": COVER_ART}.get(key)
        if path is None and any(
            row.get("card") == key for row in self._poster_records()
        ):
            path = self._guide_card_path(key)
        url = image_data_url(path)
        if not url:
            return error_response("图片文件不可用", status_code=404)
        return json_response({"image_url": url})

    async def _get_settings(self):
        from astrbot.api.web import json_response

        payload = dict(self._plugin_data)
        payload["game_reference"] = {"items": self._poster_records()}
        return json_response(payload)

    async def _save_settings(self):
        from astrbot.api.web import error_response, json_response, request

        payload = await request.json(default={})
        if not isinstance(payload, dict):
            return error_response("设置格式无效", status_code=400)
        groups = self._normalize_group_ids(
            payload.get("enabled_group_ids", self._enabled_group_ids)
        )
        if len(groups) > 300:
            return error_response("最多配置 300 个群号", status_code=400)
        if any(not re.fullmatch(r"\d{3,32}", group) for group in groups):
            return error_response("群号需为 3 到 32 位数字", status_code=400)
        mode = payload.get("reply_mode", "text")
        if mode not in {"text", "image", "markdown"}:
            return error_response("不支持的回复方式", status_code=400)
        backgrounds = payload.get("scene_backgrounds", {})
        if not isinstance(backgrounds, dict):
            return error_response("背景设置格式无效", status_code=400)
        clean_backgrounds = dict(DEFAULT_BACKGROUNDS)
        for scene, value in backgrounds.items():
            if scene not in DEFAULT_BACKGROUNDS or not isinstance(value, str):
                continue
            value = value.strip()
            if len(value) > 240:
                return error_response("背景路径过长", status_code=400)
            candidate = Path(value)
            if candidate.is_absolute() or ".." in candidate.parts:
                return error_response("背景只能使用插件内相对路径", status_code=400)
            if value:
                image = background_file(PLUGIN_ROOT, {scene: value}, scene)
                if image is None:
                    return error_response(f"背景文件不存在：{scene}", status_code=400)
            else:
                image = None
            if image is not None and image.suffix.lower() not in BACKGROUND_MIME_TYPES:
                return error_response(f"背景格式不支持：{scene}", status_code=400)
            if image is not None and image.stat().st_size > 5 * 1024 * 1024:
                return error_response(f"背景文件过大：{scene}", status_code=400)
            clean_backgrounds[scene] = value
        config = self.config
        saved_config = None
        try:
            if config is not None:
                saved_config = {
                    key: config.get(key)
                    for key in ("enabled_group_ids", "reply_mode", "scene_backgrounds")
                }
                config["enabled_group_ids"] = sorted(groups)
                config["reply_mode"] = mode
                config["scene_backgrounds"] = clean_backgrounds
                save = getattr(config, "save_config", None)
                if callable(save):
                    save()
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            if config is not None and saved_config is not None:
                for key, value in saved_config.items():
                    config[key] = value
            logger.warning("Unable to persist Planet Assistant settings: %s", exc)
            return error_response("保存设置失败，设置未更改", status_code=500)
        self._enabled_group_ids = groups
        self._reply_mode = mode
        self._scene_backgrounds = clean_backgrounds
        self._plugin_data = {
            "enabled_group_ids": sorted(groups),
            "reply_mode": mode,
            "scene_backgrounds": clean_backgrounds,
        }
        return json_response(self._plugin_data)

    async def _reply(
        self,
        event: AstrMessageEvent,
        text: str,
        action: str,
        *,
        force_image: bool = False,
        guide: bool = False,
        card: str = "",
    ):
        if (
            not force_image
            and self._reply_mode == "markdown"
            and event.get_platform_name()
            in {
                "qq_official",
                "qq_official_webhook",
            }
        ):
            return event.make_result().message(markdown_text(text)).use_markdown(True)
        if force_image and card:
            try:
                path = self._guide_card_path(card)
                if path is not None and path.is_file():
                    return event.image_result(str(path))
            except (OSError, RuntimeError, TypeError, ValueError) as exc:
                logger.warning("Planet Assistant guide card unavailable: %s", exc)
        if force_image or self._reply_mode == "image":
            scene = SCENES.get(action, "图鉴与资料")
            try:
                background = background_file(
                    PLUGIN_ROOT, self._scene_backgrounds, scene
                )
                url = await self.html_render(
                    image_document(
                        self._output_title(text, action),
                        text,
                        background,
                        branding=BRAND_ICON,
                        cover=COVER_ART if guide else None,
                    ),
                    {},
                )
                return event.image_result(url)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Planet Assistant image render failed: %s", exc)
                return event.plain_result(text)
        return event.plain_result(text)

    async def _reply_text_for_empty_mode(
        self, event: AstrMessageEvent, text: str, action: str
    ):
        return event.plain_result(text)

    @staticmethod
    def _output_title(text: str, action: str) -> str:
        lines = text.splitlines()
        return (lines[0].strip() if lines else "")[:80] or action

    @staticmethod
    def _group_allowed(event: AstrMessageEvent, group_ids: set[str]) -> bool:
        if not group_ids:
            return True
        try:
            is_private = event.is_private_chat()
        except (AttributeError, TypeError, ValueError):
            is_private = False
        if is_private:
            return True
        try:
            # AstrMessageEvent.get_group_id() is the documented cross-platform API;
            # non-group sessions return an empty ID and are never treated as groups.
            group_id = event.get_group_id()
        except (AttributeError, TypeError, ValueError):
            group_id = None
        return bool(group_id) and str(group_id).strip() in group_ids

    async def _query_market(
        self, event: AstrMessageEvent, action: str, query: str
    ) -> str:
        if not (event.is_admin() and event.is_private_chat()):
            return "请用管理员账号私聊查询。"
        if not self._market_enabled:
            return "官方市集未启用，可在插件设置里打开。"
        if len(query) > 40:
            return "关键词太长，试试只输入名称。"
        cookie = os.getenv(COOKIE_ENV, "")
        if not cookie.strip():
            return "还没配置市集登录。设置方法见插件说明。"
        try:
            if action == "菜市看板":
                return render_crop_board(await self._market.crop_board(cookie), query)
            data = await self._market.shop_home(cookie)
            return (render_shop if action == "官方商店" else render_own_prices)(
                data, query
            )
        except MarketLoginRequired:
            return "市集登录已过期或无效，请重新登录并更新配置。"
        except MarketCookieInvalid:
            return "市集登录配置有误，请按插件说明检查。"
        except PlanetApiError:
            return "市集助手暂时查不到，试试 p菜价。"

    def _dataset(self, filename: str, *, full: bool = False) -> Any:
        key = (filename, full)
        if key not in self._datasets:
            self._datasets[key] = _load_json(filename, full=full)
        return self._datasets[key]

    def _help_text(self, event: AstrMessageEvent) -> str:
        lines = [
            "星布谷地 · 游戏资料助手",
            "输入指令前缀 `p`，例如 `p图鉴 树胶`。在指令后加上名称或关键词即可查资料。",
            "",
            "【模糊查找】",
            "默认先显示名称或别名完整命中的条目，再列出包含关键词的相关条目；可用于快速找变体。",
            "例：`p作物 番茄` 先看番茄，再看瘦小番茄、丰硕番茄等品种。",
            "",
            "【精确查找】",
            "加上「精确」仅显示名称或别名完整匹配的条目。",
            "例：`p作物 精确 丰硕番茄`、`p图鉴 精确 树脂胶`。",
            "",
            "【游戏资料】",
            "`p图鉴 树胶`、`p菜谱 清炖草鱼汤`、`p友邻 云果`：查询道具、菜谱和友邻资料。",
            "`p作物 番茄`、`p花卉 白冰凌花`、`p杂交 奶桃冰凌花`：查询作物与花卉。",
            "`p星屿 竹叶之屿`、`p星海 竹夜之屿`、`p生物 樱鳟`：查询探索图鉴。",
            "`p游戏资料 禾夏`、`p游戏资料 领取奖励`：查询开局选星系和领奖流程。",
            "`p攻略 开荒`、`p攻略 鱼线 变红` 可按标题、别名和正文找攻略。",
            "`p图文 钓鱼` 直接发图文卡；`p搜索 钓鱼` 同时查图鉴和攻略。",
            "`p列表 菜谱`、`p列表 生物` 或 `p列表 友邻` 查看分类清单。资料可以离线查询。",
            "",
            "【星光小站】",
            "`p菜价 辣椒` 查询公开菜价；`p排行 樱鳟` 查询巨物榜。数据来自玩家投稿，不代表官方实时价格。",
            "",
            "前缀也支持 `pp`、`planet`、`#星布`、`#星布谷地`、`#杏鲍菇`；",
            "也可以用 `/planet 图鉴 树胶`。",
        ]
        if self._market_enabled and event.is_admin() and event.is_private_chat():
            lines += [
                "",
                "【星布谷地市集助手】",
                "仅管理员私聊可查：`p官方菜价`、`p官方商店`、`p菜市看板`。",
            ]
        return "\n".join(lines)

    def _find_dataset(self, kind: str) -> tuple[str, str, list[dict[str, Any]]] | None:
        spec = DATASET_MAP.get(kind.strip().lower())
        if not spec:
            return None
        filename, title, nested_key = spec
        if filename == "guides.json":
            rows = _merge_records(
                self._poster_records(), _records(self._dataset(filename))
            )
        elif filename in {"community-reference.json", "game-reference.json"}:
            rows = _records(self._dataset(filename), nested_key)
        else:
            data = self._dataset(filename, full=True)
            if filename == "catalog.json":
                rows = _records(data, nested_key)
                names = {_record_name(row).casefold() for row in rows}
                aliases = [
                    {"name": _record_name(row), "aliases": row["aliases"]}
                    for row in _records(self._dataset("items.json"))
                    if row.get("aliases") and _record_name(row).casefold() in names
                ]
                rows = _merge_records(rows, aliases)
            elif filename == "crops.json":
                rows = _crop_records(data)
            elif filename == "island-maps.json":
                rows = _island_records(data)
            elif filename == "flowers.json":
                rows = _flower_records(data)
            elif filename == "ref_starsea.json":
                rows = _starsea_records(data)
            else:
                rows = _records(data, nested_key)
                if filename in {"recipes.json", "neighbors.json"}:
                    rows = _merge_records(rows, _records(self._dataset(filename)))
        return title, filename, rows

    @staticmethod
    def _search(
        rows: list[dict[str, Any]],
        query: str,
        limit: int = 5,
        secondary: list[dict[str, Any]] | None = None,
        *,
        exact: bool = False,
        search_fields: tuple[str, ...] = (),
    ) -> list[dict[str, Any]]:
        needle = _search_key(query)
        words = re.findall(r"[^\W_]+", needle)
        if not words:
            return []
        compact = "".join(words)
        hits: tuple[list[dict[str, Any]], ...] = ([], [], [])
        for row in _merge_records(rows, secondary or []):
            names = [_record_name(row), *_as_text_list(row.get("aliases"))]
            keys = [_search_key(name) for name in names if name]
            if needle in keys:
                hits[0].append(row)
                continue
            if exact:
                continue
            name_values = [
                _compact_search(key) for key in (*keys, str(row.get("code") or ""))
            ]
            if any(compact in value for value in name_values):
                hits[1].append(row)
                continue
            fields = (*DEFAULT_SEARCH_FIELDS, *search_fields)
            values = name_values + [
                _compact_search(value)
                for field in dict.fromkeys(fields)
                for value in _search_texts(row.get(field))
            ]
            if any(compact in value for value in values) or (
                len(words) > 1
                and all(any(word in value for value in values) for word in words)
            ):
                hits[2].append(row)
        return (hits[0] + hits[1] + hits[2])[:limit]

    @staticmethod
    def _parse_query(query: str) -> tuple[str, bool]:
        text = query.strip()
        match = re.match(r"^(精确|模糊)(?=$|[：:\s])", text)
        if not match:
            return text, False
        name = text[match.end() :].lstrip().removeprefix("：").removeprefix(":")
        return name.strip(), match[1] == "精确"

    @staticmethod
    def _render_records(
        query: str, rows: list[dict[str, Any]], *, exact: bool = False
    ) -> str:
        if not rows:
            if exact:
                return f"没找到名称或别名为「{query}」的条目。去掉「精确」试试。"
            return f"没找到「{query}」，试试更短的关键词。"
        blocks = []
        for row in rows:
            name = _record_name(row)
            title = name[:80] if name else ""
            if (
                row.get("verified") == "beta"
                and isinstance(row.get("source"), str)
                and row.get("tasks")
            ):
                row = {
                    **row,
                    "source": {
                        "site": row["source"],
                        "scope": "测试期资料，以当前游戏为准。",
                    },
                }
            lines = record_lines(row)
            blocks.append("\n".join(([title] if title else []) + lines))
        return join_reply([block for block in blocks if block]) or "暂无详细资料。"

    @staticmethod
    def _list_text(title: str, rows: list[dict[str, Any]]) -> str:
        names = list(
            dict.fromkeys(name[:80] for row in rows if (name := _record_name(row)))
        )
        if not names:
            return f"{title}暂无条目。"
        lines = ["、".join(names[i : i + 5]) for i in range(0, min(len(names), 100), 5)]
        if len(names) > 100:
            lines.append("只显示前 100 项。")
        return join_reply([title + "\n" + "\n".join(lines)])

    async def _dispatch(self, event: AstrMessageEvent, body: str):
        if event.get_extra(DISPATCHED_KEY, False):
            return
        event.set_extra(DISPATCHED_KEY, True)
        if not self._group_allowed(event, self._enabled_group_ids):
            yield event.plain_result("这个群尚未启用查询。")
            return
        action, _, query = body.partition(" ")
        action = action.casefold()
        if not action or action in {"帮助", "help", "菜单"}:
            yield await self._reply(event, self._help_text(event), action)
            return
        if action in {"列表", "清单"}:
            if not query:
                yield await self._reply_text_for_empty_mode(
                    event, "试试 p列表 菜谱 或 p列表 星屿。", action
                )
                return
            dataset = self._find_dataset(query)
            if dataset is None:
                yield await self._reply_text_for_empty_mode(
                    event, "没找到这个分类，发送 p帮助 查看指令。", action
                )
                return
            title, filename, rows = dataset
            if filename == "island-maps.json":
                rows = [row for row in rows if "islands" in row]
            elif filename == "ref_starsea.json":
                rows = [row for row in rows if "code" in row]
            yield await self._reply(event, self._list_text(title, rows), action)
            return
        if action in OFFICIAL_MARKET_ACTIONS:
            yield await self._reply(
                event, await self._query_market(event, action, query), action
            )
            return
        if action in ONLINE_ACTIONS:
            if query.startswith(("发布", "提交")):
                yield await self._reply_text_for_empty_mode(
                    event, "这里可以查询，不能发布。", action
                )
                return
            if action in {"菜价", "今日菜价"} and query.startswith("图片"):
                yield await self._reply_text_for_empty_mode(
                    event, "暂不支持图片，试试 p菜价。", action
                )
                return
            if len(query) > 40:
                yield await self._reply_text_for_empty_mode(
                    event, "关键词太长，试试只输入名称。", action
                )
                return
            try:
                text = await ONLINE_ACTIONS[action](self._api, query)
            except PlanetApiError as exc:
                logger.warning("Planet Assistant community query failed: %s", exc)
                text = "星光小站暂时无法访问，稍后再试。"
            yield await self._reply(event, text, action)
            return
        query, exact_mode = self._parse_query(query)
        force_image = action == "图文"
        if action in {"攻略", "指南", "图文"}:
            action = "攻略"
        if action in {"图鉴搜索", "搜索"}:
            action = "图鉴搜索"
        if action in {"杂交", "花卉杂交"}:
            if not query:
                yield await self._reply_text_for_empty_mode(
                    event, "试试 p杂交 奶桃冰凌花。", action
                )
                return
            rules = _records(self._dataset("crossbreed.json"))
            full_rules = _records(
                self._dataset("flowers.json", full=True), "crossbreed"
            )
            matches = self._search(
                rules, query, limit=5, secondary=full_rules, exact=exact_mode
            )
            yield await self._reply(
                event, self._render_records(query, matches, exact=exact_mode), action
            )
            return
        limit = 5
        if action == "图鉴搜索":
            rows = []
            for kind in (
                "图鉴",
                "菜谱",
                "友邻",
                "花卉",
                "生物",
                "作物",
                "星屿",
                "攻略",
            ):
                dataset = self._find_dataset(kind)
                if dataset:
                    rows.extend(dataset[2])
            limit = 8
            if not query:
                yield await self._reply_text_for_empty_mode(
                    event, "试试 p搜索 竹笋、鹤玉或钓鱼。", action
                )
                return
            matches = self._search(
                rows, query, limit=limit, exact=exact_mode, search_fields=GUIDE_FIELDS
            )
            yield await self._reply(
                event, self._render_records(query, matches, exact=exact_mode), action
            )
            return
        dataset = self._find_dataset(action)
        if dataset:
            _, filename, rows = dataset
            if not query:
                yield await self._reply_text_for_empty_mode(
                    event,
                    "试试 p图文 钓鱼 或 p图文 星锚。"
                    if force_image
                    else f"试试 p{action} 名称或关键词，或用 p{action} 精确 完整名称或别名。\n看清单用 p列表 {action}。",
                    action,
                )
                return
            search_fields = (
                GUIDE_FIELDS
                if filename
                in {"guides.json", "community-reference.json", "game-reference.json"}
                else ()
            )
            matches = self._search(
                rows,
                query,
                limit=1 if force_image else limit,
                exact=exact_mode,
                search_fields=search_fields,
            )
            if not matches and filename == "recipes.json" and not exact_mode:
                ingredient_rows = _full_data_rows("neighbors.json") + _full_data_rows(
                    "catalog.json"
                )
                matches = self._search(ingredient_rows, query, limit=5)
            text = self._render_records(query, matches, exact=exact_mode)
            if force_image and not matches:
                yield event.plain_result(text)
                return
            yield await self._reply(
                event,
                text,
                action,
                force_image=force_image,
                guide=len(matches) == 1 and bool(matches[0].get("posterSteps")),
                card=str(matches[0].get("card", "")) if force_image and matches else "",
            )
            return
        yield event.plain_result("没找到这条指令，发送 p帮助 看看。")

    @filter.regex(PREFIX_RE.pattern)
    async def on_planet_command(self, event: AstrMessageEvent):
        body = _parse_command(event.message_str)
        if body is not None:
            async for result in self._dispatch(event, body):
                yield result

    @filter.command("planet")
    async def planet_slash_command(self, event: AstrMessageEvent):
        _, _, body = _normalize(event.message_str).partition(" ")
        async for result in self._dispatch(event, body):
            yield result

    async def terminate(self):
        await self._market.close()
        await self._api.close()
        self._datasets.clear()


def _as_text_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if item is not None]
    if isinstance(value, str):
        return [value]
    return []


def _search_key(text: str) -> str:
    return _normalize(unicodedata.normalize("NFKC", text)).casefold()


def _compact_search(text: str) -> str:
    return re.sub(r"[\W_]+", "", _search_key(text))


def _search_texts(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _search_texts(item)
    elif isinstance(value, dict):
        # Index readable nested fields, not source metadata or JSON property names.
        for key in (
            "title",
            "detail",
            "doneCondition",
            "name",
            "names",
            "anyOf",
            "desc",
        ):
            yield from _search_texts(value.get(key))
