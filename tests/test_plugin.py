from __future__ import annotations

import asyncio
import importlib
import json
import sys
import types
from collections import Counter
from pathlib import Path
from unittest.mock import AsyncMock, patch

PLUGIN_DIR = Path(__file__).resolve().parents[1]


def load_plugin_module():
    """Import the plugin with minimal AstrBot API stubs for offline tests."""
    astrbot = types.ModuleType("astrbot")
    astrbot.__path__ = []
    astrbot.api = types.ModuleType("astrbot.api")
    astrbot.api.AstrBotConfig = dict
    astrbot.api.logger = types.SimpleNamespace(
        warning=lambda *a: None, error=lambda *a: None
    )
    event_module = types.ModuleType("astrbot.api.event")
    components_module = types.ModuleType("astrbot.api.message_components")

    class ActionRow:
        def __init__(self, *, buttons, action_timeout=0, fallback_text=""):
            self.buttons = buttons
            self.action_timeout = action_timeout
            self.fallback_text = fallback_text

    class Button:
        Style = types.SimpleNamespace(PRIMARY="primary", DEFAULT="default")

        class CallbackAction:
            def __init__(self, *, data):
                self.data = data

        class UrlAction:
            def __init__(self, *, url):
                self.url = url

        def __init__(self, *, id, label, action, style="default"):
            self.id = id
            self.label = label
            self.action = action
            self.style = style

    components_module.ActionRow = ActionRow
    components_module.Button = Button

    class _CommandFacade:
        def button_action(self, action_id):
            return lambda fn: fn

    class DummyFilter:
        class CustomFilter:
            pass

        def custom_filter(self, *_args, **_kwargs):
            return lambda fn: fn

        def button_action(self, action_id):
            return lambda fn: fn

    event_module.filter = DummyFilter()
    event_module.AstrMessageEvent = type("AstrMessageEvent", (), {})
    star_module = types.ModuleType("astrbot.api.star")

    class Star:
        def __init__(self, context=None):
            self.context = context

    star_module.Context = type("Context", (), {})
    star_module.Star = Star
    with patch.dict(
        sys.modules,
        {
            "astrbot": astrbot,
            "astrbot.api": astrbot.api,
            "astrbot.api.event": event_module,
            "astrbot.api.message_components": components_module,
            "astrbot.api.star": star_module,
        },
    ):
        imported = importlib.import_module("planet_assistant_test_plugin.main")
    sys.modules["astrbot.api.message_components"] = components_module
    return imported


class FakeResult:
    def __init__(self, text, image=False):
        self.text = text
        self.image = image
        self.use_markdown_ = None
        self.chain = []
        self.attachments = []
        self.use_t2i_ = None

    def __contains__(self, value):
        return value in self.text

    def startswith(self, prefix):
        return self.text.startswith(prefix)

    def splitlines(self):
        return self.text.splitlines()

    def use_markdown(self, value=True):
        self.use_markdown_ = value
        return self

    def message(self, text):
        self.text = text
        self.chain.append(types.SimpleNamespace(type="Plain", text=text))
        return self

    def url_image(self, url):
        self.chain.append(types.SimpleNamespace(type="Image", url=url))
        return self

    def file_image(self, path):
        self.attachments.append(Path(path))
        self.chain.append(types.SimpleNamespace(type="Image", path=path))
        return self

    def use_t2i(self, value):
        self.use_t2i_ = value
        return self


class FakeEvent:
    def __init__(
        self,
        message,
        *,
        admin=False,
        private=False,
        group_id=None,
        group=False,
    ):
        self.message_str = message
        self.extras = {}
        self.admin = admin
        self.private = private
        self.group_id = group_id
        self.group = group

    def is_admin(self):
        return self.admin

    def is_private_chat(self):
        return self.private

    def get_group_id(self):
        return self.group_id

    def get_platform_name(self):
        return "qq_official" if self.group else "aiocqhttp"

    def get_extra(self, key, default=None):
        return self.extras.get(key, default)

    def set_extra(self, key, value):
        self.extras[key] = value

    def plain_result(self, text):
        return FakeResult(text)

    def chain_result(self, chain):
        result = FakeResult("")
        result.chain = chain
        return result

    def make_result(self):
        return FakeResult("")

    def image_result(self, image):
        return FakeResult(image, image=True)


def test_reply_markdown_and_image_document_escape_content(tmp_path):
    from planet_assistant_test_plugin.rendering import (
        background_file,
        image_document,
        markdown_text,
    )

    markdown = markdown_text(
        "树胶\n分类：材料\n<script>alert(1)</script>\n\n任务\n1. 打开 *背包*"
    )
    assert "**分类：** 材料" in markdown
    assert "\\<script\\>" in markdown
    assert "**任务**" in markdown and "\\*背包\\*" in markdown
    image = tmp_path / "background.jpg"
    image.write_bytes(b"image")
    document = image_document("树胶", "树胶\n分类：材料", image)
    assert "<h1>树胶</h1>" in document
    assert document.count(">树胶<") == 2
    assert "data:image/jpeg;base64,aW1hZ2U=" in document
    assert "background-repeat:no-repeat" in document
    assert "background-size:cover" in document
    assert "Noto Sans CJK SC" in document
    assert "fonts.googleapis.com" not in document

    # Long help text should remain in a single, flexible column so CSS grid
    # cannot squeeze CJK text into a narrow strip beside a reserved gallery.
    long_help = "【游戏资料】\n" + "`/Planet 游戏资料 PTPL1204` 查询资料。" * 16
    help_card = image_document("帮助", long_help, image)
    assert 'class="portrait' in help_card
    assert (
        ".text-heavy .content{grid-template-columns:minmax(0,1fr);gap:0}" in help_card
    )
    assert ".copy{min-width:0;max-width:100%;overflow-wrap:anywhere}" in help_card
    assert '<aside class="gallery"' not in help_card

    copyable = markdown_text(
        "今日菜价 · 星光小站\n\n辣椒\n19 碎钱 · 星空码 TEST",
        include_copyable=True,
        copyable=True,
    )
    assert "**可复制**" in copyable and "`TEST`" in copyable
    assert "星空码** `TEST`" in copyable
    assert "_has_copyable_code" in (PLUGIN_DIR / "main.py").read_text(encoding="utf-8")
    assert background_file(tmp_path, {}, "攻略") is None
    assert background_file(tmp_path, {"攻略": "../../secret.jpg"}, "攻略") is None
    assert background_file(
        PLUGIN_DIR, {"攻略": "resources/backgrounds/guide.webp"}, "攻略"
    )
    # A remote https image is accepted as a background, while local paths still work.
    assert (
        background_file(PLUGIN_DIR, {"攻略": "https://cdn.example.com/bg.webp"}, "攻略")
        is None
    )
    card = image_document(
        "树胶",
        "树胶\n分类：材料",
        "data:image/webp;base64,aW1hZ2U=",
    )
    assert 'url("data:image/webp;base64,aW1hZ2U=")' in card
    assert 'url("javascript:alert(1)")' not in image_document(
        "树胶", "树胶", "not-a-url"
    )


def test_settings_schema_and_standalone_page_are_present():
    schema = json.loads((PLUGIN_DIR / "_conf_schema.json").read_text(encoding="utf-8"))
    metadata = (PLUGIN_DIR / "metadata.yaml").read_text(encoding="utf-8")
    assert "author: DustyNora" in metadata
    assert schema["enabled_group_ids"]["type"] == "list"
    assert schema["enabled_group_ids"]["default"] == []
    assert schema["reply_mode"]["default"] == "text"
    assert set(schema["reply_mode"]["options"]) == {
        "text",
        "image",
        "markdown",
        "hybrid",
    }
    assert 'value="hybrid"' in (PLUGIN_DIR / "views/settings/index.html").read_text(
        encoding="utf-8"
    )
    assert schema["reply_group_modes"]["default"] == {}
    assert schema["reply_command_modes"]["default"] == {}
    assert 'id="reply-overrides"' in (
        PLUGIN_DIR / "views/settings/index.html"
    ).read_text(encoding="utf-8")
    view_dir = PLUGIN_DIR / "views/settings"
    page = (view_dir / "index.html").read_text(encoding="utf-8")
    assert '<script type="module" src="./app.js">' in page
    assert 'id="live-refresh"' in page and 'id="live-minutes"' in page
    assert 'id="groups" class="group-state"' in page
    app = (view_dir / "app.js").read_text(encoding="utf-8")
    assert 'id="image-reference-mode"' in page
    assert (
        '"image_reference_mode": byId("image-reference-mode").value || "url"' in app
        or 'image_reference_mode: byId("image-reference-mode").value || "url"' in app
    )
    assert 'bridge.apiPost("settings"' in app
    assert 'bridge.apiPost("live-reference/refresh"' in app
    assert "reply_group_modes" in app and "reply_command_modes" in app
    assert "https://example.com/background.jpg" in app
    assert "https 图片网址" in app
    assert "https" in schema["scene_backgrounds"]["hint"]
    assert 'id="settings" role="tabpanel"' in page
    assert 'id="background-section" role="tabpanel"' in page
    assert "guideLibrary" not in app and "codexView" not in app
    assert all(
        path.startswith("resources/backgrounds/")
        for path in schema["scene_backgrounds"]["default"].values()
    )


def test_settings_api_persists_allowlist_and_output_options():
    class FakeConfig(dict):
        def save_config(self):
            self.saved = True

    async def verify():
        module = load_plugin_module()
        config = FakeConfig(official_market_cookie="sensitive-cookie-test")
        calls = {}

        class WebRequest:
            def __init__(self):
                self.payload = {}

            async def json(self, default=None):
                defaults = {
                    "enabled_group_ids": ["123456789"],
                    "reply_mode": "markdown",
                    "image_reference_mode": "base64",
                    "reply_group_modes": {"guides": "image"},
                    "reply_command_modes": {"作物": "text"},
                    "scene_backgrounds": {"攻略": ""},
                }
                for key, value in defaults.items():
                    self.payload.setdefault(key, value)
                return self.payload

        web = types.ModuleType("astrbot.api.web")
        web.request = WebRequest()
        web.json_response = lambda data: {"ok": data}
        web.error_response = lambda message, status_code=400: {
            "error": message,
            "status": status_code,
        }
        with patch.dict(sys.modules, {"astrbot.api.web": web}):

            def register(route, handler, methods, description):
                calls[route, tuple(methods)] = handler

            context = types.SimpleNamespace(register_web_api=register)
            plugin = module.PlanetAssistantPlugin(context, config)
            assert len(calls) == 5
            assert (f"/{module.PLUGIN_NAME}/settings", ("GET",)) in calls
            assert (f"/{module.PLUGIN_NAME}/settings", ("POST",)) in calls
            assert (f"/{module.PLUGIN_NAME}/backgrounds/<scene>", ("GET",)) in calls
            settings = await calls[(f"/{module.PLUGIN_NAME}/settings", ("GET",))]()
            payload = settings["ok"]
            assert "game_reference" not in payload
            assert payload["image_reference_mode"] == "url"
            assert set(payload) >= {"reply_options", "ai_models", "live_reference"}
            web.request.payload["reply_mode"] = "hybrid"
            saved = await calls[(f"/{module.PLUGIN_NAME}/settings", ("POST",))]()
            assert (f"/{module.PLUGIN_NAME}/codex", ("GET",)) not in calls
            assert (f"/{module.PLUGIN_NAME}/guide-media/<key>", ("GET",)) not in calls
            assert (f"/{module.PLUGIN_NAME}/live-reference", ("GET",)) in calls
            assert (f"/{module.PLUGIN_NAME}/live-reference/refresh", ("POST",)) in calls

        assert saved["ok"]["enabled_group_ids"] == ["123456789"]
        assert saved["ok"]["reply_mode"] == "hybrid"
        assert saved["ok"]["image_reference_mode"] == "base64"
        assert saved["ok"]["reply_group_modes"] == {"guides": "image"}
        assert saved["ok"]["reply_command_modes"] == {"作物": "text"}
        from planet_assistant_test_plugin.reply_modes import resolve_mode

        assert (
            resolve_mode("攻略", "text", plugin._reply_groups, plugin._reply_commands)
            == "image"
        )
        assert (
            resolve_mode(
                "作物", "markdown", plugin._reply_groups, plugin._reply_commands
            )
            == "text"
        )
        assert (
            resolve_mode(
                "菜谱", "markdown", plugin._reply_groups, plugin._reply_commands
            )
            == "markdown"
        )
        assert resolve_mode("未知", "text", {}, {}) == "text"
        assert saved["ok"]["live_reference_mode"] == "auto"
        assert saved["ok"]["live_reference_refresh_minutes"] == 60
        assert config.saved is True
        assert config["scene_backgrounds"]["攻略"] == ""
        assert config["enabled_group_ids"] == ["123456789"]
        assert config["reply_group_modes"] == {"guides": "image"}
        assert config["reply_command_modes"] == {"作物": "text"}
        assert config["official_market_cookie"] == "sensitive-cookie-test"
        assert "group_ids" not in config
        assert plugin._enabled_group_ids == {"123456789"}
        groups = {"123456789"}
        assert module.PlanetAssistantPlugin._group_allowed(
            FakeEvent("", group_id="123456789"), groups
        )
        assert not module.PlanetAssistantPlugin._group_allowed(
            FakeEvent("", group_id="999999999"), groups
        )
        assert module.PlanetAssistantPlugin._group_allowed(
            FakeEvent("", private=True), groups
        )

    asyncio.run(verify())


def test_live_refresh_configuration_failure_recovery_and_web_routes():
    class FakeConfig(dict):
        def save_config(self):
            self.saved = True

    async def verify():
        module = load_plugin_module()
        from planet_assistant_test_plugin import live_reference

        config = FakeConfig(
            live_reference_mode="manual", live_reference_refresh_minutes=17
        )
        routes = {}
        payload = {}

        async def json_payload(default=None):
            return payload

        web = types.ModuleType("astrbot.api.web")
        web.request = types.SimpleNamespace(json=json_payload)
        web.json_response = lambda data: {"ok": data}
        web.error_response = lambda message, status_code=400: {
            "error": message,
            "status": status_code,
        }
        with patch.dict(sys.modules, {"astrbot.api.web": web}):
            context = types.SimpleNamespace(
                register_web_api=lambda route, handler, methods, description: (
                    routes.__setitem__((route, tuple(methods)), handler)
                )
            )
            plugin = module.PlanetAssistantPlugin(context, config)
            plugin._live.codex.fetch = AsyncMock(
                return_value={key: [] for _, key in live_reference.CODEX_ENDPOINTS}
            )
            assert len(routes) == 5
            assert plugin._plugin_data["live_reference_refresh_minutes"] == 17
            await plugin.initialize()
            assert plugin._live._scheduler is None
            status_route = routes[f"/{module.PLUGIN_NAME}/live-reference", ("GET",)]
            refresh_route = routes[
                f"/{module.PLUGIN_NAME}/live-reference/refresh", ("POST",)
            ]
            assert not (await status_route())["ok"]["attempted_at"]

            sources = live_reference.SOURCES
            news = next(
                source for source in sources if source.name == "星布谷地官方公告"
            )
            row = {
                "name": "季节公告",
                "official": True,
                "online": True,
                "stale": False,
                "checkedAt": "2026-12-07T12:00:00+00:00",
                "date": "2026-12-07",
                "source": {
                    "site": news.name,
                    "url": "https://planet.hoyoverse.com/zh-cn/news?detail=1",
                },
                "topics": ["沐雪季"],
            }
            calls = 0
            started = asyncio.Event()
            gate = asyncio.Event()

            async def fetch():
                nonlocal calls
                calls += 1
                started.set()
                await gate.wait()
                return {
                    source: [row] if source == news else ValueError("离线")
                    for source in sources
                }

            plugin._live.client.fetch = fetch
            update = asyncio.create_task(refresh_route())
            await asyncio.wait_for(started.wait(), timeout=1)
            update2 = asyncio.create_task(plugin._live.refresh())
            await asyncio.sleep(0)
            gate.set()
            response, _ = await asyncio.gather(update, update2)
            assert calls == 1
            status = response["ok"]
            last_success = status["checked_at"]
            news_status = next(
                item for item in status["sources"] if item["name"] == news.name
            )
            home_status = next(
                item for item in status["sources"] if item["name"] == "星布谷地官网首页"
            )
            assert last_success and last_success == news_status["checked_at"]
            assert home_status["error"] == "离线"
            assert plugin._live.records()[0]["name"] == "季节公告"
            assert not plugin._live.records()[0]["stale"]

            async def reply(command):
                [result] = [
                    item async for item in plugin.on_planet_command(FakeEvent(command))
                ]
                return result.text

            for command in ("在线资料", "搜索", "游戏资料"):
                text = await reply(f"/Planet {command} 沐雪季")
                assert "季节公告" in text and row["source"]["url"] in text
                if command != "在线资料":
                    assert text.split("\n\n", 1)[1].startswith("季节公告\n")

            async def offline_fetch():
                return {source: ValueError("网络中断") for source in sources}

            plugin._live.client.fetch = offline_fetch
            status = (await refresh_route())["ok"]
            assert status["checked_at"] == last_success
            news_status = next(
                item for item in status["sources"] if item["name"] == news.name
            )
            assert news_status["checked_at"] == last_success
            assert news_status["error"] == "网络中断"
            assert "上次成功" in await reply("/Planet 在线资料 沐雪季")
            assert plugin._live.records()[0]["name"] == "季节公告"
            assert plugin._live.records()[0]["stale"]
            plugin._live.client.fetch = fetch
            recovered = (await refresh_route())["ok"]
            news_status = next(
                item for item in recovered["sources"] if item["name"] == news.name
            )
            assert not news_status["error"]
            assert not plugin._live.records()[0]["stale"]
            settings = await routes[(f"/{module.PLUGIN_NAME}/settings", ("GET",))]()
            assert settings["ok"]["live_reference"]["sources"]

            payload.update(
                live_reference_mode="auto", live_reference_refresh_minutes=31
            )
            saved = await routes[(f"/{module.PLUGIN_NAME}/settings", ("POST",))]()
            assert saved["ok"]["live_reference_refresh_minutes"] == 31
            assert config.saved and config["live_reference_mode"] == "auto"
            assert plugin._live._scheduler is not None
            payload["live_reference_refresh_minutes"] = 0
            invalid = await routes[(f"/{module.PLUGIN_NAME}/settings", ("POST",))]()
            assert invalid["status"] == 400
            await plugin.terminate()
            assert plugin._live.closed and plugin._live._scheduler is None
            assert plugin._live.client._session is None
            assert (await refresh_route())["status"] == 503

    asyncio.run(verify())


def test_live_sources_parse_bounded_official_feed():
    load_plugin_module()
    from planet_assistant_test_plugin import live_reference

    sources = live_reference.SOURCES
    parse_live_page = live_reference.parse_live_page
    refresh_minutes = live_reference.refresh_minutes
    assert refresh_minutes(1) == 1
    assert refresh_minutes("10080") == 10080
    assert refresh_minutes(True) is None
    assert refresh_minutes(1.5) is None
    assert refresh_minutes(10081) is None
    source = sources[1]
    page = json.dumps(
        {
            "retcode": 0,
            "data": {
                "list": [
                    {
                        "sTitle": "沐雪季活动公告",
                        "iInfoId": 167638,
                        "dtStartTime": "2026-12-04 12:00:00",
                    }
                ]
            },
        }
    )
    [row] = parse_live_page(source, page)
    assert row["official"] and row["online"]
    assert row["date"] == "2026-12-04"
    assert row["source"]["url"].endswith("/zh-cn/news/detail/167638")
    for bad in ("<html><h1>Access denied</h1></html>", "garbage"):
        try:
            parse_live_page(source, bad)
        except (ValueError, json.JSONDecodeError):
            pass
        else:
            raise AssertionError("无效来源响应必须拒绝")
    try:
        parse_live_page(sources[4], "<h1>Access denied</h1>")
    except ValueError:
        pass
    else:
        raise AssertionError("不能把拒绝访问页解析为可用资料")


def test_news_source_urls_use_canonical_detail_path():
    load_plugin_module()
    from planet_assistant_test_plugin import live_reference

    source = live_reference.SOURCES[1]
    payload = json.dumps(
        {
            "retcode": 0,
            "data": {
                "list": [
                    {
                        "sTitle": "沐雪季活动公告",
                        "iInfoId": 167638,
                        "dtStartTime": "2026-12-04 12:00:00",
                    }
                ]
            },
        }
    )
    [row] = live_reference.parse_live_page(source, payload)
    assert row["source"]["url"].endswith("/zh-cn/news/detail/167638")


def test_background_preview_returns_bridge_ready_image_url():
    async def verify():
        module = load_plugin_module()
        routes = {}

        def register(route, handler, methods, description):
            routes[route, tuple(methods)] = handler

        context = types.SimpleNamespace(register_web_api=register)
        plugin = module.PlanetAssistantPlugin(
            context, {"scene_backgrounds": {"攻略": ""}}
        )
        request = types.SimpleNamespace(query={})
        web = types.ModuleType("astrbot.api.web")
        web.request = request
        web.json_response = lambda payload: payload
        web.error_response = lambda message, status_code: {"status_code": status_code}
        with patch.dict(sys.modules, {"astrbot.api.web": web}):
            assert (f"/{module.PLUGIN_NAME}/settings", ("GET",)) in routes
            assert (f"/{module.PLUGIN_NAME}/settings", ("POST",)) in routes
            handler = routes[f"/{module.PLUGIN_NAME}/backgrounds/<scene>", ("GET",)]
            assert (await handler(scene="0"))["image_url"].startswith(
                "data:image/webp;base64,"
            )
            assert await handler(scene="4") == {"status_code": 404}
            request.query["path"] = "resources/backgrounds/guide.webp"
            preview = await handler(scene="4")
            assert set(preview) == {"image_url"}
            assert preview["image_url"].startswith("data:image/webp;base64,")
            assert plugin._scene_backgrounds["攻略"] == ""
            assert await handler(scene="-1") == {"status_code": 404}
            request.query["path"] = "../image.jpg"
            assert await handler(scene="4") == {"status_code": 404}

    asyncio.run(verify())


def test_hybrid_mode_combines_card_text_and_buttons_in_one_result():
    async def verify():
        module = load_plugin_module()
        plugin = module.PlanetAssistantPlugin(None, {"reply_mode": "hybrid"})
        event = FakeEvent("", group=True)
        plugin.html_render = AsyncMock(return_value="https://image.example/card.png")
        result = await plugin._reply(
            event,
            "辣椒\n19 碎钱 · 星空码 TEST",
            "菜价",
            records=({"name": "辣椒", "card": "fishing"},),
            button=module.ReplyButton("精确查询", "菜价 精确 辣椒"),
        )
        assert result.use_markdown_ is None
        assert result.text == "可复制\nTEST"
        assert "星空码" not in result.text
        assert len(result.chain) == 3
        assert result.chain[0].type == "Image"
        assert result.chain[1].type == "Plain"
        assert result.chain[2].__class__.__name__ == "ActionRow"
        assert "可复制" in result.text
        plugin.html_render.assert_awaited_once()

        event = FakeEvent("")
        plugin._reply_mode = "hybrid"
        plugin.html_render = AsyncMock(return_value="https://image.example/card.png")
        result = await plugin._reply(event, "星屿\n一、二、三", "图鉴")
        assert [part.type for part in result.chain] == ["Image"]
        assert result.chain[0].url == "https://image.example/card.png"
        assert result.text == ""
        plugin.html_render.assert_awaited_once()

        result = await plugin._reply(event, "兑换\n兑换码：TEST", "兑换码")
        assert [part.type for part in result.chain] == ["Image", "Plain"]
        assert result.text == "可复制\nTEST"

        # If image rendering fails in hybrid mode, do not fall through to a
        # QQ Markdown payload that an adapter may display as literal source.
        plugin.html_render.side_effect = RuntimeError("render failed")
        fallback = await plugin._reply(
            FakeEvent("", group=True), "帮助\n/图鉴 树胶", "帮助"
        )
        assert fallback.use_markdown_ is None
        assert fallback.text == "帮助\n/图鉴 树胶"
        assert all(part.type != "Image" for part in fallback.chain)

    asyncio.run(verify())


def test_market_hybrid_card_uses_first_matched_item_icon_as_cover():
    async def verify():
        module = load_plugin_module()
        plugin = module.PlanetAssistantPlugin(None, {"reply_mode": "hybrid"})
        item = "小卖部冰柜"
        row = {"name": item}
        icon = plugin._record_icon(row)
        assert icon is not None and icon.is_file()
        plugin.html_render = AsyncMock(return_value="image://market-card")
        result = await plugin._reply(
            FakeEvent(""),
            f"格连商店 · 星光小站\n{item} ×1 · 未填报价 · 星空码 TEST",
            "格连商店",
            records=[row],
        )
        assert [part.type for part in result.chain] == ["Image", "Plain"]
        assert result.text == "可复制\nTEST"
        document = plugin.html_render.await_args.args[0]
        assert 'class="cover icon-cover"' in document
        assert 'class="item-icon"' not in document
        assert "data:image/webp;base64," in document

    asyncio.run(verify())


def test_reply_modes_apply_markdown_and_image_with_fallback():
    async def verify():
        module = load_plugin_module()
        plugin = module.PlanetAssistantPlugin(None, {"reply_mode": "markdown"})
        event = FakeEvent("", group=True)
        result = await plugin._reply(event, "树胶\n分类：材料", "图鉴")
        assert result.use_markdown_ is True
        assert "**分类：** 材料" in result.text
        unformatted = await plugin._reply(FakeEvent(""), "分类：材料", "图鉴")
        assert unformatted.use_markdown_ is None
        assert unformatted.text == "分类：材料"
        plugin._reply_mode = "image"
        plugin.html_render = AsyncMock(return_value="https://image.example/result.png")
        result = await plugin._reply(event, "树胶\n分类：材料", "图鉴")
        assert result.image and result.text == "https://image.example/result.png"
        options = plugin.html_render.await_args.kwargs["options"]
        assert options["type"] == "png"
        assert options["scale"] == "css"
        assert "device_scale_factor_level" not in options
        assert options["viewport_width"] >= 1000
        plugin.html_render.side_effect = RuntimeError("render failed")
        result = await plugin._reply(event, "树胶", "图鉴")
        assert not result.image and result.text == "树胶"

    asyncio.run(verify())


def test_chat_image_render_includes_item_icon_gallery_for_text_and_image_modes():
    async def verify():
        module = load_plugin_module()
        resources = module.PLUGIN_ROOT / "resources"
        manifest = module.load_icon_manifest(resources)
        item_name = next(
            name for name in manifest if (resources / "img" / manifest[name]).is_file()
        )
        gift_name = next(
            name
            for name in manifest
            if name != item_name and (resources / "img" / manifest[name]).is_file()
        )
        plugin = module.PlanetAssistantPlugin(None, {"reply_mode": "image"})
        row = {"name": "云果", "likes": [{"name": gift_name}]}
        images = plugin._related_record_images(row)
        assert images and images[0][0] == "云果"
        assert gift_name in {name for name, _ in images}
        document = module.image_document(
            "云果", "云果\n最喜欢的礼物：礼物", None, pictures=images
        )
        assert 'class="item-icon"' in document
        assert gift_name in document
        assert "data:image/webp;base64," in document

        plugin.html_render = AsyncMock(return_value="image://rendered-card")
        event = FakeEvent("")
        result = await plugin._reply(
            event, "云果\n最喜欢的礼物：礼物", "友邻", records=[row]
        )
        assert result.image and result.text == "image://rendered-card"
        pictures = plugin.html_render.await_args.args[0]
        assert gift_name in pictures

        plugin._reply_mode = "text"
        result = await plugin._reply(
            FakeEvent(""), "云果\n最喜欢的礼物：礼物", "友邻", records=[row]
        )
        assert result.attachments
        assert any(path.name == manifest[gift_name] for path in result.attachments)

    asyncio.run(verify())


def test_group_allowlist_is_per_group_and_does_not_block_private_chat():
    module = load_plugin_module()
    allowed = {"12345"}
    assert module.PlanetAssistantPlugin._group_allowed(
        FakeEvent("/Planet 图鉴", group_id="12345", group=True), allowed
    )
    assert not module.PlanetAssistantPlugin._group_allowed(
        FakeEvent("/Planet 图鉴", group_id="99999", group=True), allowed
    )
    assert module.PlanetAssistantPlugin._group_allowed(
        FakeEvent("/Planet 图鉴", group_id="99999", private=True), allowed
    )
    assert not module.PlanetAssistantPlugin._group_allowed(
        FakeEvent("/Planet 图鉴"), allowed
    )
    assert not module.PlanetAssistantPlugin._group_allowed(
        FakeEvent("/Planet 图鉴", group=True), allowed
    )
    assert module.PlanetAssistantPlugin._group_allowed(FakeEvent("/Planet 图鉴"), set())
    assert module.PlanetAssistantPlugin._group_allowed(
        FakeEvent("/Planet 图鉴", private=True), allowed
    )


def test_background_urls_are_validated_saved_and_previewed():
    async def verify():
        module = load_plugin_module()
        from planet_assistant_test_plugin import backgrounds, rendering

        good = "https://cdn.example.com/art/bg.webp"
        assert rendering.background_url(good) == good
        assert rendering.background_url(f"  {good}  ") == good
        for bad in (
            "http://cdn.example.com/bg.webp",
            "https://localhost/bg.webp",
            "https://127.0.0.1/bg.webp",
            "https://user:pass@cdn.example.com/bg.webp",
            "https://cdn.example.com/" + "a" * 600,
            "javascript:alert(1)",
            "resources/backgrounds/guide.webp",
        ):
            assert rendering.background_url(bad) == ""
        # A URL must never be treated as a local plugin path.
        assert (
            module.background_file(module.PLUGIN_ROOT, {"攻略": good}, "攻略") is None
        )

        backgrounds.clear_background_cache()
        backgrounds._remember(good, "data:image/webp;base64,AAAA")
        assert backgrounds._cached(good) == "data:image/webp;base64,AAAA"

        class FakeConfig(dict):
            def save_config(self):
                self.saved = True

        config = FakeConfig(scene_backgrounds={})
        plugin = module.PlanetAssistantPlugin(None, config)
        web = types.ModuleType("astrbot.api.web")
        web.json_response = lambda data: {"ok": data}
        web.error_response = lambda message, status_code=400: {
            "error": message,
            "status": status_code,
        }
        response = None
        with patch.dict(sys.modules, {"astrbot.api.web": web}):
            plugin._reply_mode = "text"
            for payload, error in (
                ({"scene_backgrounds": {"攻略": good}}, None),
                (
                    {"scene_backgrounds": {"攻略": "http://cdn.example.com/bg.webp"}},
                    "背景链接需为可公开访问的 https 图片地址",
                ),
            ):
                request = types.SimpleNamespace(
                    json=AsyncMock(
                        return_value={"scene_backgrounds": payload["scene_backgrounds"]}
                    )
                )
                web.request = request
                response = await plugin._save_settings()
                if error:
                    assert response["error"] == error
                else:
                    assert response["ok"]["scene_backgrounds"]["攻略"] == good
        assert config["scene_backgrounds"]["攻略"] == good

        with (
            patch.object(
                module,
                "resolve_background_url",
                AsyncMock(return_value="data:image/webp;base64,QkJC"),
            ),
            patch.object(
                backgrounds,
                "resolve_background_url",
                AsyncMock(return_value="data:image/webp;base64,QkJC"),
            ),
        ):
            web.request = types.SimpleNamespace(query={"path": good})
            with patch.dict(sys.modules, {"astrbot.api.web": web}):
                preview = await plugin._get_background(scene="4")
            assert preview["ok"] == {"image_url": "data:image/webp;base64,QkJC"}
            data = await backgrounds.scene_background(
                module.PLUGIN_ROOT, {"攻略": good}, "攻略"
            )
            assert data == "data:image/webp;base64,QkJC"

        with (
            patch.object(module, "resolve_background_url", AsyncMock(return_value="")),
            patch.object(
                backgrounds, "resolve_background_url", AsyncMock(return_value="")
            ),
        ):
            data = await backgrounds.scene_background(
                module.PLUGIN_ROOT, {"攻略": good}, "攻略"
            )
            # A dead remote link falls back to the recommended bundled background.
            assert data.startswith("data:image/webp;base64,")
            web.request = types.SimpleNamespace(query={"path": good})
            with patch.dict(sys.modules, {"astrbot.api.web": web}):
                assert (await plugin._get_background(scene="4"))["status"] == 404

    asyncio.run(verify())


def test_help_is_specific_to_available_features():
    module = load_plugin_module()
    plugin = module.PlanetAssistantPlugin(None)
    help_text = plugin._help_text(FakeEvent("/Planet 帮助"))
    for text in (
        "图鉴与生活",
        "探索与攻略",
        "兑换码与活动",
        "菜市与 AI",
        "星谷社区（只读）",
        "/组队",
        "/邀请码",
        "/寄售",
        "/图鉴 树胶",
        "/菜谱 清炖草鱼汤",
        "/友邻 云果",
        "/花卉 白冰凌花",
        "/列表 鱼类",
        "/兑换码",
        "/pp 草鱼能替代海鱼做菜吗？",
        "/Planet 帮助",
    ):
        assert text in help_text
    assert "/p " not in help_text


def test_help_lists_every_supported_command_and_renders_all_sections():
    from planet_assistant_test_plugin.rendering import HELP_SECTIONS, image_document

    module = load_plugin_module()
    plugin = module.PlanetAssistantPlugin(None)
    help_text = plugin._help_text(FakeEvent("/帮助"))
    for command in set(module.DIRECT_ACTIONS.values()):
        assert f"/{command}" in help_text, command
    for section in HELP_SECTIONS:
        assert section in help_text
    card = image_document(plugin._output_title(help_text, "帮助"), help_text, None)
    for section in HELP_SECTIONS:
        assert f'<h2 class="section-title">{section}</h2>' in card

    async def verify():
        plugin.html_render = AsyncMock(return_value="image://help-card")
        plugin._reply_mode = "image"
        result = await plugin._reply(FakeEvent("/帮助"), help_text, "帮助")
        assert result.image
        document = plugin.html_render.await_args.args[0]
        # The heading is printed once as the card title, not repeated in the body.
        assert document.count("星布谷地助手 · 常用指令") == 1
        assert '<h2 class="section-title">星谷社区（只读）</h2>' in document

    asyncio.run(verify())


def test_parse_command_prefix_aliases_are_exclusive():
    module = load_plugin_module()
    slash = ("Planet", "planet", "PLANET", "星布", "星布谷地", "杏鲍菇")
    for alias in slash:
        assert module._parse_command(f"/{alias} 图鉴 树胶") == "图鉴 树胶"
        assert module._parse_command(f"/{alias}图鉴 树胶") == "图鉴 树胶"
        assert module._parse_command(f"/{alias}") == ""
    for alias in ("星布", "星布谷地", "杏鲍菇"):
        for message in (f"#{alias} 图鉴 树胶", f"#{alias}图鉴 树胶", f"#{alias}"):
            assert module._parse_command(message) is None
        assert module._parse_command(f"/{alias} 图鉴 树胶") == "图鉴 树胶"
    for message in (
        "/planetbot 图鉴 树胶",
        "/ppp 图鉴 树胶",
        "//p图鉴 树胶",
        "/#星布图鉴 树胶",
        "#/星布图鉴 树胶",
        "讨论 /Planet 图鉴",
        "/ai 草鱼",
        "/AI草鱼",
        "/ai",
        "/p 图鉴 树胶",
        "/p图鉴树胶",
    ):
        assert module._parse_command(message) is None
    for prefix in ("/pp", "/PP", "/sou", "/智搜"):
        assert module._parse_command(prefix + " 草鱼能做什么") == "ai搜 草鱼能做什么"
        assert module._parse_command(prefix + "草鱼") == "ai搜 草鱼"
    assert module._parse_command("/pp 图鉴 树胶") == "ai搜 图鉴 树胶"
    assert module._parse_command("/pp") == "ai搜"
    assert module._parse_command("/Planet AI搜 草鱼") == "AI搜 草鱼"
    assert module._parse_command("/Planet 图鉴 树胶") == "图鉴 树胶"
    assert module._parse_command("/图鉴 树胶") == "图鉴 树胶"
    assert module._parse_command("/图鉴树胶") == "图鉴 树胶"
    assert module._parse_command("/菜谱清炖草鱼汤") == "菜谱 清炖草鱼汤"
    assert module._parse_command("/兑换码") == "兑换码"
    assert module._parse_command("/列表 鱼类") == "列表 鱼类"
    assert module._parse_command("/Planet列表 鱼类") == "列表 鱼类"
    assert module._parse_command("/花卉杂交奶桃冰凌花") == "杂交 奶桃冰凌花"


def test_bundled_dataset_queries():
    module = load_plugin_module()
    plugin = module.PlanetAssistantPlugin(None)
    for key, query in (
        ("图鉴", "树胶"),
        ("物品", "树胶"),
        ("菜谱", "清炖草鱼汤"),
        ("友邻", "云果"),
        ("星屿", "竹叶之屿"),
        ("花卉", "白冰凌花"),
        ("生物", "樱鳟"),
        ("作物", "番茄"),
        ("星海", "竹夜之屿"),
    ):
        dataset = plugin._find_dataset(key)
        assert dataset is not None, key
        assert plugin._search(dataset[2], query), (key, query)


def test_client_recipes_are_named_and_version_scoped():
    module = load_plugin_module()
    plugin = module.PlanetAssistantPlugin(None)
    client = json.loads(
        (PLUGIN_DIR / "resources/data/client-recipes.json").read_text(encoding="utf-8")
    )
    assert client["revision"] == 1774107
    assert client["platform"] == "StandaloneWindows64"
    assert len(client["recipes"]) == 154
    named = [row for row in client["recipes"] if row.get("name")]
    assert len({row["name"] for row in named}) == 153
    assert Counter(row["quality"] for row in named) == {"B": 60, "A": 63, "S": 30}
    assert [row["recipeId"] for row in client["recipes"] if not row.get("name")] == [
        2140101
    ]
    raw_salad = next(row for row in named if row["recipeId"] == 2110033)
    assert [row["rule"] for row in raw_salad["materials"]] == [
        "食材_水果",
        "食材_黄瓜",
        "食材_胡萝卜",
    ]
    recipes, uses = plugin._cooking_data()
    tea = next(row for row in recipes if row["name"] == "甜饼果茶")
    assert [slot["names"] for slot in tea["ingredients"]] == [["小麦"], ["水果类"]]
    salad = next(row for row in recipes if row["name"] == "果蔬沙拉")
    assert [slot["names"] for slot in salad["ingredients"]] == [
        ["黄色水果"],
        ["绿色水果"],
        ["红色水果"],
    ]
    assert {row["recipeId"] for row in recipes if row.get("recipeId")} == {
        row["recipeId"] for row in named
    }
    by_name = {row["name"]: row for row in recipes}
    assert by_name["新春饺子"]["recipeId"] == 2110070
    assert by_name["新春饺子"]["cooker"] == "煮锅"
    assert "新春饺子" in uses["草鱼"]["鱼类"]
    assert by_name["阳光菠菠蛋糕"]["aliases"] == ["阳光波波蛋糕"]
    assert by_name["家常什锦砂锅"]["ingredients"][0]["quality"] == "B"
    assert by_name["珍稀什锦砂锅"]["ingredients"][0]["quality"] == "A"


def test_fish_dataset_counts_and_filters():
    module = load_plugin_module()
    plugin = module.PlanetAssistantPlugin(None)
    fish = plugin._find_dataset("鱼类")
    assert fish is not None and len(fish[2]) == 139
    assert Counter(row["creatureType"] for row in fish[2]) == {"河鱼": 72, "海鱼": 67}
    assert Counter(row["quality"] for row in fish[2]) == {
        "白色": 30,
        "紫色": 68,
        "金色": 41,
    }
    hits = plugin._search(fish[2], "红钻吸鳅", limit=1)
    assert hits and hits[0]["weather"] == "雨天"
    by_habitat = plugin._search(fish[2], "高地 湖泊 雨天 夜晚", limit=139)
    assert hits[0] in by_habitat


def test_community_reference_snapshot_has_traceable_entries():
    data = json.loads(
        (PLUGIN_DIR / "resources/data/community-reference.json").read_text(
            encoding="utf-8"
        )
    )
    assert data["schemaVersion"] == 1
    rows = data["items"]
    assert len(rows) == len({row["name"] for row in rows}) == 36
    for row in rows:
        source = row["source"]
        assert source["scope"]
        if source["url"].startswith("https://planettender.com/zh/"):
            assert "测试期" in source["scope"]
            assert "#" in source["url"]
        else:
            assert source["url"].startswith("https://petitplanet101.com/zh-cn/guides/")


def test_community_reference_commands_query_offline():
    async def verify():
        module = load_plugin_module()
        plugin = module.PlanetAssistantPlugin(None)
        with (
            patch.object(module, "PlanetApiClient", side_effect=AssertionError),
            patch.object(plugin._api, "_get_session", side_effect=AssertionError),
            patch.object(plugin._market, "_get_session", side_effect=AssertionError),
        ):
            for message, expected in (
                ("/Planet 站点资料 精确 Tomato", ("番茄", "收获等级", "测试期记录")),
                (
                    "/Planet 站点资料 甜瓜珍色花茶",
                    ("甜瓜 ×2", "烹饪等级：6级", "社区来源"),
                ),
                (
                    "/Planet 站点资料 稻草人",
                    ("查看田地", "社区来源", "终测玩家经验"),
                ),
                ("/Planet 列表 站点资料", ("站点离线资料", "第 1 / 2 页", "卷心菜")),
                ("/Planet 站点资料 精确 稻草人", ("没找到",)),
            ):
                event = FakeEvent(message)
                [result] = [reply async for reply in plugin.on_planet_command(event)]
                assert all(text in result.text for text in expected), result.text
                assert "AstrBot" not in result.text
            [page_two] = [
                reply
                async for reply in plugin.on_planet_command(
                    FakeEvent("/Planet 列表 站点资料 第2页")
                )
            ]
            assert "第 2 / 2 页 · 共 36 项" in page_two.text
            assert "首发平台" in page_two.text
            assert "卷心菜" not in page_two.text
            assert not any(full for _, full in plugin._datasets)

    asyncio.run(verify())


def test_crossbreed_data_and_alias_search():
    module = load_plugin_module()
    plugin = module.PlanetAssistantPlugin(None)
    flowers = plugin._dataset("flowers.json", full=True)
    rules = module._records(flowers, "crossbreed")
    assert rules
    assert plugin._search(rules, "奶桃冰凌花")


def test_commands_list_and_starsea_dispatch():
    async def verify():
        module = load_plugin_module()
        plugin = module.PlanetAssistantPlugin(None)
        for message, expected in (
            ("/Planet 列表 菜谱", "和煦花果茶"),
            ("/Planet 列表 星屿", "禾夏H83区"),
            ("/Planet 星海 竹夜之屿", "竹夜之屿\n"),
            ("/Planet 菜谱 随机", "随机推荐 · 以游戏内当前资料为准。"),
            ("/Planet 杂交", "试试 /Planet 杂交 奶桃冰凌花。"),
        ):
            results = [r async for r in plugin.on_planet_command(FakeEvent(message))]
            assert len(results) == 1 and expected in results[0]
            if message == "/Planet 菜谱 随机":
                assert "厨具：" in results[0].text
                assert "食材" in results[0].text
                assert "来源：" in results[0].text

    asyncio.run(verify())


def test_slash_commands_work_with_and_without_host_wake_prefix_stripping():
    async def verify():
        module = load_plugin_module()
        plugin = module.PlanetAssistantPlugin(None)
        handler_filter = module._PlanetCommandFilter()
        for alias in (
            "Planet",
            "星布",
            "星布谷地",
            "杏鲍菇",
        ):
            original = f"/{alias} 图鉴 树胶"
            for message in (original, original[1:]):
                event = FakeEvent(message)
                event.message_obj = types.SimpleNamespace(message_str=original)
                assert handler_filter.filter(event, {})
                replies = [r async for r in plugin.on_planet_command(event)]
                assert len(replies) == 1 and "树胶\n" in replies[0]
                assert event.message_str == message
            event = FakeEvent(original[1:], private=True)
            event.message_obj = types.SimpleNamespace(message_str=event.message_str)
            assert not handler_filter.filter(event, {})
            assert not [r async for r in plugin.on_planet_command(event)]
        invalid = FakeEvent("/p图鉴 树胶")
        for raw in ("//p图鉴 树胶", "/#星布图鉴 树胶", "#/星布图鉴 树胶"):
            invalid.message_obj = types.SimpleNamespace(message_str=raw)
            assert not handler_filter.filter(invalid, {})
        empty = FakeEvent("星布谷地")
        empty.message_obj = types.SimpleNamespace(message_str="/星布谷地")
        assert handler_filter.filter(empty, {})
        [result] = [r async for r in plugin.on_planet_command(empty)]
        assert "/图鉴 树胶" in result.text

    asyncio.run(verify())


def test_online_read_only_dispatch_error_and_shutdown():
    async def verify():
        module = load_plugin_module()
        plugin = module.PlanetAssistantPlugin(None)
        plugin._api.get_json = AsyncMock(
            side_effect=module.PlanetApiError("test network error")
        )
        plugin._api.close = AsyncMock()
        denied = [
            r
            async for r in plugin.on_planet_command(
                FakeEvent("/Planet 排行 提交 樱鳟 50")
            )
        ]
        assert "不能发布" in denied[0]
        plugin._api.get_json.assert_not_awaited()
        results = [
            r async for r in plugin.on_planet_command(FakeEvent("/Planet 排行 樱鳟"))
        ]
        assert "暂时无法访问" in results[0]
        plugin._api.get_json.assert_awaited_once_with("rankings/top")
        await plugin.terminate()
        plugin._api.close.assert_awaited_once()

    asyncio.run(verify())


def test_official_commands_require_opt_in_and_admin_private_chat():
    async def verify():
        module = load_plugin_module()
        config = {"official_market_enabled": True}
        plugin = module.PlanetAssistantPlugin(None, config)
        plugin._market.shop_home = AsyncMock(return_value={"seeds": [], "goods": []})
        plugin._market.crop_board = AsyncMock(return_value={"entries": []})
        plugin._market.close = AsyncMock()

        async def run(plugin, message="/Planet 官方商店", *, admin=True, private=True):
            event = FakeEvent(message, admin=admin, private=private)
            [result] = [reply async for reply in plugin.on_planet_command(event)]
            return result

        disabled = module.PlanetAssistantPlugin(None)
        assert "未启用" in await run(disabled)
        missing = await run(plugin)
        assert "未在插件设置中配置登录凭据" in missing
        assert "official_market_cookie" not in missing
        plugin._market.shop_home.assert_not_awaited()
        config["official_market_cookie"] = "sid=example"
        assert "由管理员查询" in await run(plugin, admin=False)
        plugin._market.shop_home.assert_not_awaited()
        plugin._market.crop_board.assert_not_awaited()
        assert "格连商店" in await run(plugin, private=False)
        assert "菜市看板" in await run(plugin, "/Planet 好星友市集", private=False)
        plugin._market.shop_home.assert_awaited_once_with("sid=example")
        plugin._market.crop_board.assert_awaited_once_with("sid=example")
        plugin._market.shop_home.side_effect = module.MarketLoginRequired()
        assert "已过期" in await run(plugin, "/Planet 官方菜价")
        await plugin.terminate()
        plugin._market.close.assert_awaited_once()

    asyncio.run(verify())


def test_render_and_list_output():
    module = load_plugin_module()
    plugin = module.PlanetAssistantPlugin(None)
    rows = plugin._search(plugin._find_dataset("物品")[2], "树胶")
    assert [row["name"] for row in rows] == ["树胶"]
    rendered = plugin._render_records("树胶", rows)
    assert rendered.startswith("树胶\n")
    assert "分类：材料" in rendered
    assert "获取方式：推荐：打开星屿上的旅行惊喜箱可能获得" in rendered
    for internal in ("category", "source_id", "quality_level", "details", "xinggu"):
        assert internal not in rendered
    assert "物品图鉴" in plugin._list_text("物品图鉴", plugin._find_dataset("物品")[2])


def test_catalog_search_renders_usage_and_indexes_it():
    module = load_plugin_module()
    plugin = module.PlanetAssistantPlugin(None, {})
    catalog = plugin._find_dataset("图鉴")[2]

    glue = plugin._search(catalog, "树胶", limit=1)
    assert glue and glue[0]["name"] == "树胶"
    glue_text = plugin._render_records("树胶", glue)
    assert "用途：" in glue_text
    assert "制作肥料" in glue_text

    corn = plugin._search(catalog, "玉米", exact=True)
    corn_text = plugin._render_records("玉米", corn)
    assert "可作「谷物类」食材" in corn_text
    assert "满满大烩菜" not in corn_text
    rare_corn = plugin._search(catalog, "奇异玉米", exact=True)
    assert "可用于料理：满满大烩菜" in plugin._render_records("奇异玉米", rare_corn)

    usage_hits = plugin._search(catalog, "制作肥料")
    assert any(row["name"] == "树胶" for row in usage_hits)

    fish = plugin._search(catalog, "草鱼", limit=1)
    fish_text = plugin._render_records("草鱼", fish)
    # The bundled community snapshot states this direct cooking use explicitly.
    assert "制作清炖草鱼汤" in fish_text


def test_recipe_categories_keep_the_original_labels_and_show_optional_examples():
    async def verify():
        module = load_plugin_module()
        plugin = module.PlanetAssistantPlugin(None)

        async def reply(message):
            [result] = [r async for r in plugin.on_planet_command(FakeEvent(message))]
            return result.text

        fish = await reply("/Planet 菜谱 精确 时鱼汤")
        assert "食材：鱼类（B；例如：草鱼" in fish and "×2" in fish
        assert "食材说明：淡水鱼、海鱼" in fish
        fruit = await reply("/Planet 菜谱 精确 馥郁瓜果茶")
        assert "食材：水果类（B；例如：" in fruit and "甜瓜" in fruit and "×2" in fruit
        tea = await reply("/Planet 菜谱 精确 和煦花果茶")
        assert "食材：水果类 或 鲜花（B；水果类例如：" in tea
        assert " ＋ 鲜花（B；例如：" in tea
        snapshot = await reply("/Planet 菜谱 精确 清炖草鱼汤")
        assert "食材：鱼类（普通；可选：草鱼 或 青鱼 或 任意河鱼）" in snapshot
        shrimp = await reply("/Planet 菜谱 精确 水果烤虾拼盘")
        assert "注意与龙虾不是同一类食材" in shrimp

        catalog_fish = await reply("/Planet 图鉴 精确 草鱼")
        assert "可作「鱼类」食材：时鱼汤" in catalog_fish
        catalog_fruit = await reply("/Planet 搜索 精确 菠萝")
        assert "可作「水果类」食材" in catalog_fruit
        assert "用途：" in await reply("/Planet 图鉴 淡水鱼")
        assert "用途：" not in await reply("/Planet 图鉴 精确 牧流云霞布帷幔")

    asyncio.run(verify())


def test_recipe_examples_and_catalog_uses_respect_slot_quality_and_food_tags():
    module = load_plugin_module()
    plugin = module.PlanetAssistantPlugin(None)
    recipes, uses = plugin._cooking_data()
    slots = {row["name"]: row["ingredients"] for row in recipes}
    assert slots["果香鱼壶"][1]["examples"]["鱼类"][0] == "三色锦鲤"
    assert "果香鱼壶" in uses["三色锦鲤"]["鱼类"]
    assert "果香鱼壶" not in uses["草鱼"]["鱼类"]
    assert "果香鱼壶" not in uses["金鳟"]["鱼类"]
    assert "梦幻鱼鲜寿司" in uses["金鳟"]["鱼类"]
    assert "梦幻鱼鲜寿司" not in uses["三色锦鲤"]["鱼类"]
    assert "斑腰单孔鲀" not in uses  # The food tag says 毒性, not 淡水鱼.
    assert "虾类" not in uses["波纹龙虾"]
    assert "海鱼" not in uses["草鱼"]
    assert "淡水鱼" not in uses["小黄鱼"]

    # The public slot has no grade, but the same slot in the export requires purple.
    assert slots["潮汐优格"][0]["quality"] == "A"
    assert "潮汐优格" in uses["奇异菠萝"]["水果类"]
    assert "潮汐优格" not in uses["菠萝"]["水果类"]
    assert "潮汐优格" not in uses["梦幻果王菠萝"]["水果类"]
    assert "果蔬沙拉" in uses["菠萝"]["黄色水果"]
    assert "果蔬沙拉" in uses["甜瓜"]["绿色水果"]
    assert "果蔬沙拉" in uses["草莓"]["红色水果"]
    for food in ("黄瓜", "胡萝卜"):
        assert all("果蔬沙拉" not in dishes for dishes in uses.get(food, {}).values())


def test_non_fish_and_fruit_categories_use_the_same_rules():
    async def verify():
        module = load_plugin_module()
        plugin = module.PlanetAssistantPlugin(None)

        async def reply(message):
            [result] = [r async for r in plugin.on_planet_command(FakeEvent(message))]
            return result.text

        porridge = await reply("/Planet 菜谱 精确 海鲜粥")
        assert "海鲜（B；例如：" in porridge
        assert "谷物类（B；例如：小麦、水稻、玉米）" in porridge
        mushrooms = await reply("/Planet 菜谱 精确 菌菇汤")
        assert "蘑菇（B；例如：香菇、金针菇、平菇） ×2" in mushrooms
        vegetables = await reply("/Planet 菜谱 精确 三色蔬焗饭")
        for label in ("绿色蔬菜", "红色蔬菜", "黄色蔬菜"):
            assert f"{label}（B；例如：" in vegetables
        assert "可作「绿色蔬菜」食材" in await reply("/Planet 图鉴 精确 黄瓜")
        assert "可作「鲜花」食材" in await reply("/Planet 图鉴 精确 灿黄百合")
        lobster = await reply("/Planet 图鉴 精确 波纹龙虾")
        assert "可作「龙虾」食材" in lobster and "可作「海鲜」食材" in lobster
        assert "可作「虾类」食材" not in lobster
        assorted = await reply("/Planet 菜谱 精确 家常什锦饮")
        assert "素食 或 荤菜" in assorted
        assert "素食例如：" in assorted and "荤菜例如：" in assorted
        milk = await reply("/Planet 菜谱 精确 绵绵麦奶")
        assert "奶（B）" in milk and "奶（B；例如" not in milk
        feast = await reply("/Planet 菜谱 精确 奇迹盛宴畅饮桶")
        assert "对应菜肴：饮品" in feast and "食材：饮品" not in feast

    asyncio.run(verify())


def test_bwiki_sources_are_searchable_without_replacing_taptap_records():
    module = load_plugin_module()
    plugin = module.PlanetAssistantPlugin(None, {})
    assert len(plugin._source_records()) == 24
    sources = plugin._community_source_records()
    assert len(sources) > 24
    wiki = plugin._search(sources, "玉米")
    assert any(row["name"] == "玉米" and row["entryType"] == "wiki" for row in wiki)
    assert any(
        row["source"]["url"].startswith("https://wiki.biligame.com/xbgd/")
        for row in wiki
    )


def test_local_search_modes_in_chat():
    async def verify():
        module = load_plugin_module()
        plugin = module.PlanetAssistantPlugin(None)

        async def reply(message):
            [result] = [r async for r in plugin.on_planet_command(FakeEvent(message))]
            return result.text

        fuzzy = await reply("/Planet 作物 番茄")
        assert fuzzy.startswith("番茄\n") and "\n瘦小番茄\n" in fuzzy
        assert await reply("/Planet 作物 模糊 番茄") == fuzzy
        exact = await reply("/Planet 作物 精确 番茄")
        assert exact.startswith("番茄\n") and "\n瘦小番茄\n" not in exact
        assert "牧流云霞布帷幔" in await reply("/Planet 图鉴 帷幔")
        assert "去掉「精确」试试" in await reply("/Planet 图鉴 精确 帷幔")
        assert (await reply("/Planet 图鉴 精确：树脂胶")).startswith("树胶\n")
        assert (await reply("/Planet 搜索 精确 粘胶")).startswith("树胶\n")
        assert "树胶" in await reply("/Planet 搜索 粘")
        assert (await reply("/Planet 图鉴 精确")).startswith("试试 /Planet 图鉴")
        assert "完整名称或别名" in await reply("/Planet 图鉴 精确：")
        assert "奶桃冰凌花" in await reply("/Planet 杂交 精确 奶桃冰凌花")
        assert "禾夏H83区" in await reply("/Planet 星屿 H83")

    asyncio.run(verify())


def test_new_game_guides_support_multikeyword_search_and_image_cards():
    async def verify():
        module = load_plugin_module()
        plugin = module.PlanetAssistantPlugin(None)
        guides = plugin._find_dataset("攻略")[2]
        assert (
            module._record_name(
                plugin._search(guides, "鱼线 变红", search_fields=module.GUIDE_FIELDS)[
                    0
                ]
            )
            == "钓鱼"
        )
        assert (
            module._record_name(
                plugin._search(
                    guides, "莫白 建筑包", search_fields=module.GUIDE_FIELDS
                )[0]
            )
            == "邀请访客入住的建造流程"
        )
        assert (
            module._record_name(
                plugin._search(guides, "星锚", search_fields=module.GUIDE_FIELDS)[0]
            )
            == "探索星屿"
        )

        async def command(text):
            return await anext(plugin.on_planet_command(FakeEvent(text)))

        result = await command("/Planet 攻略 钓鱼")
        assert "钓鱼" in result.text and not result.image
        assert any(
            path.name == "fishing.webp" and path.is_file()
            for path in result.attachments
        )
        missing = await command("/Planet 攻略 不存在")
        assert not missing.attachments and "没找到" in missing.text
        removed = await command("/Planet 图文 钓鱼")
        assert "没找到这条指令" in removed.text and not removed.attachments
        settings = json.loads(
            (PLUGIN_DIR / "resources/data/game-reference.json").read_text(
                encoding="utf-8"
            )
        )
        assert len(settings["items"]) == 14
        cards = [row["card"] for row in settings["items"] if row.get("card")]
        assert len(cards) == 10
        assert all(
            (PLUGIN_DIR / "resources/guide-cards" / f"{card}.webp").is_file()
            for card in cards
        )
        assert all(
            row["source"]["url"].startswith("https://")
            for row in settings["items"]
            if not row.get("card")
        )

    asyncio.run(verify())


def test_search_prioritizes_complete_names_and_aliases():
    module = load_plugin_module()
    search = module.PlanetAssistantPlugin._search
    rows = [
        {"name": "长名", "aliases": ["前缀 树脂胶"]},
        {"name": "别称", "aliases": ["树脂胶"]},
        {"name": "树脂胶"},
        {"name": "只在介绍里", "description": "树脂胶"},
    ]
    assert search(rows, "树脂胶") == [rows[1], rows[2], rows[0]]
    assert search(rows, "树脂胶", exact=True) == rows[1:3]
    assert search(rows, "树脂", exact=True) == []
    assert module.PlanetAssistantPlugin._parse_query("精确度") == ("精确度", False)


def test_guide_uses_one_line_per_task_and_catalog_keeps_fuzzy_search():
    module = load_plugin_module()
    plugin = module.PlanetAssistantPlugin(None)
    _, _, guides = plugin._find_dataset("攻略")
    rendered = plugin._render_records("第1天", plugin._search(guides, "第1天"))
    assert "\n任务\n1. " in rendered
    assert "\n2. " in rendered and "\n\n每日必做\n1. " in rendered

    _, _, catalog = plugin._find_dataset("图鉴")
    assert any("树胶" in row["name"] for row in plugin._search(catalog, "树胶"))
    assert any("帷幔" in row["name"] for row in plugin._search(catalog, "帷幔"))


def test_all_data_files_are_valid():
    directories = [
        PLUGIN_DIR / "resources" / "data",
        PLUGIN_DIR / "resources" / "data-full",
    ]
    files = [path for directory in directories for path in directory.glob("*.json")]
    assert all(directory.is_dir() for directory in directories)
    assert len(files) >= 17
    for path in files:
        json.loads(path.read_text(encoding="utf-8"))


def test_help_shows_examples_without_internal_labels():
    async def verify():
        module = load_plugin_module()
        plugin = module.PlanetAssistantPlugin(None, {"official_market_enabled": True})
        event = FakeEvent("/Planet 帮助")
        [result] = [reply async for reply in plugin.on_planet_command(event)]
        result = result.text
        assert result.splitlines()[0] == "星布谷地助手 · 常用指令"
        for example in (
            "/图鉴 树胶",
            "/菜谱 清炖草鱼汤",
            "/友邻 云果",
            "/列表 鱼类",
            "/兑换码",
            "/菜价 辣椒",
            "/pp 草鱼能替代海鱼做菜吗？",
            "/Planet 帮助",
        ):
            assert example in result
        assert "图鉴与生活" in result and "探索与攻略" in result
        assert "官方菜价" in result and "仅管理员可用" in result
        assert "适配版" not in result and "AstrBot" not in result
        assert "/p " not in result
        event = FakeEvent("/Planet 帮助", admin=True, private=True)
        [admin_result] = [reply async for reply in plugin.on_planet_command(event)]
        assert "官方菜价" in admin_result.text
        assert "米哈游" not in admin_result.text

    asyncio.run(verify())


def test_reply_mode_hierarchy_validates_and_legacy_defaults():
    module = load_plugin_module()
    from planet_assistant_test_plugin.reply_modes import (
        COMMAND_IDS,
        GROUP_IDS,
        clean_overrides,
        resolve_mode,
    )

    plugin = module.PlanetAssistantPlugin(None, {"reply_mode": "image"})
    assert plugin._reply_mode == "image"
    assert plugin._reply_groups == {}
    assert plugin._reply_commands == {}
    assert "guides" in GROUP_IDS and "攻略" in COMMAND_IDS
    assert clean_overrides({"unknown": "text"}, GROUP_IDS) == {}
    for value in ({"guides": "unknown"}, {"unknown": "text"}):
        try:
            clean_overrides(value, GROUP_IDS, strict=True)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid override must be rejected")
    assert (
        resolve_mode("攻略", "markdown", {"guides": "image"}, {"攻略": "text"})
        == "text"
    )


def test_taptap_reference_records_and_neighbor_cards_are_local_and_provenanced():
    module = load_plugin_module()
    records = module.PlanetAssistantPlugin(None, {})._source_records()
    assert len(records) == 24
    assert all(
        row.get("source", {}).get("url", "").startswith("https://www.taptap.cn/")
        for row in records
    )
    assert len([row for row in records if row["entryType"] == "portrait"]) == 12
    assert (
        sum(
            1 for _ in (PLUGIN_DIR / "resources/guide-cards").glob("neighbor-876*.webp")
        )
        == 12
    )


def test_taptap_source_and_neighbor_image_commands_dispatch():
    async def verify():
        module = load_plugin_module()
        plugin = module.PlanetAssistantPlugin(None, {})

        async def response(message):
            [result] = [
                item async for item in plugin.on_planet_command(FakeEvent(message))
            ]
            return result

        daily = await response("/Planet 资料来源 每日必做")
        assert "每日必做清单" in daily.text
        assert (
            "https://www.taptap.cn/app/776320/strategy/entity-collection/423178"
            in daily.text
        )
        index = await response("/Planet 资料来源")
        assert "社区来源 · 资料索引" in index.text
        assert "星布谷地 BWIKI" in index.text
        neighbor = await response("/Planet 友邻 云果")
        assert "云果" in neighbor.text
        assert any(
            path.name == "neighbor-876920641163363303.webp"
            for path in neighbor.attachments
        )
        assert any(path.suffix == ".webp" for path in neighbor.attachments)

    asyncio.run(verify())


def test_recipe_category_display_and_fish_list_commands():
    async def verify():
        module = load_plugin_module()
        plugin = module.PlanetAssistantPlugin(None)

        async def reply(command):
            [result] = [r async for r in plugin.on_planet_command(FakeEvent(command))]
            return result.text

        salad = await reply("/Planet 菜谱 精确 果蔬沙拉")
        assert all(label in salad for label in ("黄色水果", "绿色水果", "红色水果"))
        assert "黄瓜" not in salad and "胡萝卜" not in salad
        tea = await reply("/Planet 菜谱 精确 甜饼果茶")
        assert "小麦" in tea and "水果类" in tea and "奶" not in tea
        assert "阳光菠菠蛋糕" in await reply("/Planet 菜谱 精确 阳光波波蛋糕")
        names = []
        for page in range(1, 5):
            text = await reply(f"/Planet 列表 鱼类 第{page}页")
            assert f"第 {page} / 4 页" in text
            names.extend(
                name
                for line in text.split("\n\n")[1].splitlines()
                for name in line.split("、")
            )
        assert len(names) == len(set(names)) == 139
        assert set(names) == {row["name"] for row in plugin._find_dataset("鱼类")[2]}
        assert "共有 4 页" in await reply("/Planet 列表 鱼类第5页")
        assert "第 4 / " in await reply("/Planet 清单 图鉴 第4页")
        assert "139 种" in await reply("/Planet 鱼类")
        red = await reply("/Planet 鱼 红钻吸鳅")
        assert "雨天" in red and "湖泊" in red

    asyncio.run(verify())


def test_ai_uses_selected_or_session_provider_and_passes_local_evidence():
    async def verify():
        module = load_plugin_module()
        ctx = types.SimpleNamespace(
            get_all_providers=lambda: [
                types.SimpleNamespace(
                    meta=lambda: types.SimpleNamespace(
                        id="local-test", model="测试模型"
                    )
                )
            ],
            get_current_chat_provider_id=AsyncMock(return_value="session-test"),
            llm_generate=AsyncMock(),
        )
        for selected, provider in (("", "session-test"), ("local-test", "local-test")):
            ctx.llm_generate.reset_mock()
            ctx.get_current_chat_provider_id.reset_mock()
            ctx.llm_generate.side_effect = [
                types.SimpleNamespace(completion_text='["果蔬沙拉"]'),
                types.SimpleNamespace(completion_text="按水果颜色配料。[1]"),
            ]
            plugin = module.PlanetAssistantPlugin(ctx, {"ai_provider_id": selected})
            event = FakeEvent("/pp 果蔬沙拉用哪些食材？", private=True)
            event.unified_msg_origin = "test-origin"
            [result] = [r async for r in plugin.on_planet_command(event)]
            assert "按水果颜色配料。[1]" in result.text
            assert any(path.suffix == ".webp" for path in result.attachments)
            assert [
                call.kwargs["chat_provider_id"]
                for call in ctx.llm_generate.await_args_list
            ] == [provider, provider]
            prompt = json.loads(ctx.llm_generate.await_args.kwargs["prompt"])
            assert (
                "黄色水果" in prompt["资料"]["1"] and "黄瓜" not in prompt["资料"]["1"]
            )
            if selected:
                ctx.get_current_chat_provider_id.assert_not_awaited()
            else:
                ctx.get_current_chat_provider_id.assert_awaited_once_with("test-origin")

    asyncio.run(verify())


def test_public_codex_mapping_retains_player_data_and_source():
    load_plugin_module()
    from planet_assistant_test_plugin.codex_sync import PublicCodexClient

    recipes = PublicCodexClient._map(
        "recipes",
        {"recipes": [{"name": "炖煮鱼汤", "quality": "A", "ingredients": []}]},
    )
    assert recipes[0]["name"] == "炖煮鱼汤"
    assert recipes[0]["source"]["site"].startswith("星谷数据公开接口")

    neighbor = PublicCodexClient._map(
        "neighbors",
        {
            "neighbors": [
                {"name": "云果", "likes": [{"name": "苹果"}], "dislikes": ["杂草"]}
            ]
        },
    )[0]
    assert neighbor["giftGuide"]["喜爱"] == "苹果"
    assert neighbor["giftGuide"]["反感"] == "杂草"

    flowers = PublicCodexClient._map(
        "flowers",
        {
            "flowers": [{"name": "白花", "family": "花"}],
            "recipes": [
                {"result": "粉花", "parent1": "白花", "parent2": "红花", "grade": "A"}
            ],
        },
    )
    assert any(
        row.get("name") == "粉花" and row.get("parents") == ["白花", "红花"]
        for row in flowers
    )

    starsea = PublicCodexClient._map(
        "starsea",
        {
            "maps": [{"code": "H84", "name": "禾夏H84区", "points": []}],
            "species": [{"name": "蓝鱼"}],
        },
    )[0]
    assert starsea["maps"][0]["code"] == "H84"
    assert starsea["species"][0]["name"] == "蓝鱼"

    codes = PublicCodexClient._map(
        "redeem-codes",
        {
            "items": [
                {
                    "code": "STAR2026",
                    "reward": "道具",
                    "region": "cn",
                    "expiresAt": "2027-01-01",
                }
            ]
        },
    )
    assert codes[0]["code"] == "STAR2026"
    assert codes[0]["scope"] == "国服"
    assert codes[0]["validUntil"] == "2027-01-01"
    assert "官方兑换页面" in codes[0]["source"]["scope"]


def test_direct_slash_commands_keep_meaning_and_legacy_prefix():
    module = load_plugin_module()
    cases = {
        "/图鉴树胶": "图鉴 树胶",
        "/图鉴 树胶": "图鉴 树胶",
        "/菜谱清炖草鱼汤": "菜谱 清炖草鱼汤",
        "/友邻云果": "友邻 云果",
        "/花卉杂交奶桃冰凌花": "杂交 奶桃冰凌花",
        "/兑换码": "兑换码",
        "/列表 鱼类": "列表 鱼类",
        "/Planet 图鉴 树胶": "图鉴 树胶",
        "/Planet列表 鱼类": "列表 鱼类",
        "/p 图鉴 树胶": None,
        "/图鉴abc": None,
    }
    for message, expected in cases.items():
        assert module._parse_command(message) == expected
    help_text = module.PlanetAssistantPlugin(None)._help_text(FakeEvent("/帮助"))
    assert "/Planet" in help_text
    assert "/p " not in help_text
    assert "花卉与生活" not in help_text


def test_multiple_help_buttons_and_public_url_button():
    module = load_plugin_module()
    row = module.qq_button_row(
        (
            module.ReplyButton("查图鉴", "图鉴 树胶"),
            module.ReplyButton("兑换码", "兑换码"),
            module.ReplyButton(
                "官方兑换页", "https://planet.hoyoverse.com/zh-cn/redeem", url=True
            ),
        ),
        "",
    )
    assert row is not None
    assert len(row.buttons) == 3
    assert [button.label for button in row.buttons] == [
        "查图鉴",
        "兑换码",
        "官方兑换页",
    ]
    assert row.buttons[0].action.data == "图鉴 树胶"
    assert row.buttons[2].action.url == "https://planet.hoyoverse.com/zh-cn/redeem"


def test_long_help_stays_vertical_and_emits_section_headers(tmp_path):
    from planet_assistant_test_plugin.rendering import image_document

    long_help = "星布谷地助手\n图鉴与生活\n/图鉴 树胶 · /菜谱 清炖草鱼汤\n" * 20
    document = image_document("帮助", long_help, None)
    assert 'class="portrait' in document
    assert '<h2 class="section-title">图鉴与生活</h2>' in document


def test_inline_icons_use_cdn_urls_and_cache_preserves_base64_option():
    from planet_assistant_test_plugin import reply_media

    icon = reply_media.local_icon(
        PLUGIN_DIR / "resources",
        reply_media.load_icon_manifest(PLUGIN_DIR / "resources"),
        "笔记本电脑",
    )
    assert icon is not None and icon.is_file()
    picture = reply_media.ReplyImage("笔记本电脑", icon)

    urls = reply_media.AssetLinker(PLUGIN_DIR / "resources", "url").references(
        None, (picture,)
    )
    assert urls[icon].startswith(
        "https://cdn.jsdelivr.net/gh/DustyNora/planet-assistant-assets@"
        f"{reply_media.ASSET_REVISION}/resources/img/"
    )
    assert urls[icon].endswith(icon.name)

    inline = reply_media.AssetLinker(PLUGIN_DIR / "resources", "base64").references(
        None, (picture,)
    )
    assert inline[icon].startswith("data:image/webp;base64,")


def test_market_listing_keeps_icon_record_for_manifest_only_names():
    async def verify():
        module = load_plugin_module()
        plugin = module.PlanetAssistantPlugin(None, {"reply_mode": "text"})
        name = "云果"
        assert name in plugin._icons
        payload = {
            "data": {
                "items": [
                    {
                        "item_name": name,
                        "price": 10,
                        "item_count": 1,
                        "star_code": "ABC123",
                        "status": "active",
                    }
                ]
            }
        }
        plugin._api.get_json = AsyncMock(return_value=payload)
        [result] = [
            reply
            async for reply in plugin.on_planet_command(FakeEvent("/格连商店 云果"))
        ]
        assert f"{name} ×1" in result.text
        assert any(path.name == plugin._icons[name] for path in result.attachments)
        await plugin.terminate()

    asyncio.run(verify())


def test_ios_style_settings_shell_keeps_required_controls():
    view_dir = PLUGIN_DIR / "views/settings"
    page = (view_dir / "index.html").read_text(encoding="utf-8")
    css = (view_dir / "style.css").read_text(encoding="utf-8")
    assert "viewport-fit=cover" in page
    assert "safe-area-inset-bottom" in css
    assert "--surface:" in css and "prefers-color-scheme: dark" in css
    assert ".savebar" in css and "position: sticky" in css
    assert ".mode-option:has(:checked)" in css
    assert "border-radius: 100px" in css


def test_community_board_commands_are_read_only_and_present_in_reply_options():
    async def verify():
        module = load_plugin_module()
        plugin = module.PlanetAssistantPlugin(None)
        plugin._api.get_json = AsyncMock(
            return_value={"data": {"items": [], "pagination": {"totalPages": 1}}}
        )
        results = []
        for message in (
            "/组队",
            "/邀请码",
            "/寄售 水稻",
            "/求购 水稻",
            "/星球分享",
            "/Planet 组队 发布 飞行棋",
        ):
            [result] = [r async for r in plugin.on_planet_command(FakeEvent(message))]
            results.append(result.text)
        assert "这里可以查询，不能发布。" in results[-1]
        assert all("暂时无法访问" not in text for text in results)
        called = [call.args[0] for call in plugin._api.get_json.await_args_list]
        assert list(dict.fromkeys(called)) == [
            "team-up",
            "invites",
            "shop/consignment/items",
            "shop/wanted/items",
            "planet-share",
        ]
        options = module.reply_options()
        groups = {option["id"]: option for option in options}
        assert "community" in groups
        assert groups["community"]["commands"] == [
            "组队",
            "邀请码",
            "星球分享",
            "米游社",
        ]
        assert "寄售" in groups["market"]["commands"]
        assert "求购" in groups["market"]["commands"]

    asyncio.run(verify())


def test_maapetit_recipe_details_prices_and_codes():
    async def verify():
        module = load_plugin_module()
        plugin = module.PlanetAssistantPlugin(None)

        async def reply(message):
            [result] = [r async for r in plugin.on_planet_command(FakeEvent(message))]
            return result.text

        baked = await reply("/菜谱 精确 果酥烤鱼")
        assert "效果：钓鱼之力 一阶（触发概率 40%）" in baked
        bag = await reply("/菜谱 精确 蓝莓桃包")
        assert "效果：大力播洒 一阶（触发概率 40%）" in bag
        assert "解锁条件：通过蛮蛮获得食谱" in bag
        assert "食材：小麦（A） ＋ 蓝色水果（B；例如：蓝莓）" in bag
        mystery = await reply("/菜谱 精确 神秘的菜")
        assert "分类：神秘料理" in mystery and "体力：10" in mystery
        assert "提示：无固定食材，异常或特殊搭配产出" in mystery
        alias = await reply("/菜谱 精确 梦幻甜瓜莓梦汁")
        assert "梦幻甜莓甜梦汁" in alias and "榨汁机" in alias
        mixed = await reply("/菜谱 精确 家常什锦砂锅")
        assert "效果：概率出" not in mixed
        assert "解锁条件：通过自由烹饪探索" in mixed

        glue = await reply("/图鉴 精确 树胶")
        assert "售价：20" in glue and "价格说明：引用客户端材料表" in glue
        carp = await reply("/图鉴 精确 草鱼")
        assert "售价：14 / 15 / 18（1–3 星）" in carp
        tomato = await reply("/作物 精确 番茄")
        assert "售价：24" in tomato
        assert "购买价：" not in tomato
        meat_row = plugin._add_item_prices([{"name": "肉", "category": "材料"}])[0]
        assert meat_row["sellPrice"] == "2" and meat_row["buyPrice"] == 10
        meat = plugin._render_records("肉", [meat_row])
        assert "售价：2" in meat and "购买价：10" in meat

        codes = await reply("/兑换码")
        assert "归属：官方" in codes and "家乡：官方" not in codes
        assert "兑换码：XBGD1204" in codes and "奖励：奇物海哨×10" in codes
        assert "适用服务器：国服" in codes

    asyncio.run(verify())


def test_miyoushe_command_is_read_only_and_dispatches():
    async def verify():
        module = load_plugin_module()
        plugin = module.PlanetAssistantPlugin(None)
        base = {
            "post": {
                "post_id": 80366148,
                "subject": "收碎石",
                "content": '{"describe":"收碎石 98GB4D6X 101803874"}',
                "created_at": 1797586776,
            },
            "forum": {"id": 950, "name": "星空街市"},
            "user": {"nickname": "十点下线"},
            "stat": {"reply_num": 1, "view_num": 36, "like_num": 3},
        }
        plugin._miyoushe.search = AsyncMock(return_value=[base])
        plugin._miyoushe.post = AsyncMock(return_value=base)
        plugin._miyoushe.replies = AsyncMock(return_value=[])
        plugin._miyoushe.board = AsyncMock(return_value=[base])

        async def reply(message):
            [result] = [
                item async for item in plugin.on_planet_command(FakeEvent(message))
            ]
            return result.text

        listed = await reply("/米游社 收碎石")
        assert "米游社搜索 · 收碎石" in listed
        assert "来源：社区来源" in listed
        detail = await reply("/米游社 帖子 80366148")
        assert "米游社帖子 · 收碎石" in detail
        assert "原文：https://www.miyoushe.com/planet/article/80366148" in detail
        board = await reply("/米游社 街市")
        assert "米游社 · 街市板块" in board
        assert "这里可以查询，不能发布或回复。" in await reply("/米游社 发布 收碎石")
        assert "关键词太长" in await reply("/米游社 " + "长" * 130)
        assert plugin._miyoushe.search.await_count == 1
        assert plugin._miyoushe.post.await_count == 1

        async def failing(*args, **kwargs):
            raise module.PlanetApiError("offline")

        plugin._miyoushe.search = failing
        assert "米游社暂时无法访问" in await reply("/米游社 收碎石")

    asyncio.run(verify())


def test_source_labels_collapse_everything_non_official_into_community():
    module = load_plugin_module()
    rows = [
        {"name": "官网", "source": {"site": "《星布谷地》官方网站"}},
        {"name": "公告", "source": {"site": "星布谷地官方公告"}, "official": True},
        {
            "name": "离线官网",
            "source": {"site": "《星布谷地》官方网站"},
            "official": True,
        },
        {"name": "社区", "source": {"site": "TapTap 星布谷地社区"}},
        {"name": "BWIKI", "source": {"site": "星布谷地 BWIKI"}},
        {"name": "MaaPetit", "source": {"site": "MaaPetit 客户端资料"}},
        {"name": "星谷", "source": {"site": "星谷数据公开接口 · 菜谱"}},
        {"name": "米游社", "source": "米游社连接测试意见收集专线"},
    ]
    labels = [
        next(line for line in module.record_lines(row) if line.startswith("来源："))
        for row in rows
    ]
    assert labels == [
        "来源：官方来源",
        "来源：官方来源",
        "来源：官方来源",
        "来源：社区来源",
        "来源：社区来源",
        "来源：社区来源",
        "来源：社区来源",
        "来源：社区来源",
    ]
    assert all("TapTap" not in line and "BWIKI" not in line for line in labels)
    assert all(
        "来源：" not in line for line in module.record_lines({"name": "普通图鉴"})
    )


def test_offline_codes_show_issuer_instead_of_hometown():
    module = load_plugin_module()
    rows = module._with_code_issuer(
        [{"code": "TEST", "origin": "官方", "validUntil": "2027-01-01"}]
    )
    assert rows[0]["issuer"] == "官方"
    assert "origin" not in rows[0]
    from planet_assistant_test_plugin.codex_sync import PublicCodexClient

    live = PublicCodexClient._map(
        "redeem-codes", {"items": [{"code": "STAR1", "region": "cn"}]}
    )
    assert live[0]["issuer"]
