import base64
import html
import re
import textwrap
from pathlib import Path

from .presentation import MAX_REPLY_CHARS

IMAGE_WIDTH = 1080
IMAGE_VIEWPORT_HEIGHT = 400

SCENES = {
    "攻略": "攻略",
    "图鉴搜索": "图鉴与资料",
    "游戏资料": "图鉴与资料",
    "站点资料": "图鉴与资料",
    "作物": "作物与菜市",
    "菜价": "作物与菜市",
    "今日菜价": "作物与菜市",
    "官方菜价": "作物与菜市",
    "格连商店": "作物与菜市",
    "格连": "作物与菜市",
    "官方商店": "作物与菜市",
    "菜市看板": "作物与菜市",
    "星屿": "星屿与探索",
    "岛屿": "星屿与探索",
    "星海": "星屿与探索",
    "生物": "生物与图鉴",
    "creatures": "生物与图鉴",
    "鱼类": "生物与图鉴",
    "鱼": "生物与图鉴",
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


def markdown_text(
    text: str,
    *,
    headings: tuple[str, ...] = (),
    images: dict[str, list[tuple[str, str, bool]]] | None = None,
) -> str:
    """Format query output with optional asset references below each title."""
    images = images or {}
    lines: list[str] = []
    for line in _safe_text(text).splitlines():
        stripped = line.strip()
        if not stripped:
            lines.append("")
        elif stripped in headings:
            lines.extend(("", f"## {_markdown_escape(stripped)}", ""))
            for title, url, is_icon in images.get(stripped, ()):
                size = " #80px #80px" if is_icon else " #360px"
                lines.extend((f"![{_markdown_escape(title)}{size}]({url})", ""))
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
    pictures: tuple[tuple[str, Path], ...] = (),
) -> str:
    """Build a large, high-contrast HTML document for AstrBot's image renderer."""
    gallery = []
    for name, path in pictures[:8]:
        if url := image_data_url(path, max_bytes=1024 * 1024):
            style = "illustration" if path.parent.name == "guide-cards" else "item-icon"
            gallery.append(
                f'<figure class="{style}"><img src="{url}" alt="" />'
                f"<figcaption>{html.escape(name)}</figcaption></figure>"
            )
    safe_lines = _safe_text(body).splitlines()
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
    background_css = "background-color:#263d30;"
    if background_url:
        background_css += (
            "background-image:linear-gradient(180deg,rgba(15,34,27,.19),"
            f'rgba(15,34,27,.40)),url("{background_url}");'
            "background-repeat:no-repeat;background-position:center center;"
            "background-size:cover;"
        )
    return textwrap.dedent(
        f"""\
        <!doctype html>
        <html lang="zh-CN"><head><meta charset="utf-8">
        <meta name="viewport" content="width={IMAGE_WIDTH},height={IMAGE_VIEWPORT_HEIGHT},initial-scale=1">
        <style>
        *{{box-sizing:border-box}}
        html,body{{width:{IMAGE_WIDTH}px;min-height:{IMAGE_VIEWPORT_HEIGHT}px;margin:0}}
        html{{background-color:#263d30}}
        body{{padding:34px;color:#fff;{background_css}
        font-family:'Noto Sans CJK SC','Noto Sans SC','Microsoft YaHei',sans-serif}}
        main{{min-height:{IMAGE_VIEWPORT_HEIGHT - 68}px;padding:36px 42px;border-radius:24px;
        background:#132d28;box-shadow:0 12px 36px rgba(0,0,0,.24)}}
        h1{{margin:0 0 22px;font-size:52px;line-height:1.3;overflow-wrap:anywhere}}
        .brand{{float:right;width:64px;height:64px;object-fit:cover;border-radius:16px;margin:0 0 12px 24px}}
        .cover{{display:block;width:100%;height:184px;object-fit:cover;border-radius:16px;margin:14px 0 22px}}
        .step{{display:flex;align-items:baseline;gap:16px;padding:10px 16px;border-radius:12px;background:#ffffff12}}
        .step span{{flex:none;min-width:40px;text-align:center;border-radius:8px;background:#c4dfaa;color:#203528;font-weight:700}}
        p{{margin:10px 0;line-height:1.48;font-size:36px;font-weight:500;overflow-wrap:anywhere}}
        .space{{height:10px}}
        .gallery{{display:flex;align-items:flex-start;flex-wrap:wrap;gap:18px;margin:0 0 24px}}
        figure{{margin:0;max-width:100%;text-align:center}}
        figure img{{display:block;max-width:100%;height:auto;border-radius:14px}}
        .item-icon{{width:150px}}
        .item-icon img{{width:112px;height:112px;object-fit:contain;margin:auto;background:#ffffff12}}
        .illustration{{width:380px}}
        figcaption{{font-size:26px;margin-top:6px;overflow-wrap:anywhere}}
        </style></head><body><main>
        {f'<img class="brand" src="{icon}" alt="" />' if icon else ""}
        <h1>{html.escape(title[:80])}</h1>
        {f'<img class="cover" src="{banner}" alt="" />' if banner else ""}
        {'<div class="gallery">' + "".join(gallery) + "</div>" if gallery else ""}
        {"".join(blocks)}</main></body></html>
        """
    )
