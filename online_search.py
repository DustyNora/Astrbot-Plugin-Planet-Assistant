"""Search fixed public sources for game facts used by AI answers."""

from __future__ import annotations

import asyncio
import re
from datetime import UTC, datetime
from html import unescape
from urllib.parse import quote

from .api_client import JsonHttpClient, PlanetApiClient, PlanetApiError
from .community import _number, _object_data, _rows, _text, shop_quote

WIKI_BASE = "https://wiki.biligame.com/xbgd/"
SHOP_URL = "https://xbgd.sanha2333.cn/api/shop/shop/items"
SHOP_INTENT = re.compile(
    r"格连|在售|报价|库存|有卖|多少钱|价格|碎钱|商店|好星友市集|星光小站"
)
SHOP_WORDS = {
    "市集",
    "好星友市集",
    "星光小站",
    "格连商店",
    "商店",
    "价格",
    "报价",
    "库存",
    "多少钱",
}
TERM = re.compile(r"[\u3400-\u9fffA-Za-z0-9][\u3400-\u9fffA-Za-z0-9 ·]{1,29}")


def _wiki_rows(data: object, term: str) -> list[dict]:
    if not isinstance(data, dict) or not isinstance(data.get("query"), dict):
        return []
    hits = data["query"].get("search")
    if not isinstance(hits, list):
        return []
    rows = []
    for hit in hits[:3]:
        if not isinstance(hit, dict):
            continue
        name = _text(hit.get("title"), 80)
        if not name or name == "首页" or hit.get("ns") != 0:
            continue
        snippet = hit.get("snippet")
        if not isinstance(snippet, str):
            continue
        text = _text(unescape(re.sub(r"<[^>]*>", "", snippet[:2400])), 900)
        text = re.sub(r"^首页.*?WIKI功能.动手编辑～。?\s*", "", text)
        if text and (
            term.casefold() in name.casefold() or term.casefold() in text.casefold()
        ):
            rows.append(
                {
                    "name": name,
                    "summary": text[:280],
                    "url": WIKI_BASE + quote(name, safe=""),
                }
            )
    return rows


def _online_row(name: str, summary: str, site: str, url: str) -> dict:
    return {
        "name": name,
        "summary": summary,
        "source": {"site": site, "url": url},
        "online": True,
    }


class OnlineGameSearch(JsonHttpClient):
    def __init__(self):
        super().__init__(timeout=4.0)

    async def _wiki(self, term: str) -> list[dict]:
        data = await self._get_json(
            WIKI_BASE + "api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": term,
                "srlimit": 3,
                "srnamespace": 0,
                "format": "json",
            },
        )
        return [
            _online_row(
                row["name"],
                row["summary"],
                "星布谷地 BWIKI（社区搜索摘要，版本以原文为准）",
                row["url"],
            )
            for row in _wiki_rows(data, term)[:2]
        ]

    @staticmethod
    async def _shop(
        api: PlanetApiClient, term: str, known_names: set[str]
    ) -> list[dict]:
        data = _object_data(
            await api.get_json(
                "shop/shop/items", params={"limit": 8, "page": 1, "search": term}
            )
        )
        rows = []
        minute = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
        for item in _rows(data, "items")[:8]:
            if item.get("status") != "active":
                continue
            name, price, count, inferred = shop_quote(item, known_names)
            if not name or term.casefold() not in name.casefold():
                continue
            parts = [f"查询时标记在售（{minute}）"]
            if price is not None:
                label = "标题报价" if inferred else "玩家报价"
                parts.append(f"{label} {price:g} 碎钱")
            else:
                parts.append("玩家未填报价")
                if (reference := _number(item.get("catalog_price"))) is not None:
                    parts.append(f"图鉴参考 {reference:g} 碎钱")
            if count is not None:
                parts.append(f"数量 {count:g}")
            rows.append(
                _online_row(
                    name,
                    "，".join(parts),
                    "星光小站格连商店（玩家投稿，以到店为准）",
                    SHOP_URL + "?limit=8&page=1&search=" + quote(term),
                )
            )
        priced = sorted(rows, key=lambda row: "玩家未填报价" in row["summary"])
        return priced[:2]

    async def search(
        self,
        api: PlanetApiClient,
        question: str,
        terms: list[str],
        known_names: set[str],
    ) -> list[dict]:
        keys = list(
            dict.fromkeys(
                term
                for term in terms
                if TERM.fullmatch(term) and term not in SHOP_WORDS
            )
        )[:2]
        if not keys:
            return []
        calls = []
        if SHOP_INTENT.search(question):
            calls.append(self._shop(api, keys[0], known_names))
        calls.extend(self._wiki(term) for term in keys)

        async def get(call):
            try:
                async with asyncio.timeout(4.5):
                    return await call
            except (PlanetApiError, TimeoutError):
                return []

        batches = await asyncio.gather(*(get(call) for call in calls))
        rows = {}
        for batch in batches:
            for row in batch:
                key = (row["source"]["site"], row["name"], row["summary"])
                rows.setdefault(key, row)
        return list(rows.values())[:4]
