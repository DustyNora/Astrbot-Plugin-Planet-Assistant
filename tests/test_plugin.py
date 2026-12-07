from __future__ import annotations

import asyncio
import importlib
import json
import sys
import types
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

    class DummyFilter:
        def regex(self, *_args, **_kwargs):
            return lambda fn: fn

        def command(self, *_args, **_kwargs):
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
            "astrbot.api.star": star_module,
        },
    ):
        return importlib.import_module("planet_assistant_test_plugin.main")


class FakeResult:
    def __init__(self, text, image=False):
        self.text = text
        self.image = image
        self.use_markdown_ = None
        self.chain = self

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
    assert document.count(">树胶<") == 1
    assert "data:image/jpeg;base64,aW1hZ2U=" in document
    assert "background-repeat:no-repeat" in document
    assert "background-size:cover" in document
    assert "Noto Sans CJK SC" in document
    assert "fonts.googleapis.com" not in document
    assert background_file(tmp_path, {}, "攻略") is None
    assert background_file(tmp_path, {"攻略": "../../secret.jpg"}, "攻略") is None
    assert background_file(
        PLUGIN_DIR, {"攻略": "resources/backgrounds/guide.jpg"}, "攻略"
    )


def test_settings_schema_and_standalone_page_are_present():
    schema = json.loads((PLUGIN_DIR / "_conf_schema.json").read_text(encoding="utf-8"))
    assert schema["enabled_group_ids"]["type"] == "list"
    assert schema["enabled_group_ids"]["default"] == []
    assert schema["reply_mode"]["default"] == "text"
    assert set(schema["reply_mode"]["options"]) == {"text", "image", "markdown"}
    view_dir = PLUGIN_DIR / "views/settings"
    page = (view_dir / "index.html").read_text(encoding="utf-8")
    assert '<script type="module" src="./app.js">' in page
    assert 'id="groups" class="group-list"' in page
    assert "群号在插件配置的列表控件中逐项增删" in page
    app = (view_dir / "app.js").read_text(encoding="utf-8")
    assert 'bridge.apiPost("settings"' in app
    assert 'import { guideLibrary } from "./planet.js"' in app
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
        config = FakeConfig()
        calls = {}

        class WebRequest:
            async def json(self, default=None):
                return {
                    "enabled_group_ids": ["123456789"],
                    "reply_mode": "markdown",
                    "scene_backgrounds": {"攻略": ""},
                }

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
            assert len(calls) == 4
            assert (f"/{module.PLUGIN_NAME}/guide-media/<key>", ("GET",)) in calls
            saved = await calls[(f"/{module.PLUGIN_NAME}/settings", ("POST",))]()

        assert saved["ok"]["enabled_group_ids"] == ["123456789"]
        assert saved["ok"]["reply_mode"] == "markdown"
        assert config.saved is True
        assert config["scene_backgrounds"]["攻略"] == ""
        assert config["enabled_group_ids"] == ["123456789"]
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
                "data:image/jpeg;base64,"
            )
            assert await handler(scene="4") == {"status_code": 404}
            request.query["path"] = "resources/backgrounds/guide.jpg"
            preview = await handler(scene="4")
            assert set(preview) == {"image_url"}
            assert preview["image_url"].startswith("data:image/jpeg;base64,")
            assert plugin._scene_backgrounds["攻略"] == ""
            assert await handler(scene="-1") == {"status_code": 404}
            request.query["path"] = "../image.jpg"
            assert await handler(scene="4") == {"status_code": 404}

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
        plugin.html_render.side_effect = RuntimeError("render failed")
        result = await plugin._reply(event, "树胶", "图鉴")
        assert not result.image and result.text == "树胶"

    asyncio.run(verify())


def test_group_allowlist_is_per_group_and_does_not_block_private_chat():
    module = load_plugin_module()
    allowed = {"12345"}
    assert module.PlanetAssistantPlugin._group_allowed(
        FakeEvent("p图鉴", group_id="12345", group=True), allowed
    )
    assert not module.PlanetAssistantPlugin._group_allowed(
        FakeEvent("p图鉴", group_id="99999", group=True), allowed
    )
    assert module.PlanetAssistantPlugin._group_allowed(
        FakeEvent("p图鉴", group_id="99999", private=True), allowed
    )
    assert not module.PlanetAssistantPlugin._group_allowed(FakeEvent("p图鉴"), allowed)
    assert not module.PlanetAssistantPlugin._group_allowed(
        FakeEvent("p图鉴", group=True), allowed
    )
    assert module.PlanetAssistantPlugin._group_allowed(FakeEvent("p图鉴"), set())
    assert module.PlanetAssistantPlugin._group_allowed(
        FakeEvent("p图鉴", private=True), allowed
    )


def test_help_is_specific_to_available_features():
    module = load_plugin_module()
    plugin = module.PlanetAssistantPlugin(None)
    help_text = plugin._help_text(FakeEvent("p帮助"))
    for text in (
        "默认先显示名称或别名完整命中的条目",
        "p作物 番茄",
        "p作物 精确 丰硕番茄",
        "p菜谱 清炖草鱼汤",
        "p友邻 云果",
        "p花卉 白冰凌花",
        "p杂交 奶桃冰凌花",
        "p星屿 竹叶之屿",
        "p星海 竹夜之屿",
        "p攻略 开荒",
        "p列表 生物",
        "p菜价 辣椒",
        "p排行 樱鳟",
    ):
        assert text in help_text
    assert "星布谷地市集助手" not in help_text
    assert "/planet 图鉴 树胶" in help_text


def test_parse_command_prefix_aliases():
    module = load_plugin_module()
    assert module._parse_command("p图鉴 树胶") == "图鉴 树胶"
    assert module._parse_command("PP 菜谱 竹笋煲") == "菜谱 竹笋煲"
    assert module._parse_command("#星布谷地 帮助") == "帮助"
    assert module._parse_command("planet图鉴 树胶") == "图鉴 树胶"
    assert module._parse_command("planetbot 图鉴 树胶") is None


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
                ("p站点资料 精确 Tomato", ("番茄", "收获等级", "测试期记录")),
                (
                    "p站点资料 甜瓜珍色花茶",
                    ("甜瓜 ×2", "烹饪等级：6级", "Planet Tender"),
                ),
                (
                    "p站点资料 稻草人",
                    ("查看田地", "Petit Planet Guide", "终测玩家经验"),
                ),
                ("p列表 站点资料", ("站点离线资料", "卷心菜", "首发平台")),
                ("p站点资料 精确 稻草人", ("没找到",)),
            ):
                event = FakeEvent(message)
                [result] = [reply async for reply in plugin.on_planet_command(event)]
                assert all(text in result.text for text in expected), result.text
                assert "AstrBot" not in result.text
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
            ("p列表 菜谱", "和煦花果茶"),
            ("p列表 星屿", "禾夏H83区"),
            ("p星海 竹夜之屿", "竹夜之屿\n"),
            ("p杂交", "试试 p杂交 奶桃冰凌花。"),
        ):
            results = [r async for r in plugin.on_planet_command(FakeEvent(message))]
            assert len(results) == 1 and expected in results[0]

    asyncio.run(verify())


def test_woken_slash_command_and_regex_do_not_double_reply():
    async def verify():
        module = load_plugin_module()
        plugin = module.PlanetAssistantPlugin(None)
        for names in (
            ("planet_slash_command", "on_planet_command"),
            ("on_planet_command", "planet_slash_command"),
        ):
            event = FakeEvent("planet 图鉴 树胶")
            results = [r for name in names async for r in getattr(plugin, name)(event)]
            assert len(results) == 1 and "树胶\n" in results[0]
            assert event.message_str == "planet 图鉴 树胶"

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
            r async for r in plugin.on_planet_command(FakeEvent("p排行 提交 樱鳟 50"))
        ]
        assert "不能发布" in denied[0]
        plugin._api.get_json.assert_not_awaited()
        results = [r async for r in plugin.on_planet_command(FakeEvent("p排行 樱鳟"))]
        assert "暂时无法访问" in results[0]
        plugin._api.get_json.assert_awaited_once_with("rankings/top")
        await plugin.terminate()
        plugin._api.close.assert_awaited_once()

    asyncio.run(verify())


def test_official_commands_require_opt_in_and_admin_private_chat(monkeypatch):
    async def verify():
        module = load_plugin_module()
        config = {"official_market_enabled": True}
        plugin = module.PlanetAssistantPlugin(None, config)
        plugin._market.shop_home = AsyncMock(return_value={"seeds": [], "goods": []})
        plugin._market.crop_board = AsyncMock(return_value={"entries": []})
        plugin._market.close = AsyncMock()

        async def run(plugin, message="p官方商店", *, admin=True, private=True):
            event = FakeEvent(message, admin=admin, private=private)
            [result] = [reply async for reply in plugin.on_planet_command(event)]
            return result

        disabled = module.PlanetAssistantPlugin(None)
        assert "未启用" in await run(disabled)
        monkeypatch.setenv(module.COOKIE_ENV, "")
        missing = await run(plugin)
        assert "还没配置市集登录" in missing
        assert module.COOKIE_ENV not in missing
        monkeypatch.setenv(module.COOKIE_ENV, "sid=example")
        assert "管理员账号私聊" in await run(plugin, admin=False)
        assert "管理员账号私聊" in await run(plugin, private=False)
        plugin._market.shop_home.assert_not_awaited()
        plugin._market.crop_board.assert_not_awaited()
        assert "格连商店" in await run(plugin)
        assert "菜市看板" in await run(plugin, "p菜市看板")
        plugin._market.shop_home.assert_awaited_once_with("sid=example")
        plugin._market.crop_board.assert_awaited_once_with("sid=example")
        plugin._market.shop_home.side_effect = module.MarketLoginRequired()
        assert "已过期" in await run(plugin, "p官方菜价")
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


def test_local_search_modes_in_chat():
    async def verify():
        module = load_plugin_module()
        plugin = module.PlanetAssistantPlugin(None)

        async def reply(message):
            [result] = [r async for r in plugin.on_planet_command(FakeEvent(message))]
            return result.text

        fuzzy = await reply("p作物 番茄")
        assert fuzzy.startswith("番茄\n") and "\n瘦小番茄\n" in fuzzy
        assert await reply("p作物 模糊 番茄") == fuzzy
        exact = await reply("p作物 精确 番茄")
        assert exact.startswith("番茄\n") and "\n瘦小番茄\n" not in exact
        assert "牧流云霞布帷幔" in await reply("p图鉴 帷幔")
        assert "去掉「精确」试试" in await reply("p图鉴 精确 帷幔")
        assert (await reply("p图鉴 精确：树脂胶")).startswith("树胶\n")
        assert (await reply("p搜索 精确 粘胶")).startswith("树胶\n")
        assert "树胶" in await reply("p搜索 粘")
        assert (await reply("p图鉴 精确")).startswith("试试 p图鉴")
        assert "完整名称或别名" in await reply("p图鉴 精确：")
        assert "奶桃冰凌花" in await reply("p杂交 精确 奶桃冰凌花")
        assert "禾夏H83区" in await reply("p星屿 H83")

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

        result = await command("p图文 钓鱼")
        assert result.image
        assert Path(result.text).name == "fishing.png"
        assert Path(result.text).is_file()
        missing = await command("p图文 不存在")
        assert not missing.image and "没找到" in missing.text
        settings = json.loads(
            (PLUGIN_DIR / "resources/data/game-reference.json").read_text(
                encoding="utf-8"
            )
        )
        assert len(settings["items"]) == 10
        assert all(
            (PLUGIN_DIR / "resources/guide-cards" / f"{row['card']}.png").is_file()
            for row in settings["items"]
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
        event = FakeEvent("p帮助")
        [result] = [reply async for reply in plugin.on_planet_command(event)]
        result = result.text
        assert result.splitlines()[0] == "星布谷地 · 游戏资料助手"
        assert "【模糊查找】" in result and "【星光小站】" in result
        assert "p菜价 辣椒" in result
        assert "适配版" not in result and "AstrBot" not in result
        assert "p官方菜价" not in result
        event = FakeEvent("p帮助", admin=True, private=True)
        [admin_result] = [reply async for reply in plugin.on_planet_command(event)]
        assert "p官方菜价" in admin_result.text
        assert "星布谷地市集助手" in admin_result.text
        assert "米哈游" not in admin_result.text

    asyncio.run(verify())
