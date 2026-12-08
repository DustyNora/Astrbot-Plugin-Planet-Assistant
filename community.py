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
MAX_PRICE_PAGES = 10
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
    today = (now or datetime.now(GAME_TIMEZONE)).astimezone(GAME_TIMEZONE).date()
    crop_prices: dict[str, set[tuple[float, str]]] = {}
    params: dict[str, str | int] = {"type": "vegetable_price", "limit": 100}
    seen: set[str] = set()
    limited = False
    try:
        async with asyncio.timeout(16):
            for _ in range(MAX_PRICE_PAGES):
                page = _object_data(await api.get_json("tickets", params=params))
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
                        continue
                    star_code = _text(ticket.get("star_code"), 24)
                    for raw_crop, raw_price in _crop_prices(ticket):
                        crop, price = _text(raw_crop), _number(raw_price)
                        if (
                            crop
                            and price is not None
                            and query.casefold() in crop.casefold()
                        ):
                            crop_prices.setdefault(crop, set()).add((price, star_code))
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
    blocks = [title]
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
