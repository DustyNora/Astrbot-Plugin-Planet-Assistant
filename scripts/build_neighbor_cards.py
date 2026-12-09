"""Build original neighbor cards; uses local game art, never copies TapTap images."""

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
WIDTH = 900
PAD = 44


def wrap(draw, text, font, width):
    result, line = [], ""
    for char in str(text):
        if line and draw.textlength(line + char, font=font) > width:
            result.append(line)
            line = ""
        line += char
    if line:
        result.append(line)
    return result


def make_card(row, fonts):
    title, header, body, small = fonts
    canvas = Image.new("RGB", (1, 1))
    measure = ImageDraw.Draw(canvas)
    gifts = [
        gift.strip()
        for gift in row.get("giftGuide", {}).get("喜爱", "").split("、")
        if gift.strip()
    ]
    intro = row.get("intro_text") or row.get("intro_title") or "种星日常里的友邻故事。"
    intro = " ".join(intro.split())
    intro_lines = wrap(measure, intro, body, WIDTH - 2 * PAD - 48)
    gift_lines = [wrap(measure, gift, small, 215) for gift in gifts[:6]]
    height = 600 + len(intro_lines) * 38 + ((len(gift_lines) + 2) // 3) * 144
    image = Image.new("RGB", (WIDTH, height), "#fffbee")
    d = ImageDraw.Draw(image)
    d.rounded_rectangle(
        (12, 12, WIDTH - 12, height - 12),
        radius=37,
        fill="#fffbee",
        outline="#77a99b",
        width=9,
    )
    d.rounded_rectangle((30, 30, WIDTH - 30, 220), radius=30, fill="#e6f0dc")
    d.text((PAD, 50), "星布谷地  ·  友邻手帐", fill="#527b70", font=header)
    d.rounded_rectangle((PAD, 105, PAD + 190, 150), radius=22, fill="#f2d878")
    d.text((PAD + 15, 108), row.get("job", "友邻档案")[:12], fill="#765e26", font=small)
    d.text(
        (PAD, 160),
        row["name"],
        fill="#326b61",
        font=title,
        stroke_width=1,
        stroke_fill="#f8f2d5",
    )
    facts = " · ".join(x for x in (row.get("origin"), row.get("birthday")) if x)
    d.text((PAD, 220), facts or "一位等待了解的友邻", fill="#5f786c", font=body)
    lines = wrap(d, intro, body, WIDTH - 2 * PAD)
    y = 276
    for line in lines:
        d.text((PAD, y), line, fill="#35493d", font=body)
        y += 38
    y += 20
    sections = [("送礼偏好 · 游戏内资料摘录", "favor"), ("原帖用途", "reference")]
    d.rounded_rectangle(
        (PAD - 8, y, WIDTH - PAD + 8, y + 56), radius=22, fill="#f3d978"
    )
    d.text((PAD + 10, y + 7), sections[0][0], fill="#584a24", font=header)
    y += 72
    card_h = 128
    for i, gift in enumerate(gifts[:6]):
        col, row_i = i % 3, i // 3
        x = PAD + col * 270
        yy = y + row_i * (card_h + 14)
        d.rounded_rectangle(
            (x, yy, x + 246, yy + card_h),
            radius=20,
            fill="#f2efdc",
            outline="#ded8bd",
            width=2,
        )
        lines = wrap(d, gift, small, 210)
        for j, line in enumerate(lines[:3]):
            d.text((x + 18, yy + 24 + j * 32), line, fill="#3a5847", font=small)
    y += ((len(gifts[:6]) + 2) // 3) * (card_h + 14) + 28
    d.rounded_rectangle(
        (PAD - 8, y, WIDTH - PAD + 8, y + 56), radius=22, fill="#e3edda"
    )
    d.text((PAD + 10, y + 7), "来源与核对范围", fill="#416e5b", font=header)
    y += 72
    url = f"https://www.taptap.cn/moment/{row['postId']}"
    lines = wrap(d, f"TapTap 社区参考帖：{url}", small, WIDTH - 2 * PAD)
    for line in lines:
        d.text((PAD, y), line, fill="#54695a", font=small)
        y += 28
    scope = "角色文字资料来自随包社区汇编；礼物与能力未逐项经官网核验。以游戏当前版本为准。卡片布局为原创，未使用社区原图。"
    for line in wrap(d, scope, small, WIDTH - 2 * PAD):
        d.text((PAD, y), line, fill="#54695a", font=small)
        y += 28
    return image.crop((0, 0, WIDTH, min(height, y + PAD)))


def main():
    font_path = Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")
    if not font_path.is_file():
        font_path = Path(
            ".cache/planet-deps/extracted/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
        )
    fonts = tuple(
        ImageFont.truetype(str(font_path), size, index=0) for size in (52, 28, 25, 22)
    )
    neighbors = json.loads(
        (ROOT / "resources/data-full/neighbors.json").read_text(encoding="utf-8")
    )["items"]
    notes = json.loads(
        (ROOT / "resources/data/taptap-reference.json").read_text(encoding="utf-8")
    )["items"]
    posts = {
        item["subject"]: item["id"].removeprefix("taptap-neighbor-")
        for item in notes
        if item.get("entryType") == "portrait"
    }
    out = ROOT / "resources/guide-cards"
    out.mkdir(exist_ok=True)
    count = 0
    for row in neighbors:
        if row["name"] not in posts:
            continue
        card = make_card({**row, "postId": posts[row["name"]]}, fonts)
        card.save(
            out / f"neighbor-{posts[row['name']]}.webp",
            format="WEBP",
            quality=80,
            method=4,
        )
        count += 1
    print(f"Built {count} original neighbor cards")


if __name__ == "__main__":
    main()
