"""Regenerate the downloadable guide-card PNGs (requires Pillow and a CJK font)."""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parents[1] / "resources"
WIDTH = 800
PAD = 46
WRAP_WIDTH = WIDTH - 2 * PAD


def wrap(draw, text, font, max_width):
    lines, line = [], ""
    for char in text:
        if line and draw.textlength(line + char, font=font) > max_width:
            lines.append(line)
            line = ""
        line += char
    if line:
        lines.append(line)
    return lines


def make_card(row, fonts, icon, cover, index):
    title, summary, step_title, detail, note = fonts
    test = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    summary_lines = wrap(test, row["summary"], summary, WRAP_WIDTH)
    steps = [
        (
            wrap(test, step["title"], step_title, WRAP_WIDTH - 98),
            wrap(test, step["detail"], detail, WRAP_WIDTH - 98),
        )
        for step in row["posterSteps"]
    ]
    source = row["source"]
    footer = wrap(test, f"来源：{source['site']} · {source['scope']}", note, WRAP_WIDTH)
    overview_h = len(summary_lines) * 34
    steps_h = [34 + len(head) * 30 + len(lines) * 30 for head, lines in steps]
    height = 302 + overview_h + sum(h + 12 for h in steps_h) + len(footer) * 27 + 94
    image = Image.new("RGB", (WIDTH, height), "#162f29")
    image.paste(cover, (0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        (24, 125, WIDTH - 24, height - 23), radius=30, fill="#f2f6e8"
    )
    image.paste(icon, (WIDTH - 103, 27), icon)
    draw.text(
        (PAD, 51),
        "星布谷地 · 种星小抄",
        fill="white",
        font=step_title,
        stroke_width=2,
        stroke_fill="#234435",
    )
    draw.text(
        (PAD, 152), f"{index:02} / {row['category']}", fill="#46634c", font=detail
    )
    draw.text((PAD, 190), row["name"], fill="#17382c", font=title)
    y = 257
    for line in summary_lines:
        draw.text((PAD, y), line, fill="#274b38", font=summary)
        y += 34
    y += 18
    for idx, ((head_lines, lines), block_height) in enumerate(
        zip(steps, steps_h, strict=True), 1
    ):
        draw.rounded_rectangle(
            (PAD, y, WIDTH - PAD, y + block_height), radius=16, fill="#e2ead7"
        )
        draw.ellipse((PAD + 16, y + 15, PAD + 53, y + 52), fill="#426b52")
        draw.text((PAD + 35, y + 34), str(idx), fill="white", font=note, anchor="mm")
        ty = y + 14
        for line in head_lines:
            draw.text((PAD + 68, ty), line, fill="#183a2c", font=step_title)
            ty += 30
        for line in lines:
            draw.text((PAD + 68, ty), line, fill="#345242", font=detail)
            ty += 30
        y += block_height + 12
    y += 12
    draw.line((PAD, y, WIDTH - PAD, y), fill="#a5bba4", width=2)
    y += 15
    for line in footer:
        draw.text((PAD, y), line, fill="#40594a", font=note)
        y += 27
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--font", required=True, type=Path, help="A Simplified Chinese TTF/TTC font"
    )
    parser.add_argument(
        "--font-index", default=0, type=int, help="Font face index for a TTC"
    )
    args = parser.parse_args()
    fonts = tuple(
        ImageFont.truetype(str(args.font), size, index=args.font_index)
        for size in (43, 26, 24, 22, 18)
    )
    with Image.open(ROOT / "branding/planet-app-icon.png") as im:
        icon = ImageOps.fit(im.convert("RGBA"), (58, 58))
    mask = Image.new("L", icon.size)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, 57, 57), radius=13, fill=255)
    icon.putalpha(mask)
    with Image.open(ROOT / "branding/planet-apk-cover.jpg") as im:
        cover = ImageOps.fit(im.convert("RGB"), (WIDTH, 190), centering=(0.5, 0.4))
    cover = Image.blend(cover, Image.new("RGB", cover.size, "#173a2c"), 0.25)
    rows = json.loads((ROOT / "data/game-reference.json").read_text(encoding="utf-8"))[
        "items"
    ]
    dst = ROOT / "guide-cards"
    dst.mkdir(exist_ok=True)
    for index, row in enumerate(rows, 1):
        image = make_card(row, fonts, icon, cover, index)
        image.save(dst / f"{row['card']}.png", optimize=True)
    print(f"Generated {len(rows)} cards in {dst}")


if __name__ == "__main__":
    main()
