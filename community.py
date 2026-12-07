"""Read-only queries for the public XBGD (星光小站) endpoints."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from math import isfinite
from typing import Any

from .api_client import PlanetApiClient, PlanetApiError
from .presentation import join_reply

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
        blocks.append("想看某种作物？试试 p菜价 辣椒。")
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
