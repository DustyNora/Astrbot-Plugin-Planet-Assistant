import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest
from planet_assistant_test_plugin import api_client
from planet_assistant_test_plugin.api_client import PlanetApiClient, PlanetApiError
from planet_assistant_test_plugin.community import (
    query_prices,
    query_rankings,
    query_shop,
)


def test_prices_use_game_day_pagination_and_deduplication():
    now = datetime.fromisoformat("2026-12-06T01:00:00+08:00")
    row = {
        "created_at": "2026-12-05T16:30:00Z",
        "status": "approved",
        "related_name": "辣椒",
        "related_value": 19,
        "star_code": "TEST",
        "crops_data": "辣椒:19；水稻:18",
    }
    older = {**row, "created_at": "2026-12-05T15:59:59Z", "related_value": 999}
    pending = {**row, "status": "pending", "star_code": "HIDDEN"}
    api = PlanetApiClient()
    api.get_json = AsyncMock(
        side_effect=[
            {
                "success": True,
                "data": {"tickets": [row, older], "hasMore": True, "nextCursor": "abc"},
            },
            {"success": True, "data": {"items": [pending, row], "hasMore": False}},
        ]
    )
    text = asyncio.run(query_prices(api, "辣椒", now=now))
    assert text == "今日菜价 · 星光小站\n\n辣椒\n19 碎钱 · 星空码 TEST"
    assert "水稻" not in text and "999" not in text and "HIDDEN" not in text
    assert api.get_json.await_args_list[1].kwargs["params"]["cursor"] == "abc"


def test_prices_stop_if_cursor_repeats():
    api = PlanetApiClient()
    api.get_json = AsyncMock(
        return_value={"data": {"tickets": [], "hasMore": True, "nextCursor": "same"}}
    )
    text = asyncio.run(query_prices(api))
    assert "部分报价未能读取" in text
    assert api.get_json.await_count == 2


def test_rankings_sort_filter_and_preserve_units():
    api = PlanetApiClient()
    api.get_json = AsyncMock(
        return_value={
            "success": True,
            "data": {
                "groups": [
                    {
                        "category": "昆虫",
                        "size": {
                            "items": [
                                {
                                    "related_name": "金龟子",
                                    "related_value": 12,
                                    "unit": "厘",
                                    "author_name": "玩家 A",
                                },
                                {
                                    "related_name": "天牛",
                                    "related_value": 50,
                                    "unit": "厘",
                                },
                                {
                                    "related_name": "金龟子",
                                    "related_value": 20,
                                    "unit": "厘",
                                    "capture_count": 4,
                                },
                                {
                                    "related_name": "金龟子",
                                    "related_value": "NaN",
                                    "unit": "厘",
                                },
                            ]
                        },
                    }
                ]
            },
        }
    )
    title, separator, first, second = asyncio.run(
        query_rankings(api, "金龟子")
    ).splitlines()
    assert separator == ""
    assert "星光小站" in title
    assert "20 厘 · 匿名玩家 · 捕获 4 次" in first
    assert "12 厘 · 玩家 A" in second
    api.get_json.assert_awaited_once_with("rankings/top")


def test_api_failure_does_not_look_like_empty_search():
    api = PlanetApiClient()
    api.get_json = AsyncMock(return_value={"success": False, "message": "server error"})
    with pytest.raises(PlanetApiError):
        asyncio.run(query_rankings(api))


class FakeResponse:
    status = 200
    content_length = None

    def __init__(self, chunks):
        self.content = self
        self.chunks = chunks

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        pass

    async def iter_chunked(self, size):
        for chunk in self.chunks:
            yield chunk


@pytest.mark.parametrize(
    "chunks, expected", [([b'{"a":', b"1}"], {"a": 1}), ([b" " * 6] * 2, None)]
)
def test_client_reads_all_chunks_with_total_size_limit(chunks, expected):
    api = PlanetApiClient()
    with (
        patch.object(api_client, "MAX_RESPONSE_BYTES", 10),
        patch.object(api, "_get_session") as session,
    ):
        session.return_value.get.return_value = FakeResponse(chunks)
        if expected is None:
            with pytest.raises(PlanetApiError, match="size limit"):
                asyncio.run(api.get_json("rankings/top"))
        else:
            assert asyncio.run(api.get_json("rankings/top")) == expected
        assert session.return_value.get.call_args.kwargs["allow_redirects"] is False


def test_shop_search_alias_prices_and_pagination():
    api = PlanetApiClient()
    api.get_json = AsyncMock(
        side_effect=[
            {"data": {"items": []}},
            {
                "data": {
                    "items": [
                        {
                            "status": "active",
                            "item_name": "复古电脑",
                            "item_count": 2,
                            "price": 100,
                            "star_code": "TEST",
                        },
                        {"status": "active", "item_name": "电脑", "catalog_price": 200},
                        {"status": "sold", "item_name": "电脑-已售"},
                    ],
                    "pagination": {"totalPages": 3},
                }
            },
        ]
    )
    text = asyncio.run(query_shop(api, "计算机"))
    assert [
        call.kwargs["params"]["search"] for call in api.get_json.await_args_list
    ] == ["计算机", "电脑"]
    assert text.index("电脑 · 未填报价（图鉴参考 200 碎钱）") < text.index(
        "复古电脑 ×2 · 100 碎钱"
    )
    assert "已售" not in text and "第2页 电脑" in text
