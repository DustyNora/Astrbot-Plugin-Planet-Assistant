import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from planet_assistant_test_plugin.api_client import (
    PlanetApiClient,
    PlanetApiError,
    PlanetHttpError,
)
from planet_assistant_test_plugin.official_market import (
    API_BASE,
    EVENT_URL,
    ORIGIN,
    MarketCookieInvalid,
    MarketLoginRequired,
    OfficialMarketClient,
    render_crop_board,
    render_own_prices,
    render_shop,
)


def test_cookie_is_passed_only_to_the_read_only_event_endpoint():
    async def verify():
        api = OfficialMarketClient()
        api._get_json = AsyncMock(return_value={"retcode": 0, "data": {"entries": []}})
        assert await api.crop_board("sid=example") == {"entries": []}
        api._get_json.assert_awaited_once_with(
            f"{API_BASE}/market/list",
            params={
                "game_biz": "hyg_cn",
                "lang": "zh-cn",
                "type": "Crop",
                "filter_item_id": 0,
            },
            headers={"Cookie": "sid=example", "Origin": ORIGIN, "Referer": EVENT_URL},
        )
        api._get_json.reset_mock()
        await api.shop_home('{"sid": "example"}')
        assert api._get_json.await_args.kwargs["headers"]["Cookie"] == "sid=example"
        api._get_json.reset_mock()
        for cookie in (
            "Cookie: sid=example",
            "sid=example\r\nX-Foo: bar",
            "https://example.test",
        ):
            with pytest.raises(MarketCookieInvalid):
                await api.shop_home(cookie)
        api._get_json.assert_not_awaited()

    asyncio.run(verify())


def test_transport_does_not_follow_redirects_or_share_session_cookie(monkeypatch):
    async def verify():
        market = OfficialMarketClient()
        community = PlanetApiClient()
        for client, status in ((market, 302), (community, 503)):
            session = MagicMock()
            session.get.return_value.__aenter__.return_value = SimpleNamespace(
                status=status
            )
            monkeypatch.setattr(client, "_get_session", lambda session=session: session)
            if client is market:
                with pytest.raises(PlanetHttpError, match="302"):
                    await market.shop_home("sid=example")
                assert session.get.call_args.args == (f"{API_BASE}/shop/home",)
                assert (
                    session.get.call_args.kwargs["headers"]["Cookie"] == "sid=example"
                )
            else:
                with pytest.raises(PlanetHttpError, match="503"):
                    await community.get_json("tickets")
                assert session.get.call_args.kwargs["headers"] is None
            session.get.assert_called_once()
            assert session.get.call_args.kwargs["allow_redirects"] is False

    asyncio.run(verify())


def test_official_market_errors_do_not_expose_upstream_details():
    async def verify():
        api = OfficialMarketClient()
        api._get_json = AsyncMock(
            side_effect=[
                {"retcode": -100, "message": "private detail"},
                PlanetHttpError(401),
                {"retcode": -999, "message": "private detail"},
                {"retcode": 0, "data": []},
            ]
        )
        for kind in (
            MarketLoginRequired,
            MarketLoginRequired,
            PlanetApiError,
            PlanetApiError,
        ):
            with pytest.raises(kind) as exc:
                await api.shop_home("sid=example")
            assert "private detail" not in str(exc.value)

    asyncio.run(verify())


def test_shop_and_own_prices_ignore_account_fields():
    data = {
        "player": {"uid": "a-private-uid", "name": "a-private-player"},
        "visit_code": {"code": "a-private-code"},
        "crops": [{"name": "辣椒", "price": 17}, {"name": "番茄", "price": 8}],
        "seeds": [{"name": "番茄种子"}, {"name": "番茄种子"}],
        "goods": [{"name": "木椅"}],
        "crop_countdown": {"refresh_end_time": "1767225600"},
        "crop_price_from_market_pool": True,
    }
    own = render_own_prices(data, "辣")
    assert "辣椒：收购价 17" in own and "番茄" not in own
    assert "不一定是你的角色报价" in own and "本轮结束：01-01 08:00" in own
    shop = render_shop(data, "番茄")
    assert shop.count("番茄种子") == 1 and "木椅" not in shop
    assert "商品\n暂无记录" in shop
    assert "a-private-" not in own + shop
    assert own.startswith("今日菜市\n") and shop.startswith("格连商店\n")
    assert "米哈游" not in own + shop


def test_board_aggregates_only_current_round_and_hides_publisher_fields():
    data = {
        "entries": [
            {
                "item": {"name": "辣椒", "price": price},
                "publisher": {"uid": "a-private-uid"},
                "visit_code": "a-private-code",
                "stale_period": stale,
            }
            for price, stale in [(18, False), (20, False), (99, True), (200, None)]
        ],
        "cur_refresh_end_time": "1767225600",
    }
    result = render_crop_board(data)
    assert "最高收购价 20" in result and "99" not in result and "200" not in result
    assert "仅统计本次查到的报价" in result and "a-private-" not in result
    assert "这轮没找到相关报价" in render_crop_board(data, "番茄")
    assert "这轮没找到相关报价" in render_crop_board({"entries": []})
    with pytest.raises(PlanetApiError):
        render_crop_board({})
