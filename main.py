# Adapted from the original Yunzai implementation in this repository.
# Keep the supported feature list accurate as additional subsystems are ported.
from __future__ import annotations

import asyncio
import base64
import json
import random
import re
import unicodedata
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star

from .ai_search import (
    MAX_EVIDENCE,
    MAX_QUESTION,
    MODEL_KEY,
    answer_question,
    chat_models,
)
from .api_client import PlanetApiClient, PlanetApiError
from .backgrounds import (
    clear_background_cache,
    resolve_background_url,
    scene_background,
)
from .community import (
    query_consignment,
    query_invites,
    query_planet_share,
    query_prices,
    query_rankings,
    query_shop,
    query_team_up,
    query_wanted,
)
from .cooking import CookingData, index_recipes, ingredient_tags
from .live_reference import (
    DEFAULT_REFRESH_MINUTES,
    DIRECT_ACTIONS,
    REFRESH_MINUTES_KEY,
    REFRESH_MODE_KEY,
    LiveReferenceRefresh,
    refresh_minutes,
)
from .miyoushe import MiyousheClient, query_miyoushe
from .official_market import (
    MarketCookieInvalid,
    MarketLoginRequired,
    OfficialMarketClient,
    render_crop_board,
    render_own_prices,
    render_shop,
)
from .online_search import OnlineGameSearch
from .presentation import is_official_source, join_reply, record_lines
from .rendering import (
    BACKGROUND_MIME_TYPES,
    DEFAULT_BACKGROUNDS,
    IMAGE_WIDTH,
    MAX_BACKGROUND_URL_LENGTH,
    SCENES,
    background_file,
    background_url,
    image_document,
    image_viewport_height,
    markdown_text,
)
from .reply_media import (
    MAX_REPLY_IMAGES,
    QQ_PLATFORMS,
    QUERY_BUTTON_ID,
    AssetLinker,
    ReplyButton,
    ReplyImage,
    load_icon_manifest,
    local_icon,
    qq_button_row,
    source_link,
)
from .reply_modes import (
    COMMAND_IDS,
    GROUP_IDS,
    MODES,
    clean_overrides,
    reply_options,
    resolve_mode,
)
from .search_terms import compact as _compact_search
from .search_terms import meaning_match, sound_rank

PREFIX_RE = re.compile(r"(?i)^/(?:planet|星布谷地|杏鲍菇|星布)(?=[\s\u4e00-\u9fff]|$)")
AI_PREFIX_RE = re.compile(r"(?i)^/(?:pp|sou|智搜)(?=[\s\u3400-\u9fff]|$)")
DISPATCHED_KEY = "astrbot_plugin_planet_assistant.dispatched"
OFFICIAL_MARKET_ACTIONS = {"官方菜价", "官方商店", "菜市看板", "好星友市集", "市集"}
LIST_PAGE_SIZE = 35
LIST_PAGE = re.compile(r"^(.+?)\s*第\s*([0-9]{1,6})\s*页$")
ONLINE_ACTIONS = {
    "菜价": query_prices,
    "今日菜价": query_prices,
    "排行": query_rankings,
    "巨物榜": query_rankings,
    "格连商店": query_shop,
    "格连": query_shop,
    "组队": query_team_up,
    "联机组队": query_team_up,
    "邀请码": query_invites,
    "寄售": query_consignment,
    "求购": query_wanted,
    "星球分享": query_planet_share,
    "星球": query_planet_share,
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
DEFAULT_SEARCH_FIELDS = (
    "ingredients",
    "foodTags",
    "effects",
    "cooker",
    "category",
    "usage",
    "communityUsage",
    "recipes",
    "giftUse",
    "derivedUsage",
    "region",
    "habitat",
    "season",
    "time",
    "weather",
    "quality",
    "creatureType",
)

DATASET_MAP: dict[str, tuple[str, str, str | None]] = {
    "图鉴": ("catalog.json", "综合图鉴", "items"),
    "物品": ("catalog.json", "物品图鉴", "items"),
    "食材": ("catalog.json", "食材", "items"),
    "食材分类": ("catalog.json", "食材", "items"),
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
    "杂交": ("flowers.json", "花卉", "flowers"),
    "creatures": ("creatures.json", "生物", "items"),
    "生物": ("creatures.json", "生物", "items"),
    "鱼": ("creatures.json", "鱼类", "items"),
    "鱼类": ("creatures.json", "鱼类", "items"),
    "作物": ("crops.json", "作物", "crops"),
    "crops": ("crops.json", "作物", "crops"),
    "星海": ("ref_starsea.json", "星海", "species"),
    "攻略": ("guides.json", "新手攻略", None),
    "站点资料": ("community-reference.json", "站点离线资料", "items"),
    "游戏资料": ("game-reference.json", "游戏资料", "items"),
    "资料来源": ("taptap-reference.json", "社区资料索引", "items"),
    "wiki资料": ("wiki-reference.json", "星布谷地 BWIKI", "items"),
    "bwiki": ("wiki-reference.json", "星布谷地 BWIKI", "items"),
    "wiki": ("wiki-reference.json", "星布谷地 BWIKI", "items"),
    "兑换码": ("redeem-codes.json", "兑换码", "items"),
}


def _normalize(text: str) -> str:
    return " ".join(text.strip().split())


def _parse_command(message: str) -> str | None:
    text = _normalize(message)
    if match := AI_PREFIX_RE.match(text):
        return ("ai搜 " + text[match.end() :].strip()).rstrip()
    if match := PREFIX_RE.match(text):
        return text[match.end() :].strip()
    for prefix, action in sorted(
        DIRECT_ACTIONS.items(), key=lambda entry: len(entry[0]), reverse=True
    ):
        if not text.startswith("/" + prefix):
            continue
        remainder = text[len(prefix) + 1 :]
        if remainder and not (
            remainder[0].isspace() or "\u3400" <= remainder[0] <= "\u9fff"
        ):
            continue
        query = remainder.strip()
        return " ".join(part for part in (action, query) if part)
    return None


def _command_body(event: AstrMessageEvent) -> str | None:
    # WakingStage may remove a configured wake prefix from message_str; use
    # the unmodified source message to check for the required slash.
    original = getattr(getattr(event, "message_obj", None), "message_str", None)
    if isinstance(original, str) and original.strip():
        return _parse_command(original)
    return _parse_command(event.message_str)


class _PlanetCommandFilter(filter.CustomFilter):
    def filter(self, event: AstrMessageEvent, cfg: AstrBotConfig) -> bool:
        return _command_body(event) is not None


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
    if isinstance(value, dict) and isinstance(value.get("species"), list):
        records = _records(value, "species")
        for map_record in _records(value, "maps"):
            points = _records(map_record, "points")
            records.append(
                {
                    "name": map_record.get("name"),
                    "code": map_record.get("code"),
                    "note": map_record.get("note"),
                    "points": [point["name"] for point in points if point.get("name")],
                    "source": map_record.get("source", {}),
                }
            )
            records.extend(
                {"region": map_record.get("name", ""), **point} for point in points
            )
        return records
    records = []
    for bundle in _records(value):
        records.extend(_records(bundle, "species"))
        for map_record in _records(bundle, "maps"):
            points = _records(map_record, "points")
            records.append(
                {
                    "name": map_record.get("name"),
                    "code": map_record.get("code"),
                    "note": map_record.get("note"),
                    "points": [point["name"] for point in points if point.get("name")],
                    "source": map_record.get("source", {}),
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
        "code",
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


COPYABLE_CODE = re.compile(
    r"(?:星空码|兑换码|code)\s*[:：]?\s*([A-Za-z0-9_-]+)",
    re.IGNORECASE,
)
COPYABLE_INLINE = re.compile(
    r"(?:\s*[·•]\s*)?(?:星空码|兑换码|code)\s*[:：]?\s*[A-Za-z0-9_-]+",
    re.IGNORECASE,
)


def _copyable_codes(text: str) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            match.group(1)
            for line in text.splitlines()
            for match in COPYABLE_CODE.finditer(line)
        )
    )


def _hybrid_card_text(text: str) -> str:
    """Keep copy codes below the card instead of printing them twice."""
    lines = []
    for line in text.splitlines():
        cleaned = COPYABLE_INLINE.sub("", line).rstrip(" ·•")
        if cleaned.strip():
            lines.append(cleaned)
    return "\n".join(lines)


def _has_copyable_code(text: str) -> bool:
    return bool(_copyable_codes(text))


def _hybrid_text(text: str) -> str:
    """Keep one compact copy block; the card already contains the full listing."""
    codes = _copyable_codes(text)
    return "\n".join(("可复制", *codes)) if codes else ""


def _with_code_issuer(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Show the code owner as issuer so it is not mistaken for a neighbor hometown."""
    result = []
    for row in rows:
        if isinstance(row, dict) and row.get("origin"):
            origin = row["origin"]
            row = {key: value for key, value in row.items() if key != "origin"}
            row["issuer"] = row.get("issuer") or origin
        result.append(row)
    return result


class PlanetAssistantPlugin(Star):
    """AstrBot-native migration of the original Planet Assistant."""

    def __init__(self, context: Context, config: AstrBotConfig | None = None):
        super().__init__(context)
        self.config = config
        self._datasets: dict[tuple[str, bool], Any] = {}
        self._cooking: CookingData | None = None
        self._prices = None
        self._icons = load_icon_manifest(PLUGIN_ROOT / "resources")
        self._image_reference_mode = (
            config.get("image_reference_mode", "url") if config else "url"
        )
        if self._image_reference_mode not in {"url", "base64"}:
            self._image_reference_mode = "url"
        self._qq_images = AssetLinker(
            PLUGIN_ROOT / "resources", self._image_reference_mode
        )
        self._ai_search_lock = asyncio.Lock()
        self._api = PlanetApiClient()
        selected = (config or {}).get(MODEL_KEY, "")
        self._ai_model = selected.strip() if isinstance(selected, str) else ""
        self._ai_slots = asyncio.Semaphore(2)
        self._online_search = OnlineGameSearch()
        self._miyoushe = MiyousheClient()
        self._market_slots = asyncio.Semaphore(2)
        self._shop_names: set[str] | None = None
        self._market = OfficialMarketClient()
        self._market_enabled = (
            config is not None and config.get("official_market_enabled") is True
        )
        live_mode = config.get(REFRESH_MODE_KEY) if config is not None else None
        live_minutes = config.get(REFRESH_MINUTES_KEY) if config is not None else None
        self._live = LiveReferenceRefresh(
            "manual" if live_mode == "manual" else "auto",
            refresh_minutes(live_minutes) or DEFAULT_REFRESH_MINUTES,
        )
        groups = config.get("enabled_group_ids", []) if config else []
        self._enabled_group_ids = self._normalize_group_ids(groups)
        self._reply_mode = str(config.get("reply_mode", "text")) if config else "text"
        if self._reply_mode not in MODES:
            self._reply_mode = "text"
        self._reply_groups = clean_overrides(
            (config or {}).get("reply_group_modes"), GROUP_IDS
        )
        self._reply_commands = clean_overrides(
            (config or {}).get("reply_command_modes"), COMMAND_IDS
        )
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
            "image_reference_mode": self._image_reference_mode,
            MODEL_KEY: self._ai_model,
            "reply_group_modes": self._reply_groups,
            "reply_command_modes": self._reply_commands,
            "scene_backgrounds": dict(self._scene_backgrounds),
            REFRESH_MODE_KEY: self._live.mode,
            REFRESH_MINUTES_KEY: self._live.minutes,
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
            f"/{PLUGIN_NAME}/live-reference",
            self._get_live_status,
            ["GET"],
            "读取在线资料刷新状态",
        )
        register(
            f"/{PLUGIN_NAME}/live-reference/refresh",
            self._refresh_live_reference,
            ["POST"],
            "立即刷新在线资料",
        )
        register(
            f"/{PLUGIN_NAME}/backgrounds/<scene>",
            self._get_background,
            ["GET"],
            "读取场景背景预览",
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
        if custom_path and (url := background_url(custom_path)):
            image_url = await resolve_background_url(url)
            if not image_url:
                return error_response("背景图片暂时无法读取", status_code=404)
            return json_response({"image_url": image_url})
        source_map = (
            {scene_name: custom_path} if custom_path else self._scene_backgrounds
        )
        configured = source_map.get(scene_name, "")
        if isinstance(configured, str) and background_url(configured):
            image_url = await resolve_background_url(configured)
            if not image_url:
                return error_response("背景图片暂时无法读取", status_code=404)
            return json_response({"image_url": image_url})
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

    def _source_records(self) -> list[dict[str, Any]]:
        """Return the original TapTap records used for neighbor-card joins."""
        return _records(self._dataset("taptap-reference.json"), "items")

    def _community_source_records(self) -> list[dict[str, Any]]:
        """Return source entries used by chat queries and evidence retrieval."""
        return self._source_records() + _records(
            self._dataset("wiki-reference.json"), "items"
        )

    @staticmethod
    def _guide_card_path(key: str) -> Path | None:
        if not re.fullmatch(r"[a-z0-9-]{1,48}", key):
            return None
        path = PLUGIN_ROOT / "resources" / "guide-cards" / f"{key}.webp"
        return path if path.is_file() else None

    async def _get_settings(self):
        from astrbot.api.web import json_response

        return json_response(
            {
                **self._plugin_data,
                "reply_options": reply_options(),
                "ai_models": chat_models(self.context),
                "ai_provider_id": self._ai_model,
                "live_reference": self._live.status(),
            }
        )

    async def _get_live_status(self):
        from astrbot.api.web import json_response

        return json_response(self._live.status())

    async def _refresh_live_reference(self):
        from astrbot.api.web import error_response, json_response

        if self._live.closed:
            return error_response("插件正在卸载", status_code=503)
        await self._live.refresh()
        return json_response(self._live.status())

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
        mode = payload.get("reply_mode", self._reply_mode)
        if mode not in MODES:
            return error_response("不支持的回复方式", status_code=400)
        image_reference_mode = payload.get(
            "image_reference_mode", self._image_reference_mode
        )
        if image_reference_mode not in {"url", "base64"}:
            return error_response("图片引用方式只能是 URL 或 Base64", status_code=400)
        try:
            reply_groups = clean_overrides(
                payload.get("reply_group_modes", self._reply_groups),
                GROUP_IDS,
                strict=True,
            )
            reply_commands = clean_overrides(
                payload.get("reply_command_modes", self._reply_commands),
                COMMAND_IDS,
                strict=True,
            )
        except ValueError as exc:
            return error_response(str(exc), status_code=400)
        live_mode = payload.get(REFRESH_MODE_KEY, self._live.mode)
        if live_mode not in ("auto", "manual"):
            return error_response("刷新方式只能是自动或手动", status_code=400)
        minutes = refresh_minutes(payload.get(REFRESH_MINUTES_KEY, self._live.minutes))
        if minutes is None:
            return error_response(
                "刷新间隔必须是 1 至 10080 的整数分钟", status_code=400
            )
        ai_model = payload.get(MODEL_KEY, self._ai_model)
        if not isinstance(ai_model, str) or (
            ai_model != self._ai_model
            and ai_model
            and ai_model not in chat_models(self.context)
        ):
            return error_response("请选择可用的聊天模型", status_code=400)
        backgrounds = payload.get("scene_backgrounds", self._scene_backgrounds)
        if not isinstance(backgrounds, dict):
            return error_response("背景设置格式无效", status_code=400)
        clean_backgrounds = dict(DEFAULT_BACKGROUNDS)
        for scene, value in backgrounds.items():
            if scene not in DEFAULT_BACKGROUNDS or not isinstance(value, str):
                continue
            value = value.strip()
            if len(value) > MAX_BACKGROUND_URL_LENGTH:
                return error_response("背景地址过长", status_code=400)
            if value and (url := background_url(value)):
                clean_backgrounds[scene] = url
                continue
            if value.lower().startswith(("http://", "https://")):
                return error_response(
                    "背景链接需为可公开访问的 https 图片地址", status_code=400
                )
            if len(value) > 240:
                return error_response("背景路径过长", status_code=400)
            candidate = Path(value)
            if candidate.is_absolute() or ".." in candidate.parts:
                return error_response(
                    "背景只能使用插件内相对路径或 https 地址", status_code=400
                )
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
        settings = {
            "enabled_group_ids": sorted(groups),
            "reply_mode": mode,
            "image_reference_mode": image_reference_mode,
            MODEL_KEY: ai_model,
            "reply_group_modes": reply_groups,
            "reply_command_modes": reply_commands,
            "scene_backgrounds": clean_backgrounds,
            REFRESH_MODE_KEY: live_mode,
            REFRESH_MINUTES_KEY: minutes,
        }
        missing = object()
        saved_config = None
        try:
            if config is not None:
                saved_config = {key: config.get(key, missing) for key in settings}
                config.update(settings)
                save = getattr(config, "save_config", None)
                if callable(save):
                    save()
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            if config is not None and saved_config is not None:
                for key, value in saved_config.items():
                    if value is missing:
                        config.pop(key, None)
                    else:
                        config[key] = value
            logger.warning("Unable to persist Planet Assistant settings: %s", exc)
            return error_response("保存设置失败，设置未更改", status_code=500)
        self._enabled_group_ids = groups
        self._reply_mode = mode
        self._image_reference_mode = image_reference_mode
        self._qq_images.mode = image_reference_mode
        self._ai_model = ai_model
        self._reply_groups = reply_groups
        self._reply_commands = reply_commands
        self._scene_backgrounds = clean_backgrounds
        clear_background_cache()
        self._live.configure(live_mode, minutes)
        self._plugin_data = settings
        return json_response(self._plugin_data)

    def _record_icon(self, row: dict[str, Any]) -> Path | None:
        return local_icon(
            PLUGIN_ROOT / "resources",
            self._icons,
            _record_name(row),
            row.get("icon"),
            row.get("avatar"),
            row.get("image"),
        )

    def _record_images(self, row: dict[str, Any]) -> tuple[Path, ...]:
        if row.get("online") and not row.get("localIconMatch"):
            return ()
        key = row.get("card")
        card = self._guide_card_path(key) if isinstance(key, str) else None
        icon = self._record_icon(row)
        return tuple(path for path in (icon, card) if path and path.is_file())

    def _related_record_images(
        self, row: dict[str, Any], *, limit: int = MAX_REPLY_IMAGES
    ) -> tuple[tuple[str, Path], ...]:
        """Collect local icons for the displayed record and its named references."""
        found: dict[Path, str] = {}

        def add(name: str, value: dict[str, Any] | None = None) -> None:
            if not name or len(found) >= limit:
                return
            source = {"name": name, **(value or {})}
            if (path := self._record_icon(source)) and path.is_file():
                found.setdefault(path, name)

        add(_record_name(row), row)
        for field in ("ingredients", "slots", "likes", "giftLikes", "giftDislikes"):
            values = row.get(field)
            if not isinstance(values, list):
                continue
            for value in values:
                if not isinstance(value, dict):
                    continue
                names = value.get("names") or value.get("anyOf")
                if isinstance(names, list):
                    for name in names:
                        if isinstance(name, str):
                            add(name, value)
                else:
                    add(_record_name(value), value)
                examples = value.get("examples")
                if isinstance(examples, dict):
                    for example_names in examples.values():
                        if isinstance(example_names, list):
                            for name in example_names:
                                if isinstance(name, str):
                                    add(name)
                if len(found) >= limit:
                    break
            if len(found) >= limit:
                break
        return tuple((name, path) for path, name in found.items())

    async def _reply(
        self,
        event: AstrMessageEvent,
        text: str,
        action: str,
        *,
        records: Sequence[dict[str, Any]] = (),
        button: ReplyButton | tuple[ReplyButton, ...] | list[ReplyButton] | None = None,
        ai: bool = False,
    ):
        """Build one result chain; never send a second message as an image fallback."""
        if (
            (
                buttons := (
                    button
                    if isinstance(button, (tuple, list))
                    else ((button,) if button else ())
                )
            )
            and any(item.url for item in buttons)
            and event.get_platform_name() not in QQ_PLATFORMS
        ):
            text += "\n官方兑换页：" + next(item.query for item in buttons if item.url)
        lines = set(text.splitlines())
        market_items = ONLINE_ACTIONS.get(action) is query_shop
        names: list[str] = []
        pictures: dict[Path, ReplyImage] = {}
        picture_anchors: dict[Path, str] = {}
        for record in records:
            title = _record_name(record)[:80]
            listed = market_items and any(
                line.startswith((f"{title} ×", f"{title} ·")) for line in lines
            )
            if not title or not (ai or listed or title in lines):
                continue
            names.append(title)
            anchor = self._output_title(text, action, records=records, ai=ai)
            for image_title, path in self._related_record_images(record):
                if path not in pictures and len(pictures) < MAX_REPLY_IMAGES:
                    pictures[path] = ReplyImage(image_title, path)
                    picture_anchors[path] = anchor if ai or market_items else title
            for path in self._record_images(record):
                if path.parent.name == "guide-cards" and path not in pictures:
                    if len(pictures) >= MAX_REPLY_IMAGES:
                        break
                    pictures[path] = ReplyImage(title, path)
                    picture_anchors[path] = anchor if ai or market_items else title
        images = tuple(pictures.values())
        mode = resolve_mode(
            action, self._reply_mode, self._reply_groups, self._reply_commands
        )
        qq = event.get_platform_name() in QQ_PLATFORMS

        async def render_card():
            scene = SCENES.get(action, "图鉴与资料")
            background = await scene_background(
                PLUGIN_ROOT, self._scene_backgrounds, scene
            )
            title = self._output_title(text, action, records=records, ai=ai)
            card_text = _hybrid_card_text(text) if mode == "hybrid" else text
            if action in {"", "帮助", "help", "菜单"} and card_text.startswith(
                f"{title}\n"
            ):
                # The card shows the heading already; drop the repeated first line.
                card_text = card_text[len(title) + 1 :].lstrip()
            cover_is_icon = False
            card_pictures = images
            if market_items and images:
                # The first matched catalog image is the market recommendation;
                # do not replace it with the generic market background.
                cover = images[0].path
                cover_is_icon = True
                card_pictures = images[1:]
            else:
                cover = (
                    COVER_ART
                    if not images
                    and len(records) == 1
                    and records[0].get("posterSteps")
                    else None
                )
            html_document = image_document(
                title,
                card_text,
                background,
                branding=BRAND_ICON,
                cover=cover,
                cover_is_icon=cover_is_icon,
                pictures=tuple((image.title, image.path) for image in card_pictures),
            )
            return await self.html_render(
                html_document,
                {},
                options={
                    "type": "png",
                    "scale": "css",
                    "viewport_width": IMAGE_WIDTH,
                    "viewport_height": image_viewport_height(
                        card_text, len(card_pictures), cover=bool(cover)
                    ),
                    "full_page": True,
                },
            )

        # Hybrid is deliberately an image-first single message on every
        # platform. QQ Official adapters may accept Markdown, but rendering
        # the card here keeps the mode useful when Markdown is shown literally.
        if mode in {"image", "hybrid"}:
            try:
                rendered = await render_card()
                if mode == "image":
                    return event.image_result(rendered)
                result = event.make_result()
                if callable(url_image := getattr(result, "url_image", None)):
                    url_image(rendered)
                else:
                    result.file_image(rendered)
                if copy_text := _hybrid_text(text):
                    result.message(copy_text)
                if button and (row := qq_button_row(button, "")):
                    result.chain.append(row)
                if callable(disable_t2i := getattr(result, "use_t2i", None)):
                    disable_t2i(False)
                return result
            except Exception as exc:  # noqa: BLE001 - preserve the textual answer.
                logger.warning(
                    "Planet Assistant image render failed: %s", type(exc).__name__
                )
                if mode == "image":
                    return event.plain_result(text)
                # A failed hybrid render must not fall through to the QQ
                # Markdown path: some adapters display that payload literally.
                result = event.make_result()
                result.message(text)
                if button and (row := qq_button_row(button, "")):
                    result.chain.append(row)
                if callable(disable_t2i := getattr(result, "use_t2i", None)):
                    disable_t2i(False)
                return result

        # QQ Official accepts one Markdown payload with inline images and a
        # keyboard. Returning the result lets AstrBot send it exactly once.
        if mode in {"markdown", "hybrid"} and qq:
            result = event.make_result()
            link = ""
            for record in records:
                source = record.get("source")
                link = source_link(record.get("reference")) or source_link(
                    source.get("url") if isinstance(source, dict) else None
                )
                if link:
                    break
            references = self._qq_images.references(event, images)
            inline: dict[str, list[tuple[str, str, bool]]] = {}
            title_line = self._output_title(text, action, records=records, ai=ai)
            for picture in images:
                if url := references.get(picture.path):
                    anchor = picture_anchors.get(
                        picture.path,
                        title_line if ai or market_items else picture.title,
                    )
                    inline.setdefault(anchor, []).append(
                        (picture.title, url, picture.path.suffix == ".webp")
                    )
            headings = (title_line,)
            if mode == "hybrid":
                headings = tuple(dict.fromkeys((title_line, *names)))
            elif names and not (ai or market_items):
                headings = tuple(names)
            card_text = _hybrid_card_text(text) if mode == "hybrid" else text
            formatted = markdown_text(
                card_text,
                headings=headings,
                images=inline,
                include_copyable=False,
                copyable=False,
            )
            result.message(formatted).use_markdown(True)
            if callable(disable_t2i := getattr(result, "use_t2i", None)):
                disable_t2i(False)
            if row := qq_button_row(button, link):
                result.chain.append(row)
            return result

        # Markdown is a QQ-specific presentation. Other platforms keep one
        # result and use their normal text/image components.
        if mode == "markdown" and not qq:
            result = event.make_result()
            for image in images[:MAX_REPLY_IMAGES]:
                result.file_image(str(image.path))
            result.message(text)
            if button and (row := qq_button_row(button, "")):
                result.chain.append(row)
            if images and callable(disable_t2i := getattr(result, "use_t2i", None)):
                disable_t2i(False)
            return result

        plain = event.plain_result(text)
        if callable(file_image := getattr(plain, "file_image", None)):
            for image in images[:MAX_REPLY_IMAGES]:
                file_image(str(image.path))
            if images and callable(disable_t2i := getattr(plain, "use_t2i", None)):
                disable_t2i(False)
        return plain

    async def _reply_text_for_empty_mode(
        self, event: AstrMessageEvent, text: str, action: str
    ):
        """Return a single textual result for commands without a query."""
        return event.plain_result(text)

    @staticmethod
    def _output_title(
        text: str,
        action: str,
        *,
        records: Sequence[dict[str, Any]] = (),
        ai: bool = False,
    ) -> str:
        if records and action not in ONLINE_ACTIONS:
            return _record_name(records[0]) or ("AI 搜问结果" if ai else action)
        for line in text.splitlines():
            candidate = line.strip()
            if not candidate or candidate in {"任务", "材料", "注意", "每日必做"}:
                continue
            if re.match(
                r"^(?:来源|资料来源|核对日期|适用版本|原文|社区参考帖)\s*[：:]",
                candidate,
            ):
                continue
            if "：" in candidate:
                label, value = candidate.split("：", 1)
                if label in {
                    "好友投稿",
                    "本地资料",
                    "社区资料",
                    "图鉴搜索",
                    "查询结果",
                }:
                    candidate = value.strip()
            candidate = re.sub(r"^(?:[0-9]+[.、)]\s*)+", "", candidate)
            if candidate:
                return candidate[:60]
        return action or "查询结果"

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
        if not event.is_admin():
            return (
                "官方市集由管理员查询。玩家投稿可用 /Planet 格连商店 或 /Planet 菜价。"
            )
        if not self._market_enabled:
            return "官方市集未启用，可在插件设置里打开。"
        if len(query) > 40:
            return "关键词太长，试试只输入名称。"
        cookie = str(
            self.config.get("official_market_cookie", "") if self.config else ""
        )
        if not cookie.strip():
            return "市集助手暂未在插件设置中配置登录凭据。"
        if self._market_slots.locked():
            return "市集正在查询，请稍后再试。"
        try:
            async with self._market_slots:
                if action in {"菜市看板", "好星友市集", "市集"}:
                    return render_crop_board(
                        await self._market.crop_board(cookie), query
                    )
                data = await self._market.shop_home(cookie)
                return (render_shop if action == "官方商店" else render_own_prices)(
                    data, query
                )
        except MarketLoginRequired:
            return "市集登录已过期或无效，请重新登录并更新配置。"
        except MarketCookieInvalid:
            return "市集登录配置有误，请按插件说明检查。"
        except PlanetApiError:
            return "官方市集暂时查询失败。可用 /Planet 菜价 查看星光小站的玩家报价。"

    def _market_catalog_names(self) -> set[str]:
        if self._shop_names is None:
            rows = _records(self._dataset("catalog.json", full=True), "items")
            self._shop_names = {_record_name(row) for row in rows}
        return self._shop_names

    def _dataset(self, filename: str, *, full: bool = False) -> Any:
        key = (filename, full)
        if key not in self._datasets:
            self._datasets[key] = _load_json(filename, full=full)
        return self._datasets[key]

    def _help_text(self, _event: AstrMessageEvent) -> str:
        return """\
星布谷地助手 · 常用指令
直接输入斜杠指令，也可加 /Planet 前缀；前缀 / 不能省略，支持名称模糊查找。

图鉴与生活
/图鉴 树胶 · /物品 樱鳟 · /食材 番茄 · /菜谱 清炖草鱼汤
/友邻 云果 · /花卉 白冰凌花 · /杂交 奶桃冰凌花 · /生物 樱鳟
/鱼类 红钻吸鳅 · /搜索 钓鱼 · /列表 鱼类

探索与攻略
/星屿 竹叶之屿 · /星海 竹夜之屿 · /攻略 开荒

兑换码与活动
/兑换码 查看近期社区快照；服务器范围与有效期以官方兑换页为准。
/游戏资料 兑换说明 · /在线资料 沐雪季
/站点资料 稻草人 · /资料来源 社区资料索引

菜市与 AI
/作物 番茄 · /菜价 辣椒 · /排行 樱鳟 · /格连商店 电脑
/寄售 水稻 · /求购 水稻 查看星光小站玩家挂单
/pp 草鱼能替代海鱼做菜吗？
/官方菜价、/官方商店、/菜市看板 仅管理员可用，需先在设置启用。

星谷社区（只读）
/组队 · /邀请码 杏鲍菇 · /星球分享
/米游社 收碎石 · /米游社 帖子 80366148 · /米游社 街市
/帮助 或 /Planet 帮助 查看这份说明。"""

    def _cooking_data(self) -> CookingData:
        if self._cooking is None:
            catalog = _merge_records(
                _records(self._dataset("catalog.json", full=True), "items"),
                _records(self._dataset("items.json")),
            )
            self._cooking = index_recipes(
                _records(self._dataset("recipes.json", full=True)),
                catalog,
                client_recipes=_records(
                    self._dataset("client-recipes.json"), "recipes"
                ),
            )
        return self._cooking

    def _item_prices(
        self,
    ) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], str]:
        if self._prices is None:
            data = self._dataset("item-prices.json", full=True)
            scope = (
                (data.get("source") or {}).get("scope", "")
                if isinstance(data, dict)
                else ""
            )
            by_name: dict[str, dict[str, Any]] = {}
            by_id: dict[str, dict[str, Any]] = {}
            for row in _records(data, "items"):
                name = _record_name(row)
                prices = row.get("sellPrices")
                if not name or not isinstance(prices, list):
                    continue
                prices = [value for value in prices if isinstance(value, (int, float))]
                if not prices:
                    continue
                text = " / ".join(str(int(value)) for value in prices)
                if len(prices) > 1:
                    text += "（1–3 星）"
                entry = {**row, "sellPrice": text}
                if isinstance(row.get("id"), int):
                    by_id[str(row["id"])] = entry
                by_name.setdefault(name.casefold(), entry)
            self._prices = (by_id, by_name, scope)
        return self._prices

    def _add_item_prices(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        by_id, by_name, scope = self._item_prices()
        result = []
        for row in rows:
            raw_id = str(row.get("id") or row.get("source_id") or "")
            raw_id = raw_id.removeprefix("xinggu:")
            price = by_id.get(raw_id) if raw_id.isdigit() else None
            price = price or by_name.get(_record_name(row).casefold())
            if not price:
                result.append(row)
                continue
            extra: dict[str, Any] = {"sellPrice": price["sellPrice"]}
            if price.get("buyPrice"):
                extra["buyPrice"] = price["buyPrice"]
            if scope:
                extra["priceSource"] = scope
            result.append({**row, **extra})
        return result

    def _add_catalog_usage(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Attach recorded uses, eligible recipe slots, and gift links."""
        _, used_in = self._cooking_data()
        neighbors = _records(self._dataset("neighbors.json", full=True))
        liked_by: dict[str, list[str]] = {}
        for neighbor in neighbors:
            neighbor_name = _record_name(neighbor)
            for gift in _records(neighbor.get("likes")):
                gift_name = _record_name(gift)
                if gift_name and neighbor_name:
                    liked_by.setdefault(gift_name.casefold(), []).append(neighbor_name)

        enriched: list[dict[str, Any]] = []
        for row in rows:
            name = _record_name(row)
            if not name:
                enriched.append(row)
                continue
            facts = _records((row.get("details") or {}).get("facts"))
            explicit = [
                value
                for fact in facts
                if fact.get("label") == "用途" and fact.get("value")
                for value in _as_text_list(fact.get("value"))
            ]
            use_lines = list(dict.fromkeys(explicit))
            slots = used_in.get(name, {})
            named = slots.get("", [])
            if named:
                use_lines.append("可用于料理：" + _recipe_list(named))
            categories = [
                f"可作「{label}」食材：{_recipe_list([dish for dish in dishes if dish not in named])}"
                for label, dishes in slots.items()
                if label and any(dish not in named for dish in dishes)
            ]
            use_lines.extend(categories)
            recipients = list(dict.fromkeys(liked_by.get(name.casefold(), ())))
            if recipients:
                use_lines.append("友邻喜爱礼物：" + "、".join(recipients[:6]))
            tags = ingredient_tags(row)
            enriched.append(
                {
                    **row,
                    **({"foodTags": tags} if tags else {}),
                    **({"derivedUsage": use_lines} if use_lines else {}),
                }
            )
        return enriched

    def _find_dataset(self, kind: str) -> tuple[str, str, list[dict[str, Any]]] | None:
        spec = DATASET_MAP.get(kind.strip().lower())
        if not spec:
            return None
        filename, title, nested_key = spec
        if filename == "guides.json":
            rows = _merge_records(
                self._poster_records(), _records(self._dataset(filename))
            )
        elif filename == "game-reference.json":
            rows = self._poster_records()
        elif filename in {
            "community-reference.json",
            "taptap-reference.json",
            "wiki-reference.json",
        }:
            rows = (
                self._community_source_records()
                if filename == "taptap-reference.json"
                else _records(self._dataset(filename), nested_key)
            )
        else:
            data = self._dataset(filename, full=True)
            if filename == "catalog.json":
                rows = _records(data, nested_key)
                # Keep the full public catalog as the primary record, while adding
                # the small bundled dataset's aliases, usage notes and missing
                # community-only entries as non-destructive supplements.
                rows = _merge_records(rows, _records(self._dataset("items.json")))
                rows = self._add_item_prices(rows)
                rows = self._add_catalog_usage(rows)
                if kind in {"食材", "食材分类"}:
                    rows = [
                        row
                        for row in rows
                        if row.get("foodTags")
                        and not row["foodTags"][0].startswith("毒性")
                    ]
            elif filename == "crops.json":
                rows = self._add_item_prices(_crop_records(data))
            elif filename == "island-maps.json":
                rows = _island_records(data)
            elif filename == "flowers.json":
                rows = self._add_item_prices(
                    _merge_records(
                        _flower_records(data), self._live.codex_records("flowers")
                    )
                )
            elif filename == "ref_starsea.json":
                rows = _merge_records(
                    _starsea_records(data),
                    _starsea_records(self._live.codex_records("starsea")),
                )
            else:
                rows = _records(data, nested_key)
                if filename == "creatures.json":
                    rows = self._add_item_prices(rows)
                if filename == "recipes.json":
                    local_rows = _merge_records(
                        self._cooking_data()[0], _records(self._dataset(filename))
                    )
                    rows = _merge_records(
                        local_rows, self._live.codex_records("recipes")
                    )
                elif filename == "neighbors.json":
                    rows = _merge_records(rows, _records(self._dataset(filename)))
                    rows = _merge_records(rows, self._live.codex_records("neighbors"))
                    sources = {
                        row["subject"]: row
                        for row in self._source_records()
                        if row.get("subject")
                    }
                    rows = [
                        {
                            **row,
                            "reference": source["source"]["url"],
                            "card": source.get("card"),
                            "source": {
                                "site": "随包社区图鉴",
                                "scope": "送礼、能力和解锁详情未经正式版逐条核验，以游戏内为准。",
                            },
                        }
                        if (source := sources.get(_record_name(row)))
                        else row
                        for row in rows
                    ]
        if kind in {"鱼", "鱼类"}:
            rows = [row for row in rows if row.get("creatureType") in {"河鱼", "海鱼"}]
        return title, filename, rows

    @staticmethod
    def _record_name_for_code(row: dict[str, Any]) -> str:
        return str(row.get("code") or "")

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
        hits: list[list[dict[str, Any]]] = [[] for _ in range(7)]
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
            values = (
                name_values
                + [
                    _compact_search(value)
                    for field in dict.fromkeys(fields)
                    for value in _search_texts(row.get(field))
                ]
                + [
                    _compact_search(str(fact.get("value") or ""))
                    for fact in _records((row.get("details") or {}).get("facts"))
                    if fact.get("label")
                    in {"食材标签", "生物类型", "出没地", "作物类别"}
                ]
            )
            if meaning_match([compact], name_values):
                hits[2].append(row)
            elif any(compact in value for value in values) or (
                len(words) > 1
                and all(any(word in value for value in values) for word in words)
            ):
                hits[3].append(row)
            elif (rank := sound_rank(compact, name_values)) is not None:
                hits[4 + rank].append(row)
            elif meaning_match(words, values):
                hits[6].append(row)
        return [row for bucket in hits for row in bucket][:limit]

    @staticmethod
    def _parse_query(query: str) -> tuple[str, bool]:
        text = query.strip()
        match = re.match(r"^(精确|模糊)(?=$|[：:\s])", text)
        if not match:
            return text, False
        name = text[match.end() :].lstrip().removeprefix("：").removeprefix(":")
        return name.strip(), match[1] == "精确"

    def _reference_matches(self, rows, query, *, limit, exact):
        live = self._live.records()
        current = [row for row in live if row["official"] and not row["stale"]]
        official = [row for row in rows if row.get("official") is True]
        other_online = [row for row in live if not row["official"] or row["stale"]]
        other = [row for row in rows if row.get("official") is not True]
        online_fields = ("topics",)
        return (
            self._search(current, query, 3, exact=exact, search_fields=online_fields)
            + self._search(
                official, query, limit, exact=exact, search_fields=GUIDE_FIELDS
            )
            + self._search(other, query, limit, exact=exact, search_fields=GUIDE_FIELDS)
            + self._search(
                other_online, query, 2, exact=exact, search_fields=online_fields
            )
        )[:limit]

    def _online_reply(
        self, query: str, exact: bool
    ) -> tuple[str, list[dict[str, Any]]]:
        rows = self._live.records()
        if not rows:
            if self._live.refreshing:
                return (
                    "正在读取在线资料，稍后再试。也可用 /Planet 游戏资料 查询随包资料。",
                    [],
                )
            if any(source["error"] for source in self._live.status()["sources"]):
                return (
                    "在线资料刷新未成功。可在设置页查看来源状态，或用 /Planet 游戏资料 查询随包资料。",
                    [],
                )
            return (
                "暂无在线资料。可在设置页刷新，或用 /Planet 游戏资料 查询随包资料。",
                [],
            )
        if query:
            rows = self._search(
                rows, query, limit=len(rows), exact=exact, search_fields=("topics",)
            )
        else:
            rows.sort(key=lambda row: row.get("date", ""), reverse=True)
        rows.sort(key=lambda row: (not row["official"], row["stale"]))
        matches = rows[:6]
        return self._render_records(query, matches, exact=exact), matches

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
            if not row.get("name") and row.get("code"):
                row = {**row, "name": row["code"]}
            name = _record_name(row)
            title = name[:80] if name else ""
            source = row.get("source")
            if row.get("online") and isinstance(row.get("codes"), list):
                codes = row["codes"]
                checked = row.get("checkedAt", "")
                checked = checked.replace("T", " ")[:16] if checked else "时间未知"
                code_lines = []
                for code in codes[:12]:
                    code_lines.append(
                        "\n".join(
                            value
                            for value in (
                                f"兑换码：{code.get('code', '')}",
                                f"奖励：{code.get('reward', '')}"
                                if code.get("reward")
                                else "",
                                f"适用服务器：{code.get('scope', '')}"
                                if code.get("scope")
                                else "",
                                f"记录期限：{code.get('validUntil', '')}"
                                if code.get("validUntil")
                                else "",
                            )
                            if value
                        )
                    )
                if row.get("stale"):
                    code_lines.append("本次刷新失败，以上为上次成功快照。")
                blocks.append(
                    f"{title}\n社区快照 · {checked} UTC\n服务器范围和有效期以官方兑换页面为准。\n"
                    + "\n\n".join(code_lines)
                    + (f"\n原文：{source['url']}" if isinstance(source, dict) else "")
                )
                continue
            if row.get("online"):
                checked = row["checkedAt"].replace("T", " ")[:16]
                kind = "官方来源" if row["official"] else "社区来源"
                age = "上次成功，本次刷新失败" if row["stale"] else "在线抓取"
                date = f"{row['date']} · " if row.get("date") else ""
                blocks.append(
                    f"{title}\n{kind} · {date}{age}：{checked} UTC\n原文：{source['url']}"
                )
                continue
            if (
                isinstance(source, dict)
                and source.get("scope")
                and not is_official_source(row)
            ):
                scope = source.get("scope", "社区资料")
                row = {
                    **row,
                    "source": {
                        **source,
                        "scope": (
                            f"{scope} 如与官网当前信息冲突，以官网和游戏内当前版本为准。"
                        ),
                    },
                }
            lines = record_lines(row)
            if (
                row.get("entryType")
                and isinstance(source, dict)
                and (url := source.get("url"))
            ):
                lines.append(f"原文：{url}")
            elif url := row.get("reference"):
                lines.append(f"社区参考帖：{url}")
            blocks.append("\n".join(([title] if title else []) + lines))
        return join_reply([block for block in blocks if block]) or "暂无详细资料。"

    @staticmethod
    def _list_text(
        title: str, rows: list[dict[str, Any]], *, page: int = 1, category: str = ""
    ) -> str:
        names = list(dict.fromkeys(name for row in rows if (name := _record_name(row))))
        if not names:
            return f"{title}暂无条目。"
        pages = (len(names) + LIST_PAGE_SIZE - 1) // LIST_PAGE_SIZE
        if not 1 <= page <= pages:
            return f"{title}共有 {pages} 页，请输入 1–{pages} 之间的页码。"
        start = (page - 1) * LIST_PAGE_SIZE
        shown = [
            name[:31] + "…" if len(name) > 32 else name
            for name in names[start : start + LIST_PAGE_SIZE]
        ]
        lines = [title, f"第 {page} / {pages} 页 · 共 {len(names)} 项", ""]
        lines.extend("、".join(shown[i : i + 5]) for i in range(0, len(shown), 5))
        if category and pages > 1:
            links = []
            if page > 1:
                links.append(f"上一页  /Planet 列表 {category} 第{page - 1}页")
            if page < pages:
                links.append(f"下一页  /Planet 列表 {category} 第{page + 1}页")
            lines.extend(["", *links])
        return "\n".join(lines)

    @staticmethod
    def _online_evidence(row: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        source = row["source"]
        detail = row.get("summary") or "、".join(row.get("topics", ())[:5])
        status = "上次成功的快照" if row.get("stale") else "公开在线来源"
        date = row.get("date") or row.get("checkedAt", "")[:10]
        label = "官方来源" if row.get("official") else "社区来源"
        line = f"{status} · {label} {date}\n{row['name']}\n{detail[:320]}\n原文：{source['url']}"
        return line, row

    def _ai_evidence(
        self, question: str, terms: list[str]
    ) -> list[tuple[str, dict[str, Any]]]:
        # Prefer literal names from the question; model keywords may be wrong.
        keys = list(dict.fromkeys([question, *terms]))
        needle = _compact_search(question)
        candidates = []
        for kind in (
            "菜谱",
            "图鉴",
            "友邻",
            "攻略",
            "游戏资料",
            "作物",
            "生物",
            "花卉",
            "星屿",
            "星海",
        ):
            dataset = self._find_dataset(kind)
            if not dataset:
                continue
            _, _, rows = dataset
            for row in rows:
                name = _compact_search(_record_name(row))
                aliases = (
                    _compact_search(alias)
                    for alias in _as_text_list(row.get("aliases"))
                )
                exact_matches = [
                    key for key in (name, *aliases) if len(key) >= 2 and key in needle
                ]
                if exact_matches:
                    candidates.append((0, -max(map(len, exact_matches)), kind, row))
            for i, key in enumerate(keys):
                if len(_compact_search(key)) < 2:
                    continue
                matches = self._search(rows, key, limit=2, search_fields=GUIDE_FIELDS)
                for row in matches:
                    exact_name = _compact_search(key) == _compact_search(
                        _record_name(row)
                    )
                    candidates.append((1 if exact_name else 2, i, kind, row))
        if any(
            word in question
            for word in (
                "食材",
                "替代",
                "能做",
                "做菜",
                "能用",
                "能当",
                "算",
                "河鱼",
                "海鱼",
            )
        ):
            candidates.append(
                (
                    0,
                    0,
                    "食材分类",
                    {
                        "name": "料理替换规则",
                        "description": "淡水鱼（河鱼）与海鱼是不同食材；通用鱼类可用有相应食材标签的淡水鱼或海鱼。"
                        "海鱼不是海鲜栏的默认替代品。虾类、龙虾、蟹类、贝类、海胆分别匹配。"
                        "同一栏的‘或’任选一项，‘＋’需分别放入，B 不限品质，A 要紫色品质，S 要金色品质。",
                    },
                )
            )
        result = []
        seen = set()
        for _, _, kind, row in sorted(candidates, key=lambda match: match[:2]):
            name = _record_name(row)
            if not name or (kind, name) in seen:
                continue
            seen.add((kind, name))
            source = row.get("source")
            lines = record_lines(row, max_line_chars=440)
            if isinstance(source, dict) and (url := source.get("url")):
                lines.append(f"原文：{url}")
            if lines:
                result.append(
                    ((f"随包资料 · {kind} · {name}\n" + "\n".join(lines))[:780], row)
                )
            if len(result) >= MAX_EVIDENCE:
                break
        return result

    async def _dispatch(self, event: AstrMessageEvent, body: str):
        if event.get_extra(DISPATCHED_KEY, False):
            return
        event.set_extra(DISPATCHED_KEY, True)
        if not self._group_allowed(event, self._enabled_group_ids):
            yield event.plain_result("这个群尚未启用查询。")
            return
        action, _, query = body.partition(" ")
        action = action.casefold()
        if action == "兑换码":
            code_record = next(
                (row for row in self._live.records() if row.get("codes") is not None),
                None,
            )
            codes = self._live.codex_records("codes")
            online = bool(codes) or code_record is not None
            if not codes and not online:
                codes = _with_code_issuer(_records(self._dataset("codes.json")))
            if query:
                codes = self._search(
                    codes,
                    query,
                    limit=20,
                    search_fields=("reward", "scope", "note", "validUntil"),
                )
            code_error = self._live._codex_errors.get("codes")
            if not codes:
                text = (
                    "在线兑换码暂不可用，可在设置页查看刷新状态或手动重试。"
                    if code_error
                    else "在线兑换码正在刷新，请稍后再试。"
                    if self._live.refreshing
                    else "暂无兑换码资料，可在设置页手动刷新在线快照。"
                )
            elif online and code_record:
                filtered_record = {
                    **code_record,
                    "name": "星布谷地兑换码",
                    "codes": codes,
                }
                text = self._render_records("兑换码", [filtered_record])
            else:
                text = self._render_records("兑换码", codes)
            yield await self._reply(
                event,
                text,
                "兑换码",
                records=(),
                button=(
                    ReplyButton(
                        "官方兑换页",
                        "https://planet.hoyoverse.com/zh-cn/redeem",
                        url=True,
                    ),
                ),
            )
            return
        if not action or action in {"帮助", "help", "菜单"}:
            yield await self._reply(
                event,
                self._help_text(event),
                action,
                button=(
                    ReplyButton("查图鉴", "图鉴 树胶"),
                    ReplyButton("查菜谱", "菜谱 清炖草鱼汤"),
                    ReplyButton("查花卉", "花卉 白冰凌花"),
                    ReplyButton("查友邻", "友邻 云果"),
                    ReplyButton("鱼类清单", "列表 鱼类"),
                ),
            )
            return
        if action in {"列表", "清单"}:
            if not query:
                yield await self._reply_text_for_empty_mode(
                    event, "试试 /Planet 列表 菜谱 或 /Planet 列表 星屿。", action
                )
                return
            page = 1
            if match := LIST_PAGE.fullmatch(query):
                query, page = match[1], int(match[2])
            dataset = self._find_dataset(query)
            if dataset is None:
                yield await self._reply_text_for_empty_mode(
                    event, "没找到这个分类，发送 /Planet 帮助 查看指令。", action
                )
                return
            title, filename, rows = dataset
            if filename == "island-maps.json":
                rows = [row for row in rows if "islands" in row]
            elif filename == "ref_starsea.json":
                rows = [row for row in rows if "code" in row]
            if query.casefold() in {"鱼", "鱼类"}:
                rows = sorted(
                    rows,
                    key=lambda row: (
                        {"白色": 0, "紫色": 1, "金色": 2}.get(row.get("quality"), 3),
                        row.get("name", ""),
                    ),
                )
            text = self._list_text(title, rows, page=page, category=query)
            if filename in {
                "community-reference.json",
                "taptap-reference.json",
                "wiki-reference.json",
            }:
                checked = self._dataset(filename).get("checkedOn", "未记录")
                text = (
                    f"社区资料索引（核对日期：{checked}）；未逐条核对正式版，"
                    "如与官网当前信息冲突，以官网为准。\n\n" + text
                )
            yield await self._reply(event, text, action)
            return
        if action in {"ai搜", "ai问", "ai搜索", "ai问答"}:
            evidence = []

            async def retrieve(question, terms):
                async with self._ai_search_lock:
                    local = await asyncio.to_thread(self._ai_evidence, question, terms)
                    known_names = self._market_catalog_names()
                needle = _compact_search(question)
                literal_names = [
                    name
                    for _, row in local
                    if len(name := _record_name(row)) >= 2
                    and (
                        _compact_search(name) in needle
                        or any(
                            len(alias) >= 2 and _compact_search(alias) in needle
                            for alias in _as_text_list(row.get("aliases"))
                        )
                    )
                ]
                keys = list(
                    dict.fromkeys(
                        [
                            *(key for key in terms if _compact_search(key) in needle),
                            *literal_names,
                            *(key for key in terms if key in known_names),
                        ]
                    )
                )
                online = await self._online_search.search(
                    self._api, question, keys or [question], known_names
                )
                for row in online:
                    row["localIconMatch"] = row["name"] in known_names
                live = self._live.records()
                live_hits = {}
                needles = [_compact_search(key) for key in [question, *keys[:4]]]
                for row in live:
                    values = [
                        _compact_search(value)
                        for value in (row["name"], *row.get("topics", ()))
                    ]
                    if any(key and key in value for key in needles for value in values):
                        live_hits.setdefault(row["name"], row)
                online.extend(list(live_hits.values())[:2])
                remote = [self._online_evidence(row) for row in online[:5]]
                # Keep both kinds of evidence even for questions with many local hits.
                evidence.extend((local[:2] + remote + local[2:])[:MAX_EVIDENCE])
                return [line for line, _ in evidence]

            if not query or len(query) > MAX_QUESTION:
                text = "试试 /pp 草鱼能替代海鱼做菜吗？（问题不超过 240 字）"
            elif self._ai_slots.locked():
                text = "AI 正在回答其他问题，请稍后再试。"
            else:
                async with self._ai_slots:
                    text = await answer_question(
                        self.context,
                        getattr(event, "unified_msg_origin", ""),
                        self._ai_model,
                        query,
                        retrieve,
                    )
            names_in_answer = _compact_search(text.partition("\n\n")[2])
            citations = dict.fromkeys(
                int(n) for n in re.findall(r"\[([1-9][0-9]?)\]", text)
            )
            links = []
            for i in citations:
                if i <= len(evidence):
                    source = evidence[i - 1][1].get("source", {})
                    if isinstance(source, dict) and (
                        url := source_link(source.get("url"))
                    ):
                        links.append(f"[{i}] {url}")
            if links:
                text += "\n\n来源\n" + "\n".join(links[:4])
            related = [
                row
                for i, (_, row) in enumerate(evidence, 1)
                if i in citations
                or (
                    (name := _compact_search(_record_name(row)))
                    and name in names_in_answer
                )
            ]
            yield await self._reply(event, text, "ai搜", records=related[:5], ai=True)
            return
        if action in OFFICIAL_MARKET_ACTIONS:
            yield await self._reply(
                event,
                await self._query_market(event, action, query),
                "菜市看板" if action in {"好星友市集", "市集"} else action,
            )
            return
        if action == "米游社":
            if query.startswith(("发布", "发帖", "回复", "提交")):
                yield await self._reply_text_for_empty_mode(
                    event, "这里可以查询，不能发布或回复。", action
                )
                return
            if len(query) > 120:
                yield await self._reply_text_for_empty_mode(
                    event, "关键词太长，试试只输入名称或帖子编号。", action
                )
                return
            try:
                text = await query_miyoushe(self._miyoushe, query)
            except PlanetApiError as exc:
                logger.warning("Planet Assistant Miyoushe query failed: %s", exc)
                text = "米游社暂时无法访问，稍后再试。"
            yield await self._reply(event, text, action)
            return
        if action in ONLINE_ACTIONS:
            if query.startswith(("发布", "提交")):
                yield await self._reply_text_for_empty_mode(
                    event, "这里可以查询，不能发布。", action
                )
                return
            if action in {"菜价", "今日菜价"} and query.startswith("图片"):
                yield await self._reply_text_for_empty_mode(
                    event, "暂不支持图片，试试 /Planet 菜价。", action
                )
                return
            if len(query) > 40:
                yield await self._reply_text_for_empty_mode(
                    event, "关键词太长，试试只输入名称。", action
                )
                return
            item_names = []
            try:
                handler = ONLINE_ACTIONS[action]
                if handler is query_shop:
                    text = await query_shop(
                        self._api,
                        query,
                        known_names=self._market_catalog_names(),
                        matched_names=item_names,
                    )
                else:
                    text = await handler(self._api, query)
            except PlanetApiError as exc:
                logger.warning("Planet Assistant community query failed: %s", exc)
                text = "星光小站暂时无法访问，稍后再试。"
            yield await self._reply(
                event,
                text,
                "菜价" if action == "今日菜价" else action,
                records=[
                    {"name": name}
                    for name in dict.fromkeys(item_names)
                    if name in self._market_catalog_names() or name in self._icons
                ],
            )
            return
        if action in {"在线资料", "实时资料"}:
            query, exact_mode = self._parse_query(query)
            text, matches = self._online_reply(query, exact_mode)
            yield await self._reply(event, text, "在线资料", records=matches)
            return
        query, exact_mode = self._parse_query(query)
        if action == "资料来源" and not query:
            rows = self._community_source_records()
            names = list(dict.fromkeys(row["name"] for row in rows if row.get("name")))
            text = (
                "社区来源 · 资料索引 · 页面核对日期 2026-12-07\n"
                + "\n".join(
                    "、".join(names[i : i + 3]) for i in range(0, len(names), 3)
                )
                + "\n\n详情请看手帐或打开来源页。"
            )
            yield await self._reply(event, text, action)
            return
        if action == "指南":
            action = "攻略"
        if action in {"图鉴搜索", "搜索"}:
            action = "图鉴搜索"
        if action in {"杂交", "花卉杂交"}:
            if not query:
                yield await self._reply_text_for_empty_mode(
                    event, "试试 /Planet 杂交 奶桃冰凌花。", action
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
                event,
                self._render_records(query, matches, exact=exact_mode),
                action,
                records=matches,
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
                "游戏资料",
            ):
                dataset = self._find_dataset(kind)
                if dataset:
                    rows.extend(dataset[2])
            limit = 8
            if not query:
                yield await self._reply_text_for_empty_mode(
                    event, "试试 /Planet 搜索 竹笋、鹤玉或钓鱼。", action
                )
                return
            matches = self._reference_matches(
                rows, query, limit=limit, exact=exact_mode
            )
            text = self._render_records(query, matches, exact=exact_mode)
            if any(row.get("online") and row.get("official") for row in matches):
                text = "如与离线或社区资料冲突，以官网当前信息为准。\n\n" + text
            elif any(row.get("official") for row in matches):
                checked = self._dataset("game-reference.json").get("checkedOn", "")
                text = (
                    f"含官网核对资料（离线快照：{checked}）；如有冲突，以官网当前信息为准。\n\n"
                    + text
                )
            yield await self._reply(event, text, action, records=matches)
            return
        dataset = self._find_dataset(action)
        if dataset:
            title, filename, rows = dataset
            live_key = {
                "recipes.json": "recipes",
                "neighbors.json": "neighbors",
                "flowers.json": "flowers",
                "island-maps.json": "starsea",
            }.get(filename)
            if live_key:
                live = self._live.codex_records(live_key)
                if live_key == "starsea":
                    live = _starsea_records(live)
                rows = _merge_records(live, rows)
                if filename == "recipes.json":
                    remote_by_id = {
                        row.get("id"): row for row in live if row.get("id") is not None
                    }
                    rows = [
                        {
                            **row,
                            **{
                                key: value
                                for key, value in remote_by_id.get(
                                    row.get("id"), {}
                                ).items()
                                if key not in {"name", "ingredients", "source"}
                                and (key not in row or row[key] in (None, "", [], {}))
                            },
                        }
                        for row in rows
                    ]
            if filename == "redeem-codes.json":
                live = self._live.codex_records("codes")
                rows = _with_code_issuer(live or _records(self._dataset("codes.json")))
                if not rows:
                    yield await self._reply(
                        event,
                        "在线兑换码还没有可用快照，可在设置页刷新后再试。",
                        action,
                    )
                    return
                matches = (
                    self._search(
                        rows,
                        query,
                        limit=12,
                        exact=exact_mode,
                        search_fields=("reward", "scope", "note", "validUntil"),
                    )
                    if query
                    else rows[:12]
                )
                text = self._render_records(
                    query or "兑换码", matches, exact=exact_mode
                )
                text = (
                    "社区在线兑换码快照；服务器与有效期请以官方兑换页面为准。\n\n"
                    + text
                )
                yield await self._reply(
                    event,
                    text,
                    action,
                    records=tuple(matches[:5]),
                    button=(
                        ReplyButton(
                            "官方兑换页",
                            "https://planet.hoyoverse.com/zh-cn/redeem",
                            url=True,
                        ),
                    ),
                )
                return
            if filename == "recipes.json" and query.strip().casefold() in {
                "随机",
                "random",
                "来一道",
            }:
                # Miracle Feast entries describe generated outcomes rather than
                # recipes the player can choose and cook directly.
                eligible = [
                    row
                    for row in rows
                    if _record_name(row)
                    and isinstance(row.get("ingredients"), list)
                    and row.get("ingredients")
                    and row.get("cooker")
                ]
                if not eligible:
                    yield await self._reply_text_for_empty_mode(
                        event, "当前没有可抽取的菜谱资料。", action
                    )
                    return
                matches = [random.choice(eligible)]
                text = "随机推荐 · 以游戏内当前资料为准。\n\n" + self._render_records(
                    "", matches
                )
                yield await self._reply(event, text, action, records=matches)
                return
            if not query:
                if action in {"鱼", "鱼类"}:
                    yield await self._reply(
                        event,
                        "本地鱼类图鉴：139 种（河鱼 72、海鱼 67）。\n"
                        "看清单：/Planet 列表 鱼类\n"
                        "查鱼名或条件：/Planet 鱼类 红钻吸鳅、/Planet 鱼类 高地 湖泊 雨天",
                        action,
                        button=ReplyButton("鱼类清单", "列表 鱼类"),
                    )
                    return
                if filename == "game-reference.json":
                    prompt = "可查询 /Planet 游戏资料 平台下载、兑换说明、PTPL1204 或 沐雪季。若与社区资料冲突，请以官网当前公告为准。"
                else:
                    prompt = (
                        f"试试 /Planet {action} 名称或关键词，或用 /Planet {action} 精确 完整名称或别名。"
                        f"\n看清单用 /Planet 列表 {action}。"
                    )
                yield await self._reply_text_for_empty_mode(event, prompt, action)
                return
            search_fields = (
                GUIDE_FIELDS
                if filename
                in {
                    "guides.json",
                    "community-reference.json",
                    "game-reference.json",
                    "taptap-reference.json",
                    "wiki-reference.json",
                }
                else ()
            )
            if filename == "game-reference.json":
                matches = self._reference_matches(
                    rows, query, limit=limit, exact=exact_mode
                )
            else:
                matches = self._search(
                    rows,
                    query,
                    limit=limit,
                    exact=exact_mode,
                    search_fields=search_fields,
                )
            if not matches and filename == "recipes.json" and not exact_mode:
                ingredient_rows = _full_data_rows("neighbors.json") + _full_data_rows(
                    "catalog.json"
                )
                matches = self._search(ingredient_rows, query, limit=5)
            text = self._render_records(query, matches, exact=exact_mode)
            if filename == "game-reference.json" and matches:
                checked = self._dataset(filename).get("checkedOn", "")
                note = "如与离线或社区资料冲突，以官网当前信息为准。"
                if any(not row.get("online") for row in matches):
                    note = f"含随包资料（核对日期：{checked}）。{note}"
                text = note + "\n\n" + text
            elif filename == "community-reference.json" and matches:
                checked = self._dataset(filename).get("checkedOn", "未记录")
                text = (
                    f"社区/测试期资料快照（{checked}）；未逐条核对正式版。"
                    "如与官网当前信息冲突，以官网为准。\n\n" + text
                )
            button = None
            if len(matches) > 1 and not exact_mode:
                name = _record_name(matches[0])
                if 0 < len(name) <= 80 and any(row is matches[0] for row in rows):
                    button = ReplyButton("精确查首条", f"{action} 精确 {name}")
            yield await self._reply(event, text, action, records=matches, button=button)
            return
        yield event.plain_result("没找到这条指令，发送 /Planet 帮助 看看。")

    @filter.custom_filter(_PlanetCommandFilter)
    async def on_planet_command(self, event: AstrMessageEvent):
        """星布谷地助手：用 /Planet 帮助查看指令。"""
        body = _command_body(event)
        if body is not None:
            async for result in self._dispatch(event, body):
                if result is not None:
                    yield result

    # Older AstrBot versions do not export the callback decorator.
    if callable(getattr(filter, "button_action", None)):

        @filter.button_action(QUERY_BUTTON_ID)
        @filter.button_action("planet_assistant.help")
        async def on_query_button(self, event: AstrMessageEvent):
            interaction = event.get_button_interaction()
            if not interaction or not getattr(interaction, "callback_data", None):
                return
            body = interaction.data
            if not isinstance(body, str) or len(body) > 120 or body != _normalize(body):
                return
            action, _, _ = body.partition(" ")
            if action not in DIRECT_ACTIONS.values() and action not in DATASET_MAP:
                return
            async for result in self._dispatch(event, body):
                if result is not None:
                    yield result

    async def initialize(self):
        self._live.start()

    async def terminate(self):
        await self._live.close()
        await self._market.close()
        await self._online_search.close()
        await self._miyoushe.close()
        await self._api.close()
        self._datasets.clear()
        self._cooking = None
        self._prices = None


def _recipe_list(names: list[str]) -> str:
    suffix = f"等{len(names)}道" if len(names) > 3 else ""
    return "、".join(names[:3]) + suffix


def _as_text_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if item is not None]
    if isinstance(value, str):
        return [value]
    return []


def _search_key(text: str) -> str:
    return _normalize(unicodedata.normalize("NFKC", text)).casefold()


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
            "note",
            "desc",
        ):
            yield from _search_texts(value.get(key))
