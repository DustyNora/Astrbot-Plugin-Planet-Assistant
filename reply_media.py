"""Bundled artwork and QQ Official Markdown media."""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlsplit

from astrbot.api.event import filter

from .rendering import BACKGROUND_MIME_TYPES

QQ_PLATFORMS = {"qq_official", "qq_official_webhook"}
QUERY_BUTTON_ID = "planet_assistant.query"
MAX_QQ_ATTACHMENTS = 3
MAX_REPLY_IMAGES = 5
HASHED_ICON_URL = re.compile(r"/sha256/([a-f0-9]{64})\.png$")
LOCAL_ICON = re.compile(r"[a-f0-9]{64}\.webp")
QQ_IMAGE_URL = re.compile(r"https?://[^\s<>\"']+")
ASSET_REPOSITORY = "DustyNora/planet-assistant-assets"
ASSET_REVISION = "c572ad042198748400dc5b81c09e669274754705"
ASSET_BASE_URL = (
    f"https://raw.githubusercontent.com/{ASSET_REPOSITORY}/{ASSET_REVISION}/resources"
)


@dataclass(frozen=True)
class ReplyImage:
    title: str
    path: Path


@dataclass(frozen=True)
class ReplyButton:
    label: str
    query: str


def load_icon_manifest(resources: Path) -> dict[str, str]:
    try:
        data = json.loads((resources / "img-manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def local_icon(
    resources: Path, manifest: dict[str, str], name: str, *urls: object
) -> Path | None:
    for url in urls:
        if isinstance(url, str) and (match := HASHED_ICON_URL.search(url)):
            # The bundled WebP keeps the source PNG hash, including for homonyms.
            path = resources / "img" / f"{match[1]}.webp"
            return path if path.is_file() else None
    filename = manifest.get(name, "")
    if isinstance(filename, str) and LOCAL_ICON.fullmatch(filename):
        path = resources / "img" / filename
        return path if path.is_file() else None
    return None


def source_link(value: object) -> str:
    if not isinstance(value, str) or len(value.encode("utf-8")) > 1024:
        return ""
    if any(char.isspace() or char in '<>"\\' for char in value):
        return ""
    try:
        url = urlsplit(value)
        if (
            url.scheme == "https"
            and url.hostname
            and not url.username
            and not url.password
        ):
            return value
    except ValueError:
        pass
    return ""


def qq_button_row(button: ReplyButton | None, link: str):
    if button is None and not link:
        return None
    try:
        from astrbot.api.message_components import ActionRow, Button
    except ImportError:
        return None

    buttons = []
    if button and callable(getattr(filter, "button_action", None)):
        buttons.append(
            Button(
                id=QUERY_BUTTON_ID,
                label=button.label,
                action=Button.CallbackAction(data=button.query),
                style=Button.Style.PRIMARY,
            )
        )
    if link:
        buttons.append(
            Button(
                id="planet_assistant.source",
                label="打开原文",
                action=Button.UrlAction(url=link),
            )
        )
    return (
        ActionRow(
            buttons=buttons, action_timeout=3600, fallback_text="请使用文字指令。"
        )
        if buttons
        else None
    )


def _asset_url(path: Path, resources: Path, base_url: str) -> str:
    relative = path.resolve().relative_to(resources)
    safe_path = "/".join(quote(part, safe="-._~") for part in relative.parts)
    return f"{base_url}/{safe_path}"


class AssetLinker:
    """Resolve images as Base64 or URLs from this project's public asset repository."""

    def __init__(self, resources: Path, mode: str = "url"):
        self.resources = resources.resolve()
        self.base_url = ASSET_BASE_URL
        self.mode = mode

    def references(self, event, images: tuple[ReplyImage, ...]) -> dict[Path, str]:
        references = {}
        for picture in images[:5]:
            if self.mode == "base64":
                mime = BACKGROUND_MIME_TYPES.get(picture.path.suffix.lower())
                if not mime:
                    continue
                try:
                    raw = picture.path.read_bytes()
                except OSError:
                    continue
                if len(raw) > 1024 * 1024:
                    continue
                encoded = base64.b64encode(raw).decode("ascii")
                references[picture.path] = f"data:{mime};base64,{encoded}"
                continue
            try:
                references[picture.path] = _asset_url(
                    picture.path, self.resources, self.base_url
                )
            except (OSError, ValueError):
                continue
        return references
