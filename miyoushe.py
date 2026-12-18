"""Read-only queries for public Miyoushe (米游社) posts about 星布谷地."""

from __future__ import annotations

import hashlib
import json
import random
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

from .api_client import JsonHttpClient, PlanetApiError
from .presentation import join_reply

GAME_TIMEZONE = timezone(timedelta(hours=8))
API_ROOT = "https://bbs-api.miyoushe.com"
APP_VERSION = "2.99.0"
CLIENT_TYPE = "5"
DS_SALT = "xV8v4Qu54lUKrEYFZkJhB8cuOh9Asafs"
POST_PAGE = "https://www.miyoushe.com/planet/article/"
MAX_ITEMS = 8

BOARDS = {
    "官方": 949,
    "官方区": 949,
    "星空街市": 950,
    "街市": 950,
    "交友区": 951,
    "交友": 951,
    "攻略": 954,
    "攻略区": 954,
}
BOARD_NAMES = {949: "官方", 950: "街市", 951: "交友区", 954: "攻略"}
USAGE = (
    "米游社 · 只读查询\n"
    "搜帖子：/米游社 收碎石 或 /米游社 搜索 格连商店\n"
    "看详情：/米游社 帖子 80366148，也可直接粘贴米游社帖子链接\n"
    "看板块：/米游社 街市 · /米游社 官方 · /米游社 交友区 · /米游社 攻略\n"
    "只读取公开帖子，不会发帖或回复。"
)
SOURCE_LINE = "来源：社区来源 · 米游社玩家帖子，内容以原帖为准。"

_EMOJI = re.compile(r"_\([^)]{1,24}\)")
_STAR_CODE = re.compile(r"(?<![0-9A-Za-z])[0-9A-Z]{8}(?![0-9A-Za-z])")
_UID = re.compile(r"(?<![0-9A-Za-z])([0-9]{9})(?![0-9A-Za-z])")
_POST_LINK = re.compile(
    r"miyoushe\.com/[a-z0-9]+/(?:article|detail)/(\d{1,16})", re.IGNORECASE
)


def _sign(query: str) -> str:
    stamp = int(time.time())
    nonce = random.randint(100001, 200000)
    raw = f"salt={DS_SALT}&t={stamp}&r={nonce}&{query}"
    digest = hashlib.md5(raw.encode(), usedforsecurity=False).hexdigest()
    return f"{stamp},{nonce},{digest}"


class MiyousheClient(JsonHttpClient):
    """Signed read-only requests to the public Miyoushe post API."""

    def __init__(self, timeout: float = 8.0):
        super().__init__(timeout)
        self._device_id = uuid.uuid4().hex.upper()

    async def _api(self, path: str, params: dict[str, str]) -> dict[str, Any]:
        query = urlencode(params)
        headers = {
            "User-Agent": f"miHoYoBBS/{APP_VERSION}",
            "x-rpc-app_version": APP_VERSION,
            "x-rpc-client_type": CLIENT_TYPE,
            "x-rpc-device_id": self._device_id,
            "DS": _sign(query),
            "Referer": "https://www.miyoushe.com/planet/",
        }
        payload = await self._get_json(f"{API_ROOT}/{path}?{query}", headers=headers)
        if not isinstance(payload, dict) or payload.get("retcode") != 0:
            raise PlanetApiError("Miyoushe API returned an error")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise PlanetApiError("Miyoushe API returned no data")
        return data

    async def search(self, keyword: str, *, cursor: str = "") -> list[dict[str, Any]]:
        params = {"keyword": keyword, "page_num": "1", "page_size": "20"}
        if cursor:
            params["last_id"] = cursor
        data = await self._api("post/wapi/searchPosts", params)
        rows = data.get("posts")
        if not isinstance(rows, list):
            raise PlanetApiError("Miyoushe search result is invalid")
        return [row for row in rows if isinstance(row, dict)]

    async def board(self, forum_id: int, *, cursor: str = "") -> list[dict[str, Any]]:
        params = {
            "forum_id": str(forum_id),
            "page_size": "20",
            "is_good": "false",
            "is_hot": "false",
        }
        if cursor:
            params["last_id"] = cursor
        data = await self._api("post/wapi/getForumPostList", params)
        rows = data.get("list")
        if not isinstance(rows, list):
            raise PlanetApiError("Miyoushe board result is invalid")
        return [row for row in rows if isinstance(row, dict)]

    async def post(self, post_id: str) -> dict[str, Any]:
        data = await self._api(
            "post/wapi/getPostFull", {"post_id": post_id, "read": "1"}
        )
        block = data.get("post")
        if not isinstance(block, dict) or not isinstance(block.get("post"), dict):
            raise PlanetApiError("Miyoushe post is unavailable")
        return block

    async def replies(self, post_id: str) -> list[dict[str, Any]]:
        data = await self._api(
            "post/wapi/getPostReplies",
            {"post_id": post_id, "size": "10", "is_hot": "true", "last_id": ""},
        )
        rows = data.get("list")
        if not isinstance(rows, list):
            return []
        return [row for row in rows if isinstance(row, dict)]


def _clean(text: str, limit: int = 120) -> str:
    cleaned = " ".join(_EMOJI.sub("", text).split())
    if len(cleaned) > limit:
        cleaned = cleaned[: limit - 1].rstrip() + "…"
    return cleaned


def _post_text(post: dict[str, Any]) -> str:
    raw = post.get("content")
    if not isinstance(raw, str):
        return ""
    text = raw
    stripped = raw.strip()
    if stripped.startswith("{"):
        try:
            parsed = json.loads(stripped)
        except (ValueError, RecursionError):
            parsed = None
        if isinstance(parsed, dict) and isinstance(parsed.get("describe"), str):
            text = parsed["describe"]
    return _clean(text, 1000)


def _code_line(text: str) -> str:
    codes = []
    for code in _STAR_CODE.findall(text.upper()):
        if (
            code not in codes
            and any(ch.isdigit() for ch in code)
            and any(ch.isalpha() for ch in code)
        ):
            codes.append(code)
    parts = []
    if uids := list(dict.fromkeys(_UID.findall(text))):
        parts.append(f"UID {uids[0]}")
    if codes:
        parts.append("星空码 " + " / ".join(codes[:3]))
    return " · ".join(parts)


def _when(value: Any) -> str:
    try:
        stamp = int(value)
    except (TypeError, ValueError):
        return ""
    if stamp <= 0:
        return ""
    return datetime.fromtimestamp(stamp, GAME_TIMEZONE).strftime("%m/%d %H:%M")


def _count(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _block(item: dict[str, Any]) -> dict[str, Any]:
    post = item.get("post") if isinstance(item.get("post"), dict) else {}
    forum = item.get("forum") if isinstance(item.get("forum"), dict) else {}
    user = item.get("user") if isinstance(item.get("user"), dict) else {}
    stat = item.get("stat") if isinstance(item.get("stat"), dict) else {}
    post_id = str(post.get("post_id") or "").strip()
    content = _post_text(post)
    return {
        "id": post_id if post_id.isdigit() and len(post_id) <= 16 else "",
        "title": _clean(str(post.get("subject") or ""), 40)
        or _clean(content, 20)
        or "无标题",
        "content": content,
        "forum": _clean(str(forum.get("name") or ""), 12),
        "author": _clean(str(user.get("nickname") or ""), 16),
        "when": _when(post.get("created_at")),
        "replies": _count(stat.get("reply_num")),
        "views": _count(stat.get("view_num")),
        "likes": _count(stat.get("like_num")),
    }


def _brief(item: dict[str, Any], index: int) -> str:
    title = f"{index}. {item['title']}"
    if item["forum"]:
        title += f"（{item['forum']}）"
    meta = [
        part
        for part in (
            item["author"],
            item["when"],
            f"回复 {item['replies']}" if item["replies"] is not None else "",
        )
        if part
    ]
    lines = [title]
    if meta:
        lines.append(" · ".join(meta))
    if item["content"]:
        lines.append(_clean(item["content"], 70))
    if tags := _code_line(item["content"]):
        lines.append(tags)
    lines.append(f"详情：/米游社 帖子 {item['id']}")
    return "\n".join(lines)


def _post_id(value: str) -> str:
    text = value.strip()
    if match := _POST_LINK.search(text):
        return match.group(1)
    if text.isdigit() and 1 <= len(text) <= 16:
        return text
    return ""


async def _search(client: MiyousheClient, keyword: str) -> str:
    rows = await client.search(keyword)
    items = [item for row in rows for item in (_block(row),) if item["id"]]
    blocks = [f"米游社搜索 · {keyword}"]
    picked = items[:MAX_ITEMS]
    blocks.extend(_brief(item, index) for index, item in enumerate(picked, 1))
    if not picked:
        blocks.append("没有找到相关帖子，换个关键词试试。")
    blocks.append(SOURCE_LINE)
    return join_reply(blocks)


async def _board(client: MiyousheClient, name: str, cursor: str = "") -> str:
    forum_id = BOARDS[name]
    rows = await client.board(forum_id, cursor=cursor)
    blocks = [f"米游社 · {BOARD_NAMES.get(forum_id, name)}板块"]
    items = []
    for row in rows:
        item = _block(row)
        if item["id"]:
            items.append(item)
            if len(items) > MAX_ITEMS:
                break
    picked = items[:MAX_ITEMS]
    blocks.extend(_brief(item, index) for index, item in enumerate(picked, 1))
    if not picked:
        blocks.append("这页没有帖子。")
    elif picked[-1]["id"] != cursor:
        more = f"/米游社 {BOARD_NAMES.get(forum_id, name)} {picked[-1]['id']}"
        blocks.append(f"更早的帖子：{more}")
    blocks.append(SOURCE_LINE)
    return join_reply(blocks)


async def _detail(client: MiyousheClient, post_id: str) -> str:
    item = _block(await client.post(post_id))
    if not item["id"]:
        item["id"] = post_id
    header = [f"米游社帖子 · {item['title']}"]
    meta = [part for part in (item["forum"], item["author"], item["when"]) if part]
    if meta:
        header.append(" · ".join(meta))
    stats = []
    for label, key in (("浏览", "views"), ("回复", "replies"), ("赞", "likes")):
        if item[key] is not None:
            stats.append(f"{label} {item[key]}")
    if stats:
        header.append(" · ".join(stats))
    blocks = ["\n".join(header)]
    if item["content"]:
        blocks.append(_clean(item["content"], 300))
    if tags := _code_line(item["content"]):
        blocks.append(tags)
    try:
        replies = await client.replies(post_id)
    except PlanetApiError:
        replies = []
    reply_lines = []
    for index, row in enumerate(replies[:5], 1):
        reply = row.get("reply") if isinstance(row.get("reply"), dict) else {}
        user = row.get("user") if isinstance(row.get("user"), dict) else {}
        text = _clean(str(reply.get("content") or ""), 80)
        author = _clean(str(user.get("nickname") or ""), 16)
        if text:
            reply_lines.append(f"{index}. {author or '玩家'}：{text}")
    if reply_lines:
        blocks.append("热门回复\n" + "\n".join(reply_lines))
    blocks.append(f"{SOURCE_LINE}\n原文：{POST_PAGE}{item['id']}")
    return join_reply(blocks)


async def query_miyoushe(client: MiyousheClient, query: str = "") -> str:
    """Search, browse boards, or read a public post; never posts or replies."""
    text = query.strip()
    if not text or text.casefold() in {"帮助", "help", "用法"}:
        return USAGE
    if post_id := _post_id(text):
        return await _detail(client, post_id)
    parts = text.split()
    head = parts[0]
    if head in {"板块", "分区"}:
        return USAGE
    if head in {"帖子", "详情", "贴子"}:
        if len(parts) < 2 or not (post_id := _post_id(parts[1])):
            return "请提供帖子编号或链接，例如 /米游社 帖子 80366148。"
        return await _detail(client, post_id)
    if head in BOARDS:
        cursor = ""
        if len(parts) > 1:
            if parts[1].isdigit() and len(parts[1]) <= 16:
                cursor = parts[1]
            else:
                return "翻页格式：/米游社 街市 <上一页最后一条编号>。"
        return await _board(client, head, cursor)
    if head in {"搜索", "搜", "搜帖"}:
        keyword = " ".join(parts[1:]).strip()
        if not keyword:
            return "请填写搜索关键词，例如 /米游社 搜索 格连商店。"
        return await _search(client, keyword)
    return await _search(client, text)
