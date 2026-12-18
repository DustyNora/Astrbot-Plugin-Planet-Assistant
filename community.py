"""Read-only queries for the public XBGD (星光小站) endpoints."""

from __future__ import annotations

import asyncio
import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from math import isfinite
from typing import Any

from .api_client import PlanetApiClient, PlanetApiError
from .presentation import join_reply
from .search_terms import canonical, compact

GAME_TIMEZONE = timezone(timedelta(hours=8))
MAX_PRICE_PAGES = 30
MAX_PRICE_CROPS = 10


def _object_data(payload: Any) -> dict:
    if not isinstance(payload, dict) or payload.get("success") is False:
        raise PlanetApiError("Unexpected community API result")
    data = payload.get("data", payload)
    if not isinstance(data, dict):
        raise PlanetApiError("Expected an object in community API result")
    return data


def _rows(data: dict, *keys: str) -> list[dict]:
    for key in keys:
        if key in data:
            value = data[key]
            if isinstance(value, list) and all(isinstance(row, dict) for row in value):
                return value
            break
    raise PlanetApiError(f"Expected a list of records: {keys[0]}")


def _text(value: Any, limit: int = 64) -> str:
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def _number(value: Any) -> float | None:
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if isfinite(number) and number >= 0 else None


def veg_round_line(now: datetime | None = None) -> str:
    """Describe the current 菜价 round and when it refreshes (UTC+8, 08:00/20:00)."""
    current = (now or datetime.now(GAME_TIMEZONE)).astimezone(GAME_TIMEZONE)
    hour = current.hour
    if 8 <= hour < 20:
        label = "日间轮次 08:00-20:00"
        next_refresh = current.replace(hour=20, minute=0, second=0, microsecond=0)
    elif hour < 8:
        label = "夜间轮次 20:00-08:00"
        next_refresh = current.replace(hour=8, minute=0, second=0, microsecond=0)
    else:
        label = "夜间轮次 20:00-08:00"
        next_refresh = (current + timedelta(days=1)).replace(
            hour=8, minute=0, second=0, microsecond=0
        )
    minutes = max(0, int((next_refresh - current).total_seconds() // 60))
    hours, mins = divmod(minutes, 60)
    countdown = f"{hours} 小时 {mins} 分钟" if hours else f"{mins} 分钟"
    return f"{label} · 距下一轮还有 {countdown}"


def _crop_prices(ticket: dict):
    yield ticket.get("related_name"), ticket.get("related_value")
    extra = ticket.get("crops_data")
    if isinstance(extra, str):
        try:
            extra = json.loads(extra)
        except (ValueError, RecursionError):
            # Older tickets store entries as plain text, e.g. "水稻:18；小麦:11".
            for part in extra.translate(
                str.maketrans("|,;，；", "\n" * 5)
            ).splitlines():
                crop, sep, price = part.replace("：", ":").partition(":")
                if sep:
                    yield crop, price
            return
    if isinstance(extra, dict):
        crops, prices = extra.get("crops"), extra.get("prices")
        if isinstance(crops, list) and isinstance(prices, list):
            yield from zip(crops, prices)


async def query_prices(
    api: PlanetApiClient, query: str = "", *, now: datetime | None = None
) -> str:
    """List the highest public prices for each crop posted on the current UTC+8 date."""
    current = now or datetime.now(GAME_TIMEZONE)
    today = current.astimezone(GAME_TIMEZONE).date()
    crop_prices: dict[str, set[tuple[float, str]]] = {}
    params: dict[str, str | int] = {"type": "vegetable_price", "limit": 100}
    seen: set[str] = set()
    limited = False
    try:
        async with asyncio.timeout(25):
            for _ in range(MAX_PRICE_PAGES):
                page = _object_data(await api.get_json("tickets", params=params))
                fresh = stale = 0
                for ticket in _rows(page, "tickets", "items"):
                    if ticket.get("status") != "approved":
                        continue
                    timestamp = ticket.get("created_at") or ticket.get("published_at")
                    if not isinstance(timestamp, str):
                        continue
                    try:
                        posted = datetime.fromisoformat(timestamp)
                    except ValueError:
                        continue
                    if (
                        posted.tzinfo is None
                        or posted.astimezone(GAME_TIMEZONE).date() != today
                    ):
                        stale += 1
                        continue
                    fresh += 1
                    star_code = _text(ticket.get("star_code"), 24)
                    for raw_crop, raw_price in _crop_prices(ticket):
                        crop, price = _text(raw_crop), _number(raw_price)
                        if (
                            crop
                            and price is not None
                            and query.casefold() in crop.casefold()
                        ):
                            crop_prices.setdefault(crop, set()).add((price, star_code))
                # Tickets are newest first; once a page is entirely older than
                # today, later pages cannot add any of today's reports.
                if stale and not fresh:
                    break
                if not page.get("hasMore"):
                    break
                cursor = page.get("nextCursor")
                if (
                    not isinstance(cursor, str)
                    or not cursor
                    or len(cursor) > 1024
                    or cursor in seen
                ):
                    limited = True
                    break
                seen.add(cursor)
                params = {**params, "cursor": cursor}
            else:
                limited = True
    except TimeoutError as exc:
        raise PlanetApiError("Community price query timed out") from exc

    title = "今日菜价 · 星光小站"
    crops = sorted(crop_prices, key=lambda crop: (-max(crop_prices[crop])[0], crop))
    blocks = [title, veg_round_line(current)]
    for crop in crops[:MAX_PRICE_CROPS]:
        top = sorted(crop_prices[crop], key=lambda row: (-row[0], row[1]))[:5]
        entries = [
            f"{price:g} 碎钱 · 星空码 {code}" if code else f"{price:g} 碎钱"
            for price, code in top
        ]
        blocks.append("\n".join([crop, *entries]))
    if not crops:
        blocks.append("今天没找到相关菜价。" if not limited else "暂未找到相关菜价。")
    if limited:
        blocks.append("部分报价未能读取。")
    if len(crops) > MAX_PRICE_CROPS:
        blocks.append("想看某种作物？试试 /Planet 菜价 辣椒。")
    return join_reply(blocks)


async def query_rankings(api: PlanetApiClient, species: str = "") -> str:
    data = _object_data(await api.get_json("rankings/top"))
    entries: list[tuple[float, str, str, str, int | None, str]] = []
    for group in _rows(data, "groups"):
        size = group.get("size")
        section = size if isinstance(size, dict) else group
        category = _text(group.get("category")) or "其他"
        for row in _rows(section, "items"):
            name = _text(
                row.get("creature_name")
                or row.get("item_name")
                or row.get("species")
                or row.get("related_name")
            )
            dimension = _number(
                row.get("size") or row.get("size_cm") or row.get("related_value")
            )
            if not name or not dimension or species.casefold() not in name.casefold():
                continue
            author = (
                _text(row.get("player_name") or row.get("author_name")) or "匿名玩家"
            )
            captures = _number(row.get("capture_count") or row.get("catchCount"))
            unit = _text(row.get("unit"), 8)
            count = int(captures) if captures and captures.is_integer() else None
            entries.append((dimension, name, category, author, count, unit))
    entries.sort(key=lambda entry: entry[0], reverse=True)
    title = f"巨物榜{f' · {species}' if species else ''} · 星光小站"
    lines = [title]
    for rank, (size, name, category, author, captures, unit) in enumerate(
        entries[:12], 1
    ):
        count = f" · 捕获 {captures} 次" if captures else ""
        dimension = f"{size:g} {unit}".rstrip()
        lines.append(f"{rank}. {name}（{category}）— {dimension} · {author}{count}")
    if not entries:
        lines.append("榜上还没有相关记录。")
    return join_reply(["\n\n".join((lines[0], "\n".join(lines[1:])))])


_QUOTE_SUFFIX = re.compile(
    r"(?P<name>.+?)(?:\s+|[:：]|(?=\d{1,9}\s*(?:碎钱|[×xX*+＋])))"
    r"(?P<price>[0-9]{1,9})(?:\s*碎钱)?"
    r"(?:\s*(?:[×xX*+＋]\s*|\s+)(?P<count>[1-9][0-9]{0,4})(?:\s*件)?)?"
)


def shop_quote(
    row: dict, known_names: set[str] | None = None
) -> tuple[str, float | None, float | None, bool]:
    name = _text(row.get("item_name"), 100)
    price = _number(row.get("price"))
    count = _number(row.get("item_count"))
    inferred = False
    # Matched catalog names can themselves end in digits. Keep those intact.
    known_names = known_names or set()
    if (
        row.get("catalog_price") is None
        and name not in known_names
        and (match := _QUOTE_SUFFIX.fullmatch(unicodedata.normalize("NFKC", name)))
    ):
        base = match["name"].rstrip()
        if base and (not base[-1].isdigit() or base in known_names):
            name = base
            if price is None:
                price = int(match["price"])
                inferred = True
            if match["count"] is not None and count in (None, 1):
                count = int(match["count"])
    return name[:48], price, count, inferred


async def query_shop(
    api: PlanetApiClient,
    query: str = "",
    *,
    known_names: set[str] | None = None,
    matched_names: list[str] | None = None,
) -> str:
    """Search public active postings, never the official account shop."""
    page = 1
    if match := re.match(r"^第([0-9]{1,3})页(?:\s+|$)", query):
        page, query = int(match[1]), query[match.end() :]
        if page < 1:
            return "页码从 1 开始，例如 /Planet 格连商店 第2页 电脑。"
    limit = 8
    variants = [query]
    if query and (rewritten := canonical(compact(query))) != compact(query):
        variants.append(rewritten)
    postings = []
    for term in variants:
        params = {"limit": limit, "page": page}
        if term:
            params["search"] = term
        data = _object_data(await api.get_json("shop/shop/items", params=params))
        postings = [
            row
            for row in _rows(data, "items")
            if row.get("status") == "active" and _text(row.get("item_name"))
        ][:limit]
        if postings or page > 1:
            break
    postings.sort(
        key=lambda row: compact(shop_quote(row, known_names)[0]) != compact(term)
    )
    title = f"格连商店 · 星光小站{f' · {query}' if query else ''}"
    info = data.get("pagination")
    pages = _number(info.get("totalPages")) if isinstance(info, dict) else None
    page_info = f"第 {page} 页" + (f" / 共 {pages:g} 页" if pages else "")
    footer = "玩家投稿，库存和价格以到店为准。"
    if (pages and page < pages or data.get("hasMore") is True) and page < 999:
        footer += f"\n下一页：/Planet 格连商店 第{page + 1}页" + (
            f" {term}" if term else ""
        )
    blocks = [title, page_info]
    for row in postings:
        name, price, count, inferred = shop_quote(row, known_names)
        if matched_names is not None:
            matched_names.append(name)
        code = _text(row.get("star_code"), 24)
        reference = _number(row.get("catalog_price"))
        line = f"{name} ×{count:g}" if count is not None else name
        line += f" · {price:g} 碎钱" if price is not None else " · 未填报价"
        if inferred:
            line += "（标题报价）"
        if price is None and reference is not None:
            line += f"（图鉴参考 {reference:g} 碎钱）"
        if code:
            line += f" · 星空码 {code}"
        if note := _text(row.get("notes"), 38):
            line += f"\n备注：{note}"
        blocks.append(line)
    if not postings:
        blocks.append("这页没有找到在售投稿。")
    return join_reply([*blocks, footer])


_PAGE_PREFIX = re.compile(r"^第\s*([0-9]{1,3})\s*页(?:\s+|$)")
_SHARE_CODE = re.compile(r"(?<![0-9A-Z])[0-9A-Z]{8}(?![0-9A-Z])")
MAX_TEAM_ITEMS = 8
MAX_TRADE_ITEMS = 8
MAX_SHARE_ITEMS = 8
MAX_INVITE_CODES = 5


def _split_page(query: str) -> tuple[int, str]:
    text = query.strip()
    match = _PAGE_PREFIX.match(text)
    if match:
        return max(1, int(match[1])), text[match.end() :].strip()
    return 1, text


def _beijing_time(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        return ""
    try:
        text_value = value.strip()
        if text_value.endswith(("Z", "z")):
            text_value = text_value[:-1] + "+00:00"
        moment = datetime.fromisoformat(text_value)
    except ValueError:
        return ""
    if moment.tzinfo is None:
        return ""
    return moment.astimezone(GAME_TIMEZONE).strftime("%m/%d %H:%M")


def _page_totals(data: dict) -> tuple[int | None, int | None]:
    info = data.get("pagination")
    if not isinstance(info, dict):
        return None, None
    pages = _number(info.get("totalPages"))
    total = _number(info.get("total"))
    return (
        int(pages) if pages else None,
        int(total) if total else None,
    )


def _page_block(page: int, pages: int | None, total: int | None) -> str:
    line = f"第 {page} 页"
    if pages and pages > 1:
        line += f" / 共 {pages} 页"
    if total:
        line += f" · 共 {total} 条"
    return line


MIYOUSHE_LINK = re.compile(
    r"https://(?:www\.)?miyoushe\.com/[A-Za-z0-9]+/(?:article|detail)/\d{1,16}"
)


def _contact_text(value: Any) -> str:
    raw = " ".join(value.split()) if isinstance(value, str) else ""
    if not raw:
        return ""
    if match := MIYOUSHE_LINK.search(raw):
        return f"米游社帖子 {match.group(0)}"
    return raw[:40]


def _share_codes(row: dict) -> list[str]:
    found: list[str] = []
    for key in ("title", "description", "shareCode", "workshopCode"):
        value = row.get(key)
        if not isinstance(value, str):
            continue
        for match in _SHARE_CODE.findall(value.upper()):
            if match not in found:
                found.append(match)
    return found


def _share_note(row: dict, codes: list[str]) -> str:
    note = _text(row.get("description"), 80)
    title = _text(row.get("title"), 80)
    for code in codes:
        note = note.replace(code, " ")
    note = " ".join(note.split())
    if len(note) < 4 or note == title:
        return ""
    return note[:40]


async def query_team_up(api: PlanetApiClient, query: str = "") -> str:
    """List the public 联机组队 board; never posts or joins."""
    page, keyword = _split_page(query)
    params: dict[str, str | int] = (
        {"page": 1, "limit": 50} if keyword else {"page": page, "limit": MAX_TEAM_ITEMS}
    )
    data = _object_data(await api.get_json("team-up", params=params))
    rows = [
        row for row in _rows(data, "items") if row.get("status") in (None, "active")
    ]
    if keyword:
        needle = compact(keyword)
        rows = [
            row
            for row in rows
            if needle
            in compact(
                " ".join(
                    str(row.get(key) or "")
                    for key in ("title", "game", "authorName", "starCode")
                )
            )
        ]
    rows = rows[:MAX_TEAM_ITEMS]
    pages, total = _page_totals(data)
    blocks = ["联机组队 · 星光小站"]
    if not keyword:
        blocks.append(_page_block(page, pages, total))
    for index, row in enumerate(rows, 1):
        title = _text(row.get("title"), 40) or "组队"
        details = []
        if game := _text(row.get("game"), 40):
            details.append(game)
        if author := _text(row.get("authorName"), 24):
            details.append(f"发起人 {author}")
        members = _number(row.get("memberCount")) or 0
        limit = _number(row.get("maxPlayers"))
        if limit:
            details.append(f"{int(members)}/{int(limit)} 人")
        if row.get("isFull"):
            details.append("已满员")
        if row.get("started"):
            details.append("已开始")
        if when := _beijing_time(row.get("startAt")):
            details.append(f"{when} 开始")
        if code := _text(row.get("starCode"), 24):
            details.append(f"星空码 {code}")
        blocks.append("\n".join((f"{index}. {title}", " · ".join(details))))
    if not rows:
        blocks.append("没有找到相关的组队帖。" if keyword else "这页没有联机组队帖。")
    if not keyword and pages and page < pages and page < 99:
        blocks.append(f"下一页：/组队 第{page + 1}页")
    blocks.append("玩家投稿，联机请双方自行沟通。")
    return join_reply(blocks)


async def query_invites(api: PlanetApiClient, query: str = "") -> str:
    """Show community invite codes shared on the public board."""
    term = query.strip().casefold()
    data = _object_data(await api.get_json("invites", params={"limit": 40, "page": 1}))
    activities = [
        row
        for row in data.get("activities", ())
        if isinstance(row, dict) and _text(row.get("key"), 24)
    ]
    rows = _rows(data, "items")
    selected = None
    if term:
        for row in activities:
            names = (
                _text(row.get("key"), 24).casefold(),
                _text(row.get("shortLabel"), 24).casefold(),
                _text(row.get("label"), 40).casefold(),
            )
            if any(name and (term == name or term in name) for name in names):
                selected = row
                break
        if selected is None:
            options = "、".join(
                _text(row.get("shortLabel"), 24) or _text(row.get("key"), 24)
                for row in activities
            )
            return join_reply(
                [
                    "邀请码互助 · 星光小站",
                    f"可选活动：{options}。例如 /邀请码 杏鲍菇。"
                    if options
                    else "暂时没有可查看的邀请活动。",
                ]
            )
        data = _object_data(
            await api.get_json(
                "invites",
                params={
                    "activity": _text(selected.get("key"), 24),
                    "limit": 30,
                    "page": 1,
                },
            )
        )
        rows = _rows(data, "items")
        activities = [selected]
    if not activities:
        activities = [{"key": "star_gift", "label": "邀请码", "shortLabel": "邀请码"}]
    counts = data.get("counts") if isinstance(data.get("counts"), dict) else {}
    blocks = ["邀请码互助 · 星光小站"]
    for row in activities:
        key = _text(row.get("key"), 24)
        label = _text(row.get("label"), 40) or key
        pool = [item for item in rows if (item.get("activity") or key) == key]
        pinned = [item for item in pool if item.get("isPinned")]
        others = sorted(
            (item for item in pool if not item.get("isPinned")),
            key=lambda item: str(item.get("createdAt") or ""),
            reverse=True,
        )
        limit = MAX_INVITE_CODES if selected is not None else 2
        pick = [item for item in (pinned + others) if _text(item.get("code"), 24)][
            :limit
        ]
        lines = [label]
        meta = []
        if period := _text(row.get("period"), 30):
            meta.append(period)
        if total := _number(counts.get(key)):
            meta.append(f"社区共 {int(total)} 个")
        if meta:
            lines.append(" · ".join(meta))
        for item in pick:
            text_line = f"邀请码：{_text(item.get('code'), 24)}"
            if item.get("isPinned"):
                text_line += "（置顶）"
            if author := _text(item.get("authorName"), 24):
                text_line += f" · {author}"
            lines.append(text_line)
            if url := _text(item.get("url"), 160):
                lines.append(url)
            if post := _text(item.get("sourcePostUrl"), 200):
                lines.append(f"米游社帖子：{post}")
        if not pick:
            lines.append("暂时没有可用的邀请码。")
        blocks.append("\n".join(lines))
        if landing := _text(row.get("landing"), 160):
            blocks.append(f"活动页：{landing}")
    if selected is None:
        blocks.append("看指定活动：/邀请码 杏鲍菇 · /邀请码 好星友")
    blocks.append("社区分享，获取次数与有效期以活动页为准。")
    return join_reply(blocks)


async def query_consignment(api: PlanetApiClient, query: str = "") -> str:
    """List public consignment posts."""
    return await _query_trade(api, query, "寄售")


async def query_wanted(api: PlanetApiClient, query: str = "") -> str:
    """List public wanted posts."""
    return await _query_trade(api, query, "求购")


async def _query_trade(api: PlanetApiClient, query: str, kind: str) -> str:
    page, keyword = _split_page(query)
    endpoint = "shop/consignment/items" if kind == "寄售" else "shop/wanted/items"
    variants = [keyword]
    if keyword and (rewritten := canonical(compact(keyword))) != compact(keyword):
        variants.append(rewritten)
    rows: list[dict] = []
    data: dict = {}
    for term in variants:
        params: dict[str, str | int] = {"limit": MAX_TRADE_ITEMS, "page": page}
        if term:
            params["search"] = term
        data = _object_data(await api.get_json(endpoint, params=params))
        rows = [
            row
            for row in _rows(data, "items")
            if row.get("status") == "active" and _text(row.get("item_name"), 60)
        ]
        if rows or page > 1:
            break
    rows = rows[:MAX_TRADE_ITEMS]
    pages, total = _page_totals(data)
    blocks = [
        f"{kind} · 星光小站{f' · {keyword}' if keyword else ''}",
        _page_block(page, pages, total),
    ]
    for row in rows:
        name = _text(row.get("item_name"), 48)
        count = _number(row.get("item_count"))
        line = f"{name} ×{int(count)}" if count else name
        if code := _text(row.get("star_code"), 24):
            line += f" · 星空码 {code}"
        if note := _text(row.get("notes") or row.get("description"), 40):
            line += f"\n备注：{note}"
        if contact := _contact_text(row.get("contact_info")):
            line += f"\n联系：{contact}"
        blocks.append(line)
    if not rows:
        blocks.append(
            "这页没有在售寄售物品。" if kind == "寄售" else "这页没有求购信息。"
        )
    if pages and page < pages and page < 99:
        blocks.append(
            f"下一页：/{kind} 第{page + 1}页" + (f" {keyword}" if keyword else "")
        )
    blocks.append(
        "玩家投稿，交易请双方自行确认。"
        if kind == "寄售"
        else "玩家投稿，回应方式以帖内留言为准。"
    )
    return join_reply(blocks)


async def query_planet_share(api: PlanetApiClient, query: str = "") -> str:
    """List public planet share posts; read-only."""
    page, keyword = _split_page(query)
    params: dict[str, str | int] = (
        {"limit": 48, "page": 1}
        if keyword
        else {"limit": MAX_SHARE_ITEMS, "page": page}
    )
    data = _object_data(await api.get_json("planet-share", params=params))
    rows = [
        row
        for row in _rows(data, "items")
        if _text(row.get("title"), 60) or _text(row.get("description"), 60)
    ]
    if keyword:
        needle = compact(keyword)
        rows = [
            row
            for row in rows
            if needle
            in compact(
                " ".join(
                    str(row.get(key) or "")
                    for key in (
                        "title",
                        "description",
                        "uploaderName",
                        "author",
                        "shareCode",
                        "workshopCode",
                    )
                )
                + " "
                + " ".join(_share_codes(row))
            )
        ]
    rows = rows[:MAX_SHARE_ITEMS]
    pages, total = _page_totals(data)
    blocks = [f"星球分享 · 星光小站{f' · {keyword}' if keyword else ''}"]
    if not keyword:
        blocks.append(_page_block(page, pages, total))
    for index, row in enumerate(rows, 1):
        title = _text(row.get("title"), 40) or "星球分享"
        codes = _share_codes(row)
        details = []
        if codes:
            details.append(f"星空码 {codes[0]}")
        if uploader := _text(row.get("uploaderName") or row.get("author"), 24):
            details.append(f"上传者 {uploader}")
        if views := _number(row.get("viewCount")):
            details.append(f"浏览 {int(views)}")
        lines = [f"{index}. {title}", " · ".join(details)]
        if note := _share_note(row, codes):
            lines.append(f"描述：{note}")
        blocks.append("\n".join(lines))
    if not rows:
        blocks.append("没有找到相关的星球分享。" if keyword else "这页没有星球分享。")
    if not keyword and pages and page < pages and page < 99:
        blocks.append(f"下一页：/星球分享 第{page + 1}页")
    blocks.append("用星空码可去对方星球参观；部分内容为玩家投稿。")
    return join_reply(blocks)
