# 素材来源

- `planet-app-icon.png`：用户提供的星布谷地 Android APK 中的 `res/oj.png`（192×192）。用于设置页和图片回复的小图标。
- `planet-apk-cover.jpg`：同一 APK 的 `assets/sdk/img/webview_bg_mobile_default.png` 缩小、转为 JPEG，用作攻略封面及图文卡页眉。原图是客户端内嵌页面背景，并非关卡截图。
- 两项素材对应应用版本 `1.0.0`、版本代码 `2020`、资源修订号 `1661945`。游戏图标和美术归原权利人；本助手为非官方项目。插件不包含 APK 整包、账号素材或原始 Unity Bundle 容器。
- 可下载的图文卡由 `resources/data/game-reference.json` 生成。原始资料及适用范围记录在各条目中。维护者可用 `python scripts/build_guide_cards.py --font /path/to/ChineseFont.ttf`（需 Pillow；若使用字体合集，可用 `--font-index` 选择简体中文面）。

- `neighbor-*.webp`（见 `resources/guide-cards/`）：由插件随包友邻文字资料生成的原创排版图卡；参考 TapTap 一图流的信息分区、圆角与奶油绿/星金配色，未复制来源帖图片。资料仍受各自来源许可与游戏版本变动影响。可用 `python scripts/build_neighbor_cards.py` 重新生成（需 Pillow 与本机 Noto CJK 字体路径）。
