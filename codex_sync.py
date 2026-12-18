"""Read bounded public codex snapshots from the community data API."""

from __future__ import annotations

from typing import Any

from .api_client import JsonHttpClient, PlanetApiError

BASE_URL = "https://xinggu.i7f.cn/api"
SOURCE_URL = "https://xinggu.i7f.cn/"
ENDPOINTS = (
    ("recipes", "recipes"),
    ("neighbors", "neighbors"),
    ("flowers", "flowers"),
    ("starsea", "starsea"),
    ("redeem-codes", "codes"),
)
MAX_RECORDS = 2000


class PublicCodexClient(JsonHttpClient):
    """Fetch and normalize public records without credentials or redirects."""

    def __init__(self, timeout: float = 8.0):
        super().__init__(timeout)

    async def fetch(self) -> dict[str, list[dict[str, Any]] | BaseException]:
        import asyncio

        async def fetch_one(endpoint: str, key: str):
            payload = await self._get_json(f"{BASE_URL}/{endpoint}")
            if not isinstance(payload, dict) or payload.get("code") != 0:
                raise PlanetApiError("公开资料接口返回格式无效")
            data = payload.get("data")
            if not isinstance(data, dict):
                raise PlanetApiError("公开资料数据格式无效")
            rows = self._map(endpoint, data)
            if len(rows) > MAX_RECORDS:
                raise PlanetApiError("公开资料条目超过限制")
            return key, rows

        jobs = await asyncio.gather(
            *(fetch_one(endpoint, key) for endpoint, key in ENDPOINTS),
            return_exceptions=True,
        )
        return {
            key: item if isinstance(item, BaseException) else item[1]
            for (_, key), item in zip(ENDPOINTS, jobs, strict=True)
        }

    async def fetch_codes(self) -> list[dict[str, Any]]:
        endpoint, _ = ENDPOINTS[-1]
        payload = await self._get_json(f"{BASE_URL}/{endpoint}")
        if not isinstance(payload, dict) or payload.get("code") != 0:
            raise PlanetApiError("公开兑换码接口返回格式无效")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise PlanetApiError("公开兑换码数据格式无效")
        rows = self._map(endpoint, data)
        if len(rows) > MAX_RECORDS:
            raise PlanetApiError("公开兑换码条目超过限制")
        return rows

    @staticmethod
    def _source(topic: str) -> dict[str, str]:
        return {
            "site": f"星谷数据公开接口 · {topic}",
            "url": SOURCE_URL,
            "scope": (
                "社区整理的在线资料，可能与当前游戏版本不同；请以游戏内当前资料为准。"
            ),
        }

    @classmethod
    def _map(cls, endpoint: str, data: dict[str, Any]) -> list[dict[str, Any]]:
        if endpoint == "recipes":
            rows = data.get("recipes")
            if not isinstance(rows, list):
                raise PlanetApiError("菜谱数据格式无效")
            return [
                {**row, "source": row.get("source") or cls._source("菜谱")}
                for row in rows
                if isinstance(row, dict)
            ]

        if endpoint == "neighbors":
            rows = data.get("neighbors")
            if not isinstance(rows, list):
                raise PlanetApiError("友邻数据格式无效")
            result = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                guide = {}
                for field, label in (
                    ("likes", "喜爱"),
                    ("goodwill", "好感"),
                    ("dislikes", "反感"),
                ):
                    values = row.get(field)
                    if not isinstance(values, list):
                        continue
                    names = [
                        str(item.get("name") or "")
                        if isinstance(item, dict)
                        else str(item)
                        for item in values
                    ]
                    if names := [name for name in names if name]:
                        guide[label] = "、".join(names)
                result.append(
                    {
                        **row,
                        "giftGuide": {**guide, **(row.get("giftGuide") or {})},
                        "source": row.get("source") or cls._source("友邻档案与送礼"),
                    }
                )
            return result

        if endpoint == "flowers":
            flowers, crossbreed = data.get("flowers"), data.get("recipes")
            if not isinstance(flowers, list) or not isinstance(crossbreed, list):
                raise PlanetApiError("花卉数据格式无效")
            return [
                *(
                    {**row, "source": row.get("source") or cls._source("花卉图鉴")}
                    for row in flowers
                    if isinstance(row, dict)
                ),
                *(
                    {
                        **row,
                        "name": row.get("result", ""),
                        "parents": [
                            name
                            for name in (row.get("parent1"), row.get("parent2"))
                            if name
                        ],
                        "quality": row.get("grade", ""),
                        "source": cls._source("花卉杂交"),
                    }
                    for row in crossbreed
                    if isinstance(row, dict) and row.get("result")
                ),
            ]

        if endpoint == "starsea":
            maps, species = data.get("maps"), data.get("species")
            if not isinstance(maps, list) or not isinstance(species, list):
                raise PlanetApiError("星海数据格式无效")
            return [
                {
                    "maps": [
                        {**row, "source": cls._source("星屿地图")}
                        for row in maps
                        if isinstance(row, dict)
                    ],
                    "species": [
                        {
                            **row,
                            "source": row.get("source") or cls._source("星海生物"),
                        }
                        for row in species
                        if isinstance(row, dict)
                    ],
                }
            ]

        if endpoint == "redeem-codes":
            rows = data.get("items")
            if not isinstance(rows, list):
                raise PlanetApiError("兑换码数据格式无效")
            result = []
            for row in rows:
                if not isinstance(row, dict) or not isinstance(row.get("code"), str):
                    continue
                region = row.get("region", "")
                scope = {"cn": "国服", "global": "国际服"}.get(region, region)
                result.append(
                    {
                        **row,
                        "name": row["code"],
                        "issuer": "官方公告（社区整理）",
                        "validUntil": row.get("expiresAt", ""),
                        "scope": scope,
                        "source": {
                            **cls._source("兑换码列表"),
                            "scope": (
                                "社区接口记录的服务器范围和期限，未经官方兑换页面逐项核实；"
                                "当前有效状态以官方兑换页面为准。"
                            ),
                        },
                    }
                )
            return result

        raise PlanetApiError("未知公开资料接口")
