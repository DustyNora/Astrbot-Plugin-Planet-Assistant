import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, patch

import pytest
from planet_assistant_test_plugin import api_client
from planet_assistant_test_plugin.api_client import PlanetApiClient, PlanetApiError
from planet_assistant_test_plugin.community import (
    query_consignment,
    query_invites,
    query_planet_share,
    query_prices,
    query_rankings,
    query_shop,
    query_team_up,
    query_wanted,
    veg_round_line,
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
    assert text.startswith(
        "今日菜价 · 星光小站\n\n夜间轮次 20:00-08:00 · 距下一轮还有 7 小时 0 分钟\n\n"
    )
    assert text.endswith("辣椒\n19 碎钱 · 星空码 TEST")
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


def test_veg_round_line_switches_at_eight_and_twenty():
    morning = datetime.fromisoformat("2026-12-18T07:59:00+08:00")
    assert veg_round_line(morning) == "夜间轮次 20:00-08:00 · 距下一轮还有 1 分钟"
    day = datetime.fromisoformat("2026-12-18T08:00:00+08:00")
    assert veg_round_line(day) == "日间轮次 08:00-20:00 · 距下一轮还有 12 小时 0 分钟"
    night = datetime.fromisoformat("2026-12-18T21:30:00+08:00")
    assert (
        veg_round_line(night) == "夜间轮次 20:00-08:00 · 距下一轮还有 10 小时 30 分钟"
    )


def test_team_up_maps_members_codes_and_pagination():
    api = PlanetApiClient()
    api.get_json = AsyncMock(
        return_value={
            "success": True,
            "data": {
                "items": [
                    {
                        "id": "a",
                        "title": "互助浇水",
                        "game": "浇水互助",
                        "authorName": "狸花生",
                        "starCode": "IP9ZRW6P",
                        "maxPlayers": 3,
                        "memberCount": 2,
                        "startAt": "2026-12-18T08:30:00.000Z",
                        "status": "active",
                        "isFull": False,
                        "started": True,
                    },
                    {"id": "b", "title": "已结束", "status": "closed"},
                ],
                "pagination": {"page": 1, "limit": 8, "total": 10, "totalPages": 2},
            },
        }
    )
    text = asyncio.run(query_team_up(api))
    assert text.startswith("联机组队 · 星光小站\n\n第 1 页 / 共 2 页 · 共 10 条")
    assert (
        "1. 互助浇水\n浇水互助 · 发起人 狸花生 · 2/3 人 · 已开始 · 12/18 16:30 开始 · 星空码 IP9ZRW6P"
        in text
    )
    assert "已结束" not in text and "下一页：/组队 第2页" in text
    assert api.get_json.await_args.kwargs["params"] == {"page": 1, "limit": 8}


def test_team_up_keyword_filters_locally_without_cursor_misuse():
    api = PlanetApiClient()
    api.get_json = AsyncMock(
        return_value={
            "data": {
                "items": [
                    {"title": "固定浇水搭子", "authorName": "小明", "status": "active"},
                    {"title": "飞行棋", "status": "active"},
                ]
            }
        }
    )
    text = asyncio.run(query_team_up(api, "浇水"))
    assert "固定浇水搭子" in text and "飞行棋" not in text
    assert "下一页" not in text
    api.get_json.assert_awaited_once_with("team-up", params={"page": 1, "limit": 50})


def test_invites_keep_pinned_codes_and_filter_activity():
    payload = {
        "success": True,
        "data": {
            "activities": [
                {
                    "key": "lottery",
                    "label": "杏鲍菇转转乐 · 邀请抽奖",
                    "shortLabel": "杏鲍菇",
                    "period": "即日起 ~ 12 月 25 日 10:00",
                    "landing": "https://act.mihoyo.com/planet/example",
                }
            ],
            "counts": {"lottery": 5286},
            "items": [
                {
                    "activity": "lottery",
                    "code": "PINNED01",
                    "isPinned": 1,
                    "url": "https://mhyurl.cn/pinned",
                    "createdAt": "2026-12-01T00:37:33.635Z",
                },
                {
                    "activity": "lottery",
                    "code": "OLDER002",
                    "isPinned": 0,
                    "url": "https://mhyurl.cn/older",
                    "authorName": "玩家甲",
                    "createdAt": "2026-12-17T00:00:00.000Z",
                },
                {
                    "activity": "lottery",
                    "code": "NEWER003",
                    "isPinned": 0,
                    "url": "https://mhyurl.cn/newer",
                    "createdAt": "2026-12-18T00:00:00.000Z",
                },
            ],
        },
    }
    api = PlanetApiClient()
    api.get_json = AsyncMock(return_value=payload)
    text = asyncio.run(query_invites(api))
    assert "邀请码互助 · 星光小站" in text
    assert "杏鲍菇转转乐 · 邀请抽奖" in text
    assert "即日起 ~ 12 月 25 日 10:00 · 社区共 5286 个" in text
    assert "邀请码：PINNED01（置顶）" in text
    assert text.index("PINNED01") < text.index("NEWER003")
    assert "OLDER002" not in text
    assert "活动页：https://act.mihoyo.com/planet/example" in text
    api.get_json.assert_awaited_once_with("invites", params={"limit": 40, "page": 1})

    api.get_json.reset_mock()
    filtered = asyncio.run(query_invites(api, "杏鲍菇"))
    assert api.get_json.await_args_list[1].kwargs["params"]["activity"] == "lottery"
    assert "获得" not in filtered or "活动页" in filtered
    assert "OLDER002" in filtered

    api.get_json.reset_mock()
    unknown = asyncio.run(query_invites(api, "不存在的活动"))
    assert "可选活动：杏鲍菇" in unknown
    api.get_json.assert_awaited_once()


def test_trade_queries_filter_active_rows_and_paginate():
    api = PlanetApiClient()
    api.get_json = AsyncMock(
        side_effect=[
            {
                "data": {
                    "items": [
                        {
                            "status": "active",
                            "item_name": "水稻",
                            "item_count": 10,
                            "star_code": "QVK4KWQ3",
                            "notes": "可全买",
                        },
                        {"status": "closed", "item_name": "已售物品"},
                    ],
                    "pagination": {"totalPages": 4, "total": "29"},
                }
            },
            {
                "data": {
                    "items": [
                        {
                            "status": "active",
                            "item_name": "小麦 水稻",
                            "item_count": 1,
                            "star_code": "A3ZIJYGI",
                            "description": "紫色优先",
                        }
                    ],
                    "pagination": {"totalPages": 1},
                }
            },
        ]
    )
    consigned = asyncio.run(query_consignment(api, "水稻"))
    assert consigned.startswith(
        "寄售 · 星光小站 · 水稻\n\n第 1 页 / 共 4 页 · 共 29 条"
    )
    assert "水稻 ×10 · 星空码 QVK4KWQ3\n备注：可全买" in consigned
    assert "已售物品" not in consigned
    assert "下一页：/寄售 第2页 水稻" in consigned
    wanted = asyncio.run(query_wanted(api, "第1页 水稻"))
    assert wanted.startswith("求购 · 星光小站 · 水稻")
    assert "小麦 水稻 ×1 · 星空码 A3ZIJYGI\n备注：紫色优先" in wanted
    assert "下一页" not in wanted


def test_trade_marks_miyoushe_contact_as_community_post():
    api = PlanetApiClient()
    api.get_json = AsyncMock(
        return_value={
            "data": {
                "items": [
                    {
                        "status": "active",
                        "item_name": "碎石",
                        "item_count": 1,
                        "contact_info": "https://www.miyoushe.com/sr/article/80366148",
                    },
                    {
                        "status": "active",
                        "item_name": "木板",
                        "item_count": 2,
                        "contact_info": "QQ 123456",
                    },
                ],
                "pagination": {"totalPages": 1},
            }
        }
    )
    text = asyncio.run(query_wanted(api))
    assert "联系：米游社帖子 https://www.miyoushe.com/sr/article/80366148" in text
    assert "联系：QQ 123456" in text


def test_invites_show_miyoushe_source_post_when_present():
    api = PlanetApiClient()
    api.get_json = AsyncMock(
        return_value={
            "success": True,
            "data": {
                "activities": [
                    {"key": "team_up", "label": "好星友就这么搭", "shortLabel": "组队"}
                ],
                "counts": {"team_up": 5},
                "items": [
                    {
                        "activity": "team_up",
                        "code": "M16E9250BT5TFRMN",
                        "isPinned": 0,
                        "url": "https://mhyurl.cn/example",
                        "sourcePostUrl": "https://www.miyoushe.com/planet/article/80258512",
                        "createdAt": "2026-12-18T12:16:31.893Z",
                    }
                ],
            },
        }
    )
    text = asyncio.run(query_invites(api))
    assert "米游社帖子：https://www.miyoushe.com/planet/article/80258512" in text


def test_trade_alias_rewrite_and_page_guard():
    api = PlanetApiClient()
    api.get_json = AsyncMock(
        side_effect=[
            {"data": {"items": [], "pagination": {"totalPages": 1}}},
            {"data": {"items": [{"status": "active", "item_name": "电脑"}]}},
        ]
    )
    text = asyncio.run(query_wanted(api, "计算机"))
    assert [
        call.kwargs["params"].get("search") for call in api.get_json.await_args_list
    ] == [
        "计算机",
        "电脑",
    ]
    assert "电脑" in text and "这页没有求购信息" not in text


def test_planet_share_extracts_codes_and_rejects_stale_links():
    api = PlanetApiClient()
    api.get_json = AsyncMock(
        return_value={
            "success": True,
            "data": {
                "items": [
                    {
                        "title": "FNYFPHWG",
                        "description": "禾夏 钓鱼场 欢迎参观",
                        "uploaderName": "种星人",
                        "viewCount": 31,
                    },
                    {
                        "title": "国风园林小星星",
                        "description": "RVRNFJ8Q 有山有水的园林造景",
                        "uploaderName": "",
                    },
                ],
                "pagination": {"page": 1, "limit": 8, "total": 12, "totalPages": 2},
            },
        }
    )
    text = asyncio.run(query_planet_share(api))
    assert text.startswith("星球分享 · 星光小站\n\n第 1 页 / 共 2 页 · 共 12 条")
    assert (
        "1. FNYFPHWG\n星空码 FNYFPHWG · 上传者 种星人 · 浏览 31\n描述：禾夏 钓鱼场 欢迎参观"
        in text
    )
    assert "2. 国风园林小星星\n星空码 RVRNFJ8Q\n描述：有山有水的园林造景" in text
    assert "/planet-share/" not in text
    assert "下一页：/星球分享 第2页" in text

    api.get_json.reset_mock()
    api.get_json.return_value = {
        "data": {"items": [{"title": "别的星球", "description": "随缘逛"}]}
    }
    filtered = asyncio.run(query_planet_share(api, "钓鱼场"))
    assert "没有找到相关的星球分享。" in filtered
    assert api.get_json.await_args.kwargs["params"] == {"limit": 48, "page": 1}
