# 素材来源

- `planet-app-icon.png`：用户提供的星布谷地 Android APK 中的 `res/oj.png`（192×192）。用于设置页和图片回复的小图标。
- `planet-apk-cover.jpg`：同一 APK 的 `assets/sdk/img/webview_bg_mobile_default.png` 缩小、转为 JPEG，用作攻略封面及图文卡页眉。原图是客户端内嵌页面背景，并非关卡截图。
- 两项素材对应应用版本 `1.0.0`、版本代码 `2020`、资源修订号 `1661945`。游戏图标和美术归原权利人；本助手为非官方项目。插件不包含 APK 整包、账号素材或原始 Unity Bundle 容器。
- 可下载的图文卡由 `resources/data/game-reference.json` 生成。原始资料及适用范围记录在各条目中。维护者可用 `python scripts/build_guide_cards.py --font /path/to/ChineseFont.ttf`（需 Pillow；若使用字体合集，可用 `--font-index` 选择简体中文面）。

- `neighbor-*.webp`（见 `resources/guide-cards/`）：由插件随包友邻文字资料生成的原创排版图卡；参考 TapTap 一图流的信息分区、圆角与奶油绿/星金配色，未复制来源帖图片。资料仍受各自来源许可与游戏版本变动影响。可用 `python scripts/build_neighbor_cards.py` 重新生成（需 Pillow 与本机 Noto CJK 字体路径）。
- 菜谱解锁提示、增益触发概率、神秘料理（4 道）与 `resources/data-full/item-prices.json` 的回收价/购买价参考 [MaaPetit](https://github.com/architect9331/MaaPetit) 0.2.6（AGPL-3.0-only）随客户端资料（`cuisine_recipes.json`、`cuisine_unlocks.json`、`material_prices.json`）。材料名与多数价格按名称对应整理；定价为客户端材料表口径，具体以游戏内当前版本为准。`resources/data/codes.json` 新增的 4 个兑换码（`XBGDKLxhs`、`XBGDdyHAO`、`HANVT5WDAL86`、`XBGDGOGO`）来自其 `redeem_codes.json`（作者 MortalCat，2026-12-11 更新）及公开兑换码接口快照，社区资料仅供参考，有效期与服务器范围以官方兑换页为准。未引入 MaaPetit 的识别模型、图集或自动化代码。
- 与既有随包资料冲突时保留原值：例如「外婆菜饭」「时蔬烧烤派对」的增益等阶沿用原星谷导出资料（三阶），「甜饼果茶」保留原有二阶效果；两种来源的体力数值有差异时仍沿用原导出数据。
