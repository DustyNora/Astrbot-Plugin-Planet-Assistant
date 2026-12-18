import asyncio
import re
from unittest.mock import AsyncMock

import pytest
from planet_assistant_test_plugin import miyoushe
from planet_assistant_test_plugin.miyoushe import (
    MiyousheClient,
    _sign,
    query_miyoushe,
)


def _row(
    post_id=80366148,
    subject="收碎石",
    nickname="十点下线",
    forum="星空街市",
    reply_num=3,
):
    return {
        "post": {
            "post_id": post_id,
            "subject": subject,
            "content": '{"describe":"收碎石，可用各种木头换_(星谷米游姬-比心)\n98GB4D6X\n101803874"}',
            "created_at": 1797586776,
        },
        "forum": {"id": 950, "name": forum},
        "user": {"nickname": nickname},
        "stat": {"reply_num": reply_num, "view_num": 36, "like_num": 3},
    }


def test_sign_has_three_numeric_fields():
    value = _sign("post_id=80366148&read=1")
    assert len(value.split(",")) == 3
    stamp, nonce, digest = value.split(",")
    assert stamp.isdigit() and nonce.isdigit() and re.fullmatch(r"[0-9a-f]{32}", digest)


def test_search_formats_posts_and_contact_clues():
    client = miyoushe.MiyousheClient()
    client.search = AsyncMock(return_value=[_row()])
    text = asyncio.run(query_miyoushe(client, "收碎石"))
    assert text.startswith("米游社搜索 · 收碎石")
    assert "1. 收碎石（星空街市）" in text
    assert "十点下线" in text and "回复 3" in text
    assert "UID 101803874 · 星空码 98GB4D6X" in text
    assert "详情：/米游社 帖子 80366148" in text
    assert "来源：社区来源" in text
    client.search.assert_awaited_once_with("收碎石")


def test_detail_includes_replies_and_original_link():
    client = miyoushe.MiyousheClient()
    client.post = AsyncMock(return_value=_row())
    client.replies = AsyncMock(
        return_value=[
            {
                "reply": {"content": "碎石确实稀缺_(真珠 端庄)", "floor_id": 1},
                "user": {"nickname": "清风掠葳蕤"},
            }
        ]
    )
    text = asyncio.run(
        query_miyoushe(client, "https://www.miyoushe.com/sr/article/80366148")
    )
    assert text.startswith("米游社帖子 · 收碎石")
    assert "热门回复\n1. 清风掠葳蕤：碎石确实稀缺" in text
    assert "原文：https://www.miyoushe.com/planet/article/80366148" in text
    assert "来源：社区来源" in text
    client.post.assert_awaited_once_with("80366148")

    client.post.reset_mock()
    asyncio.run(query_miyoushe(client, "帖子 80366148"))
    client.post.assert_awaited_once_with("80366148")


def test_board_offers_older_page_by_last_post_id():
    client = miyoushe.MiyousheClient()
    rows = [_row(post_id=80000000 + index) for index in range(10)]
    client.board = AsyncMock(return_value=rows)
    text = asyncio.run(query_miyoushe(client, "街市"))
    assert text.startswith("米游社 · 街市板块")
    assert "1. " in text and "8. " in text
    assert "详情：/米游社 帖子 80000007" in text
    assert "80000008" not in text
    assert "更早的帖子：/米游社 街市 80000007" in text
    client.board.assert_awaited_once_with(950, cursor="")

    client.board.reset_mock()
    asyncio.run(query_miyoushe(client, "街市 80000007"))
    client.board.assert_awaited_once_with(950, cursor="80000007")
    assert "翻页格式" in asyncio.run(query_miyoushe(client, "街市 尾巴"))


def test_board_stops_paging_at_the_oldest_known_post():
    client = miyoushe.MiyousheClient()
    client.board = AsyncMock(return_value=[_row(post_id=80000003)])
    text = asyncio.run(query_miyoushe(client, "街市 80000003"))
    assert "1. 收碎石" in text and "更早的帖子" not in text


def test_usage_and_argument_errors_do_not_call_api():
    client = miyoushe.MiyousheClient()
    client.search = AsyncMock(side_effect=AssertionError)
    for query in ("", "帮助"):
        assert "/米游社 帖子 80366148" in asyncio.run(query_miyoushe(client, query))
    assert "请提供帖子编号或链接" in asyncio.run(query_miyoushe(client, "帖子"))
    assert "请填写搜索关键词" in asyncio.run(query_miyoushe(client, "搜索"))
    client.search.assert_not_awaited()


def test_signed_client_requests_use_app_headers():
    client = MiyousheClient()
    client._get_json = AsyncMock(
        return_value={"retcode": 0, "data": {"posts": [_row()]}}
    )
    rows = asyncio.run(client.search("收碎石"))
    assert rows and rows[0]["post"]["post_id"] == 80366148
    url = client._get_json.await_args.args[0]
    headers = client._get_json.await_args.kwargs["headers"]
    assert url.startswith("https://bbs-api.miyoushe.com/post/wapi/searchPosts?")
    assert "keyword=" in url
    assert headers["x-rpc-client_type"] == "5"
    assert headers["User-Agent"].startswith("miHoYoBBS/")
    assert len(headers["DS"].split(",")) == 3

    client._get_json = AsyncMock(return_value={"retcode": -1, "data": None})
    with pytest.raises(miyoushe.PlanetApiError):
        asyncio.run(client.post("80366148"))
