"""Read-only queries for the official CN market event used by the game."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from .api_client import JsonHttpClient, PlanetApiError, PlanetHttpError
from .presentation import join_reply

COOKIE_ENV = "PLANET_MARKET_COOKIE"
ORIGIN = "https://act.mihoyo.com"
EVENT_URL = f"{ORIGIN}/planet/event/e20261204market-r3pqf8/index.html"
API_BASE = "https://api-takumi.mihoyo.com/event/hyg_wet_market"
GAME_TIMEZONE = timezone(timedelta(hours=8))
MAX_ITEMS = 12


class MarketLoginRequired(PlanetApiError):
    """The official account session is missing, invalid, or expired."""


class MarketCookieInvalid(PlanetApiError):
    """The configured value is not a usable Cookie header value."""


class OfficialMarketClient(JsonHttpClient):
    """Send the account session only to the event's fixed, read-only endpoints."""

    async def shop_home(self, cookie: str) -> dict:
        return await self._market_json("shop/home", cookie)

    async def crop_board(self, cookie: str) -> dict:
        return await self._market_json(
            "market/list", cookie, type="Crop", filter_item_id=0
        )

    async def _market_json(self, path: str, cookie: str, **params: Any) -> dict:
        cookie = cookie.strip(" ")
        if not cookie:
            raise MarketLoginRequired()
        if (
            len(cookie) > 8192
            or any(not 32 <= ord(char) <= 126 for char in cookie)
            or cookie.lower().startswith("cookie:")
            or "=" not in cookie
        ):
            raise MarketCookieInvalid()
        try:
            payload = await self._get_json(
                f"{API_BASE}/{path}",
                params={"game_biz": "hyg_cn", "lang": "zh-cn", **params},
                headers={"Cookie": cookie, "Origin": ORIGIN, "Referer": EVENT_URL},
            )
        except PlanetHttpError as exc:
            if exc.status == 401:
                raise MarketLoginRequired() from None
            raise
        if not isinstance(payload, dict):
            raise PlanetApiError("Unexpected market response")
        if payload.get("retcode") == -100:
            raise MarketLoginRequired()
        if payload.get("retcode") != 0:
            raise PlanetApiError("Market request rejected")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise PlanetApiError("Expected an object in market response")
        return data


def _rows(data: dict, key: str) -> list[dict]:
    rows = data.get(key)
    if not isinstance(rows, list):
        raise PlanetApiError(f"Missing market list: {key}")
    return [row for row in rows if isinstance(row, dict)]


def _matching_name(row: dict, needle: str) -> str:
    raw = row.get("name")
    if not isinstance(raw, str):
        return ""
    name = " ".join(raw.split())[:48]
    return name if needle.casefold() in name.casefold() else ""


def _price(row: dict) -> int | None:
    price = row.get("price")
    return price if type(price) is int and 0 < price <= 10**9 else None


def _refresh_time(data: Any) -> str:
    if not isinstance(data, dict):
        return ""
    value = data.get("refresh_end_time")
    if (
        isinstance(value, str)
        and value.isascii()
        and len(value) <= 10
        and value.isdigit()
    ):
        value = int(value)
    if type(value) is not int or not 1_000_000_000 <= value <= 4_102_444_800:
        return ""
    return datetime.fromtimestamp(value, GAME_TIMEZONE).strftime("%m-%d %H:%M")


def render_own_prices(data: dict, query: str = "") -> str:
    lines = ["今日菜市", ""]
    if data.get("crop_price_from_market_pool") is True:
        lines.append("市集汇总价，不一定是你的角色报价。")
    elif data.get("crop_need_game_login_hint") is True:
        lines.append("进游戏后再查，可更新角色菜价。")
    entries = [
        f"{name}：收购价 {price}"
        for row in _rows(data, "crops")
        if (name := _matching_name(row, query)) and (price := _price(row)) is not None
    ]
    lines.extend(entries[:MAX_ITEMS] or ["这轮没找到相关菜价。"])
    if len(entries) > MAX_ITEMS:
        lines.append("可输入作物名筛选。")
    if refresh := _refresh_time(data.get("crop_countdown")):
        lines.append(f"本轮结束：{refresh}")
    return join_reply(["\n".join(lines)])


def render_shop(data: dict, query: str = "") -> str:
    lines = ["格连商店"]
    for key, title, countdown in (
        ("seeds", "种子", "seed_countdown"),
        ("goods", "商品", "goods_countdown"),
    ):
        names = list(
            dict.fromkeys(
                name for row in _rows(data, key) if (name := _matching_name(row, query))
            )
        )
        lines.extend(["", title, *(names[:MAX_ITEMS] or ["暂无记录"])])
        if len(names) > MAX_ITEMS:
            lines.append("可输入商品名筛选。")
        if refresh := _refresh_time(data.get(countdown)):
            lines.append(f"本轮结束：{refresh}")
    return join_reply(["\n".join(lines)])


def render_crop_board(data: dict, query: str = "") -> str:
    best: dict[str, int] = {}
    for row in _rows(data, "entries"):
        item = row.get("item")
        if row.get("stale_period") is not False or not isinstance(item, dict):
            continue
        name, price = _matching_name(item, query), _price(item)
        if name and price is not None:
            best[name] = max(best.get(name, 0), price)
    ranked = sorted(best.items(), key=lambda pair: (-pair[1], pair[0]))
    lines = ["菜市看板 · 玩家报价", ""]
    lines.extend(
        [f"{name}：最高收购价 {price}" for name, price in ranked[:MAX_ITEMS]]
        or ["这轮没找到相关报价。"]
    )
    if ranked:
        lines.extend(["", "仅统计本次查到的报价。"])
    if len(ranked) > MAX_ITEMS:
        lines.append("可输入作物名筛选。")
    if refresh := _refresh_time({"refresh_end_time": data.get("cur_refresh_end_time")}):
        lines.append(f"本轮结束：{refresh}")
    return join_reply(["\n".join(lines)])
