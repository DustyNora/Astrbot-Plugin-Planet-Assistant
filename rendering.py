import base64
import html
import re
import textwrap
from pathlib import Path

from .presentation import MAX_REPLY_CHARS

SCENES = {
    "攻略": "攻略",
    "图鉴搜索": "图鉴与资料",
    "游戏资料": "图鉴与资料",
    "站点资料": "图鉴与资料",
    "作物": "作物与菜市",
    "菜价": "作物与菜市",
    "今日菜价": "作物与菜市",
    "官方菜价": "作物与菜市",
    "官方商店": "作物与菜市",
    "菜市看板": "作物与菜市",
    "星屿": "星屿与探索",
    "岛屿": "星屿与探索",
    "星海": "星屿与探索",
    "生物": "生物与图鉴",
    "creatures": "生物与图鉴",
    "图鉴": "图鉴与资料",
    "物品": "图鉴与资料",
    "搜索": "图鉴与资料",
    "菜谱": "图鉴与资料",
    "食谱": "图鉴与资料",
    "友邻": "图鉴与资料",
    "好友": "图鉴与资料",
    "花卉": "图鉴与资料",
    "花": "图鉴与资料",
    "杂交": "图鉴与资料",
    "花卉杂交": "图鉴与资料",
}
BACKGROUND_MIME_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
DEFAULT_BACKGROUNDS = {
    "图鉴与资料": "resources/backgrounds/catalog.jpg",
    "作物与菜市": "resources/backgrounds/market-shop.jpg",
    "星屿与探索": "resources/backgrounds/island.jpg",
    "生物与图鉴": "resources/backgrounds/creatures.jpg",
    "攻略": "resources/backgrounds/guide.jpg",
}


def _safe_text(text: str) -> str:
    text = re.sub(r"```[\s\S]*?```", "代码内容已省略", text)
    text = re.sub(r"https?://\S+", "外部链接", text)
    return text[:MAX_REPLY_CHARS]


def _markdown_escape(text: str) -> str:
    return re.sub(r"([\\`*_{}\[\]()#+.!|>~<>-])", r"\\\1", text)


def markdown_text(text: str) -> str:
    """Format existing plain-text query output as compact Markdown."""
    lines: list[str] = []
    for line in _safe_text(text).splitlines():
        stripped = line.strip()
        if not stripped:
            lines.append("")
        elif stripped in {"任务", "每日必做", "注意", "材料", "菜价", "排行榜"}:
            lines.append(f"**{_markdown_escape(stripped)}**")
        elif match := re.match(r"^(\d+)\.\s+(.+)$", stripped):
            lines.append(f"{match[1]}. {_markdown_escape(match[2])}")
        elif "：" in stripped:
            label, value = stripped.split("：", 1)
            lines.append(f"**{_markdown_escape(label)}：** {_markdown_escape(value)}")
        else:
            lines.append(_markdown_escape(stripped))
    return "\n".join(lines).strip()


def background_file(
    plugin_root: Path, backgrounds: dict[str, str], scene: str
) -> Path | None:
    configured = backgrounds.get(scene, DEFAULT_BACKGROUNDS.get(scene, ""))
    if not isinstance(configured, str) or not configured.strip():
        return None
    relative = Path(configured)
    if relative.is_absolute() or ".." in relative.parts:
        return None
    root = plugin_root.resolve()
    candidate = (root / relative).resolve()
    if root not in candidate.parents:
        return None
    return candidate if candidate.is_file() else None


def image_data_url(path: Path | None, *, max_bytes: int = 5 * 1024 * 1024) -> str:
    if path is None or not (mime := BACKGROUND_MIME_TYPES.get(path.suffix.lower())):
        return ""
    try:
        with path.open("rb") as file:
            data = file.read(max_bytes + 1)
    except OSError:
        return ""
    if not data or len(data) > max_bytes:
        return ""
    encoded = base64.b64encode(data).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def image_document(
    title: str,
    body: str,
    background: Path | None,
    branding: Path | None = None,
    cover: Path | None = None,
) -> str:
    """Build a self-contained HTML document for AstrBot's HTML renderer."""
    safe_lines = _safe_text(body).splitlines()
    # The query output already starts with its subject (and often an item name).
    # Keep that line in the body exactly once instead of repeating it as a title.
    lines = list(safe_lines)
    if lines and lines[0].strip() == title.strip():
        lines.pop(0)
    blocks = []
    for line in lines:
        line = line.strip()
        if cover is not None and (step := re.fullmatch(r"(\d+)\. (.+)", line)):
            blocks.append(
                f'<p class="step"><span>{step[1]}</span>{html.escape(step[2])}</p>'
            )
        elif line:
            blocks.append(f"<p>{html.escape(line)}</p>")
        else:
            blocks.append('<div class="space"></div>')
    icon = image_data_url(branding, max_bytes=256 * 1024)
    banner = image_data_url(cover, max_bytes=512 * 1024)
    background_url = image_data_url(background)
    background_css = "background-color:#20332d;"
    if background_url:
        background_css += (
            "background-image:linear-gradient(180deg,rgba(14,27,37,.28),"
            f'rgba(14,27,37,.48)),url("{background_url}");'
            "background-repeat:no-repeat;background-position:center center;"
            "background-size:cover;"
        )
    return textwrap.dedent(
        f"""\
        <!doctype html>
        <html lang="zh-CN"><head><meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <style>
        *{{box-sizing:border-box}}
        html,body{{width:900px;min-height:680px;margin:0}}
        html{{background-color:#20332d}}
        body{{padding:28px;color:#fff;{background_css}
        font-family:'Noto Sans CJK SC','Noto Sans SC','Microsoft YaHei',sans-serif}}
        main{{min-height:624px;padding:24px 28px;border-radius:24px;
        background:rgba(13,28,34,.78);box-shadow:0 12px 40px rgba(0,0,0,.2)}}
        h1{{margin:0 0 12px;font-size:26px;line-height:1.35}}
        .brand{{float:right;width:42px;height:42px;object-fit:cover;border-radius:12px;margin:-8px -12px 8px 16px}}
        .cover{{display:block;width:100%;height:160px;object-fit:cover;border-radius:14px;margin:12px 0 16px}}
        .step{{display:flex;align-items:baseline;gap:12px;padding:8px 12px;border-radius:10px;background:#ffffff12}}
        .step span{{min-width:24px;text-align:center;border-radius:8px;background:#b4dc9d;color:#17231f;font-weight:700}}
        p{{margin:5px 0;line-height:1.38;font-size:15px;overflow-wrap:anywhere}}
        .space{{height:4px}}
        </style></head><body><main>
        {f'<img class="brand" src="{icon}" alt="" />' if icon else ""}
        <h1>{html.escape(title[:80])}</h1>
        {f'<img class="cover" src="{banner}" alt="" />' if banner else ""}
        {"".join(blocks)}</main></body></html>
        """
    )
