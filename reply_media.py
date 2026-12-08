"""Bundled artwork and QQ Official Markdown media."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

import aiohttp
from astrbot.api import logger
from astrbot.api.event import filter

from .rendering import BACKGROUND_MIME_TYPES

QQ_PLATFORMS = {"qq_official", "qq_official_webhook"}
QUERY_BUTTON_ID = "planet_assistant.query"
MAX_QQ_ATTACHMENTS = 3
MAX_REPLY_IMAGES = 8
HASHED_ICON_URL = re.compile(r"/sha256/([a-f0-9]{64})\.png$")
LOCAL_ICON = re.compile(r"[a-f0-9]{64}\.webp")
QQ_IMAGE_URL = re.compile(r"qqbot-media://image/v1/[A-Za-z0-9_%~.\-]+={0,2}")
_QQ_IMAGE_TTL = 89 * 86400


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
    return ActionRow(buttons=buttons, action_timeout=3600) if buttons else None


class QQMarkdownImages:
    """Cache references to QQ's bot-scoped uploads of bundled images."""

    def __init__(self):
        self._lock = asyncio.Lock()
        self._urls: dict[tuple[str, str], tuple[str, float]] = {}
        self._retry_after: dict[str, float] = {}

    async def references(
        self, event, images: tuple[ReplyImage, ...]
    ) -> dict[Path, str]:
        api = getattr(getattr(event, "bot", None), "api", None)
        http = getattr(api, "_http", None)
        if not images or not callable(getattr(http, "request", None)):
            return {}
        try:
            from botpy.http import Route
        except ImportError:
            return {}

        class MediaRoute(Route):
            DOMAIN = "api.bot.qq.com"

        get_bot_id = getattr(event, "get_self_id", None)
        bot_id = str(get_bot_id() or "") if callable(get_bot_id) else ""
        if not bot_id:
            return {}
        references = {}
        try:
            async with asyncio.timeout(10):
                async with self._lock:
                    for picture in images[:5]:
                        key = bot_id, str(picture.path)
                        if (cached := self._urls.get(key)) and monotonic() < cached[1]:
                            references[picture.path] = cached[0]
                        elif monotonic() >= self._retry_after.get(bot_id, 0):
                            try:
                                url = await self._upload(http, MediaRoute, picture.path)
                            except Exception as exc:  # noqa: BLE001 - SDK errors vary by version.
                                self._retry_after[bot_id] = monotonic() + 60
                                logger.warning(
                                    "Planet Assistant QQ media upload failed: %s",
                                    type(exc).__name__,
                                )
                                continue
                            if url:
                                self._urls[key] = (url, monotonic() + _QQ_IMAGE_TTL)
                                references[picture.path] = url
        except TimeoutError:
            self._retry_after[bot_id] = monotonic() + 60
        return references

    @staticmethod
    async def _upload(request, route, path: Path) -> str:
        with path.open("rb") as file:
            data = file.read(10 * 1024 * 1024 + 1)
        mime = BACKGROUND_MIME_TYPES.get(path.suffix.lower())
        if not mime or not data or len(data) > 10 * 1024 * 1024:
            return ""
        md5 = hashlib.md5(data, usedforsecurity=False).hexdigest()
        prepared = await request.request(
            route("POST", "/v2/media-images/prepare"),
            json={
                "file_name": path.name,
                "file_size": len(data),
                "content_type": mime,
                "md5": md5,
                "sha1": hashlib.sha1(data, usedforsecurity=False).hexdigest(),
            },
        )
        url = prepared["presigned_url"]
        upload = urlsplit(url)
        if (
            upload.scheme != "https"
            or not (upload.hostname or "").endswith(".myqcloud.com")
            or upload.username is not None
            or upload.password is not None
            or upload.port not in (443, None)
        ):
            raise ValueError("Invalid QQ media upload URL")
        async with (
            aiohttp.ClientSession() as session,
            session.put(
                url, data=data, headers={"Content-Type": mime}, allow_redirects=False
            ) as response,
        ):
            if not 200 <= response.status < 300:
                raise ValueError("QQ media upload failed")
            if response.headers.get("ETag", "").strip('"').lower() != md5:
                raise ValueError("QQ media upload checksum mismatch")
        completed = await request.request(
            route("POST", "/v2/media-images/complete"),
            json={"upload_id": prepared["upload_id"], "md5": md5},
        )
        reference = completed.get("url", "")
        return (
            reference
            if isinstance(reference, str) and QQ_IMAGE_URL.fullmatch(reference)
            else ""
        )
