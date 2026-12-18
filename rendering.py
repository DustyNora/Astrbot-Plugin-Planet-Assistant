import base64
import html
import re
import textwrap
from pathlib import Path
from urllib.parse import urlsplit

from .presentation import MAX_REPLY_CHARS

IMAGE_WIDTH = 1080
IMAGE_VIEWPORT_HEIGHT = 500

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
    "组队": "星屿与探索",
    "联机组队": "星屿与探索",
    "邀请码": "星屿与探索",
    "星球分享": "星屿与探索",
    "星球": "星屿与探索",
    "寄售": "作物与菜市",
    "求购": "作物与菜市",
    "米游社": "星屿与探索",
}
BACKGROUND_MIME_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
DEFAULT_BACKGROUNDS = {
    "图鉴与资料": "resources/backgrounds/catalog.webp",
    "作物与菜市": "resources/backgrounds/market-shop.webp",
    "星屿与探索": "resources/backgrounds/island.webp",
    "生物与图鉴": "resources/backgrounds/creatures.webp",
    "攻略": "resources/backgrounds/guide.webp",
}
SECTION_LABELS = {"任务", "每日必做", "注意", "材料", "菜价", "排行榜"}
HELP_SECTIONS = (
    "图鉴与生活",
    "探索与攻略",
    "兑换码与活动",
    "菜市与 AI",
    "星谷社区（只读）",
)
MAX_BACKGROUND_URL_LENGTH = 512
COPYABLE_LABELS = re.compile(r"星空码|兑换码|\bcode\b", re.IGNORECASE)
COPYABLE_CODE = re.compile(
    r"(?:星空码|兑换码|code)\s*[:：]?\s*([A-Za-z0-9_-]+)",
    re.IGNORECASE,
)
META_LINE = re.compile(r"^(?:来源|资料来源|核对日期|适用版本|原文|社区参考帖)\s*[：:]")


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
    include_copyable: bool = False,
    copyable: bool = False,
) -> str:
    """Format query output, optionally placing copyable fields after inline art."""
    images = images or {}
    lines: list[str] = []
    copy_fields: list[tuple[str, str]] = []
    for line in _safe_text(text).splitlines():
        stripped = line.strip()
        if not stripped:
            lines.append("")
        elif stripped in headings:
            lines.extend(("", f"## {_markdown_escape(stripped)}", ""))
            for title, url, is_icon in images.get(stripped, ()):
                size = " #80px #80px" if is_icon else " #360px"
                lines.extend((f"![{_markdown_escape(title)}{size}]({url})", ""))
        elif stripped in HELP_SECTIONS:
            lines.extend(("", f"### {_markdown_escape(stripped)}", ""))
        elif stripped in {"任务", "每日必做", "注意", "材料", "菜价", "排行榜"}:
            lines.append(f"**{_markdown_escape(stripped)}**")
        elif match := re.match(r"^(\d+)\.\s+(.+)$", stripped):
            lines.append(f"{match[1]}. {_markdown_escape(match[2])}")
        elif "：" in stripped:
            label, value = stripped.split("：", 1)
            if copyable and COPYABLE_LABELS.search(label):
                match = re.search(
                    r"(?:星空码|兑换码|code)\s*[:：]?\s*([A-Za-z0-9_-]+)",
                    value,
                    re.IGNORECASE,
                )
                if match:
                    code = match[1]
                    copy_fields.append((label, code))
                    lines.append(
                        f"**{_markdown_escape(label)}：** `{_markdown_escape(code)}`"
                    )
                    continue
            lines.append(f"**{_markdown_escape(label)}：** {_markdown_escape(value)}")
        elif copyable and (
            match := re.search(r"(星空码|兑换码)\s*([A-Za-z0-9_-]+)", stripped)
        ):
            code = match[2]
            copy_fields.append((match[1], code))
            lines.append(
                _markdown_escape(stripped[: match.start()])
                + f"**{match[1]}** `{_markdown_escape(code)}`"
            )
        else:
            lines.append(_markdown_escape(stripped))
    if include_copyable and copy_fields:
        lines.extend(("", "**可复制**"))
        lines.extend(f"`{_markdown_escape(value)}`" for _, value in copy_fields)
    return "\n".join(lines).strip()


def _has_copyable_code(text: str) -> bool:
    return any(
        "：" in line
        and re.search(r"星空码|兑换码|\bcode\b", line.split("：", 1)[0], re.IGNORECASE)
        for line in text.splitlines()
    )


def background_url(value: object) -> str:
    """Return the normalized https URL for a remote background, else an empty string."""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if not text or len(text) > MAX_BACKGROUND_URL_LENGTH:
        return ""
    if any(char.isspace() or char in '<>"\\' for char in text):
        return ""
    try:
        url = urlsplit(text)
    except ValueError:
        return ""
    host = (url.hostname or "").casefold().rstrip(".")
    if (
        url.scheme == "https"
        and host
        and "." in host
        and not url.username
        and not url.password
        and host != "localhost"
        and not host.endswith(".local")
        and not re.fullmatch(r"[0-9.]+", host)
    ):
        return text
    return ""


def background_data_url(value: object) -> str:
    """Accept a base64 image data URL that was already fetched for rendering."""
    if not isinstance(value, str):
        return ""
    if re.fullmatch(
        r"data:image/(?:jpeg|png|webp);base64,[A-Za-z0-9+/]+=*", value.strip()
    ):
        return value.strip()
    return ""


def background_file(
    plugin_root: Path, backgrounds: dict[str, str], scene: str
) -> Path | None:
    configured = backgrounds.get(scene, DEFAULT_BACKGROUNDS.get(scene, ""))
    if not isinstance(configured, str) or not configured.strip():
        return None
    if background_url(configured):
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


def image_viewport_height(
    body: str,
    picture_count: int = 0,
    *,
    cover: bool = False,
    landscape: bool = False,
) -> int:
    """Estimate a full-page screenshot height while accounting for layout columns."""
    lines = [line.strip() for line in _safe_text(body).splitlines() if line.strip()]
    short_landscape = len(body) <= 360 and 0 < picture_count <= 4 and not cover
    landscape = landscape or short_landscape
    chars_per_line = 20 if landscape else 30
    wrapped = sum(
        max(1, (len(line) + chars_per_line - 1) // chars_per_line) for line in lines
    )
    text_height = wrapped * 56 + len(lines) * 17
    columns = 2 if landscape else 6
    rows = (max(0, picture_count) + columns - 1) // columns
    gallery_height = (
        0
        if short_landscape or (len(body) > 600 and landscape)
        else rows * (150 if landscape else 174) + (28 if rows else 0)
    )
    cover_height = 220 if cover else 0
    return min(6200, max(480, 180 + text_height + gallery_height + cover_height))


def _card_title(body_lines: list[str], fallback: str) -> tuple[str, str | None]:
    explicit_index = next(
        (i for i, line in enumerate(body_lines[:4]) if line.strip().startswith("# ")),
        None,
    )
    if explicit_index is not None:
        line = body_lines[explicit_index]
        return line.strip()[2:].strip()[:120] or fallback or "查询结果", line
    return fallback or "查询结果", None


def image_document(
    title: str,
    body: str,
    background: Path | str | None,
    branding: Path | None = None,
    cover: Path | None = None,
    cover_is_icon: bool = False,
    pictures: tuple[tuple[str, Path], ...] = (),
) -> str:
    """Build a readable card with a content-aware orientation and complete text."""
    gallery = []
    for name, path in pictures[:5]:
        if url := image_data_url(path, max_bytes=512 * 1024):
            style = "illustration" if path.parent.name == "guide-cards" else "item-icon"
            gallery.append(
                f'<figure class="{style}"><img src="{url}" alt="" />'
                f"<figcaption>{html.escape(name)}</figcaption></figure>"
            )
    safe_lines = _safe_text(body).splitlines()
    title_text, remove_marker = _card_title(safe_lines, title)
    body_lines = safe_lines.copy()
    if remove_marker and remove_marker in body_lines:
        body_lines.remove(remove_marker)
    blocks = []
    for raw in body_lines:
        line = raw.strip()
        if not line:
            continue
        if line in HELP_SECTIONS or line == "花卉与杂交" or line in SECTION_LABELS:
            blocks.append(f'<h2 class="section-title">{html.escape(line)}</h2>')
        elif step := re.fullmatch(r"(\d+)\.\s+(.+)", line):
            blocks.append(
                f'<p class="step"><span>{step[1]}</span><span>{html.escape(step[2])}</span></p>'
            )
        elif "：" in line:
            label, value = line.split("：", 1)
            blocks.append(
                f'<p class="field"><strong>{html.escape(label)}：</strong>'
                f"<span>{html.escape(value)}</span></p>"
            )
        else:
            blocks.append(f"<p>{html.escape(line)}</p>")
    icon = image_data_url(branding, max_bytes=256 * 1024)
    banner = image_data_url(cover, max_bytes=512 * 1024)
    banner_class = "cover icon-cover" if cover_is_icon else "cover"
    if isinstance(background, str):
        background_url = background_data_url(background)
    else:
        background_url = image_data_url(background)
    background_css = "background-color:#263d30;"
    if background_url:
        background_css += (
            "background-image:linear-gradient(180deg,rgba(15,34,27,.19),"
            f'rgba(15,34,27,.40)),url("{background_url}");'
            "background-repeat:no-repeat;background-position:center center;"
            "background-size:cover;"
        )
    short_landscape = len(body) <= 360 and 0 < len(gallery) <= 4 and not banner
    text_heavy = len(body) > 600
    landscape = short_landscape and not text_heavy
    layout = "landscape" if landscape else "portrait"
    height = image_viewport_height(
        body, len(gallery), cover=bool(banner), landscape=landscape
    )
    if short_landscape:
        height = max(height, 500)
    gallery_html = (
        '<aside class="gallery">' + "".join(gallery) + "</aside>" if gallery else ""
    )
    body_html = '<section class="copy">' + "".join(blocks) + "</section>"
    content = body_html + gallery_html if landscape else gallery_html + body_html
    return textwrap.dedent(
        f"""\\
        <!doctype html>
        <html lang="zh-CN"><head><meta charset="utf-8">
        <meta name="viewport" content="width={IMAGE_WIDTH},height={height},initial-scale=1">
        <style>
        *{{box-sizing:border-box}}
        html,body{{width:{IMAGE_WIDTH}px;min-height:{height}px;margin:0}}
        html{{background-color:#263d30}}
        body{{padding:24px;color:#fff;{background_css}
        font-family:'Noto Sans CJK SC','Noto Sans SC','Microsoft YaHei',sans-serif}}
        main{{min-height:{height - 48}px;padding:28px 34px;border-radius:20px;background:#132d28f2}}
        header{{display:flex;align-items:center;gap:16px;margin:0 0 16px}}
        .heading{{flex:1;min-width:0}}
        h1{{margin:0;font-size:44px;line-height:1.2;overflow-wrap:anywhere}}
        .subtitle{{margin:5px 0 0;color:#c9ddc4;font-size:20px;line-height:1.35;overflow-wrap:anywhere}}
        .brand{{flex:none;width:54px;height:54px;object-fit:cover;border-radius:13px}}
        .cover{{display:block;width:100%;height:180px;object-fit:cover;border-radius:13px;margin:10px 0 16px}}
        .icon-cover{{height:260px;object-fit:contain;background:#ffffff12;padding:18px}}
        .content{{display:grid;grid-template-columns:minmax(0,1fr);min-width:0}}
        .landscape .content{{grid-template-columns:minmax(0,1fr) 290px;gap:22px;align-items:start}}
        .text-heavy .content{{grid-template-columns:minmax(0,1fr);gap:0}}
        .copy{{min-width:0;max-width:100%;overflow-wrap:anywhere}}
        p{{max-width:100%;margin:0 0 10px;font-size:28px;line-height:1.45;overflow-wrap:anywhere;word-break:break-word}}
        .field{{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:4px 8px}}
        .field strong{{color:#d8edc6}}
        .section-title{{margin:16px 0 8px;padding-top:9px;border-top:1px solid #ffffff30;color:#d8edc6;font-size:25px}}
        .step{{display:grid;grid-template-columns:36px minmax(0,1fr);gap:10px;padding:9px 12px;border-radius:10px;background:#ffffff12}}
        .step span:first-child{{text-align:center;border-radius:7px;background:#c4dfaa;color:#203528;font-weight:700}}
        .gallery{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));align-content:start;gap:10px;margin:0 0 16px;min-width:0}}
        figure{{min-width:0;margin:0;padding:8px 5px;border-radius:11px;text-align:center;background:#ffffff12;overflow:hidden}}
        figure img{{display:block;width:76px;height:76px;object-fit:contain;margin:0 auto 5px}}
        figcaption{{font-size:17px;line-height:1.3;overflow-wrap:anywhere;word-break:break-word}}
        .illustration{{grid-column:span 2}}
        .illustration img{{width:100%;height:112px;object-fit:cover;border-radius:7px}}
        .landscape .gallery{{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}}
        .text-heavy .gallery{{grid-template-columns:1fr;gap:7px}}
        .text-heavy figure img{{width:62px;height:62px}}
        </style></head><body><main class="{layout}{" text-heavy" if text_heavy else ""}">
        <header><div class="heading"><h1>{html.escape(title_text)}</h1></div>{f'<img class="brand" src="{icon}" alt="" />' if icon else ""}</header>
        {f'<img class="{banner_class}" src="{banner}" alt="" />' if banner else ""}
        <div class="content">{content}</div></main></body></html>
        """
    )
