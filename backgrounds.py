"""Scene backgrounds: bundled artwork, local files, or a custom https image URL."""

from __future__ import annotations

import base64
import time
from pathlib import Path

from .api_client import USER_AGENT
from .rendering import (
    DEFAULT_BACKGROUNDS,
    background_file,
    background_url,
    image_data_url,
)

try:
    import aiohttp
except ImportError:  # Queries still work without aiohttp; remote art is skipped.
    aiohttp = None

MAX_BACKGROUND_BYTES = 5 * 1024 * 1024
BACKGROUND_TIMEOUT = 8.0
CACHE_SECONDS = 600
CACHE_ENTRIES = 8
REMOTE_TYPES = {
    "image/jpeg": "data:image/jpeg;base64,",
    "image/png": "data:image/png;base64,",
    "image/webp": "data:image/webp;base64,",
}
_cache: dict[str, tuple[float, str]] = {}


def clear_background_cache() -> None:
    _cache.clear()


def _cached(url: str) -> str:
    entry = _cache.get(url)
    if entry is None:
        return ""
    expires, data = entry
    if expires <= time.monotonic():
        _cache.pop(url, None)
        return ""
    return data


def _remember(url: str, data: str) -> None:
    _cache[url] = (time.monotonic() + CACHE_SECONDS, data)
    while len(_cache) > CACHE_ENTRIES:
        oldest = min(_cache, key=lambda key: _cache[key][0])
        _cache.pop(oldest, None)


async def fetch_background(url: str) -> str:
    """Download a bounded image over https and return it as a data URL."""
    if aiohttp is None or not background_url(url):
        return ""
    try:
        timeout = aiohttp.ClientTimeout(total=BACKGROUND_TIMEOUT)
        async with (
            aiohttp.ClientSession(
                timeout=timeout,
                headers={"User-Agent": USER_AGENT, "Accept": "image/*"},
                cookie_jar=aiohttp.DummyCookieJar(),
            ) as session,
            session.get(url, allow_redirects=True, max_redirects=3) as resp,
        ):
            if resp.status != 200:
                return ""
            if resp.url.scheme != "https":
                return ""
            content_type = resp.headers.get("Content-Type") or ""
            prefix = REMOTE_TYPES.get(content_type.split(";")[0].strip().lower())
            if not prefix:
                return ""
            if (resp.content_length or 0) > MAX_BACKGROUND_BYTES:
                return ""
            raw = bytearray()
            async for chunk in resp.content.iter_chunked(64 * 1024):
                if len(raw) + len(chunk) > MAX_BACKGROUND_BYTES:
                    return ""
                raw.extend(chunk)
    except (aiohttp.ClientError, TimeoutError, ValueError, OSError):
        return ""
    if not raw:
        return ""
    return prefix + base64.b64encode(bytes(raw)).decode("ascii")


async def resolve_background_url(url: str) -> str:
    """Return a cached data URL for an https background, or an empty string."""
    normalized = background_url(url)
    if not normalized:
        return ""
    if data := _cached(normalized):
        return data
    data = await fetch_background(normalized)
    if data:
        _remember(normalized, data)
    return data


async def scene_background(
    plugin_root: Path, backgrounds: dict[str, str], scene: str
) -> str:
    """Return the background data URL for a scene, or an empty string."""
    configured = backgrounds.get(scene, DEFAULT_BACKGROUNDS.get(scene, ""))
    if not isinstance(configured, str) or not configured.strip():
        return ""
    if url := background_url(configured):
        if data := await resolve_background_url(url):
            return data
        # A broken remote link falls back to the bundled recommended artwork.
        return image_data_url(background_file(plugin_root, DEFAULT_BACKGROUNDS, scene))
    image = background_file(plugin_root, {scene: configured}, scene)
    if image is None:
        # A saved path from another install may not exist here; keep the card usable.
        image = background_file(plugin_root, DEFAULT_BACKGROUNDS, scene)
    return image_data_url(image)


__all__ = [
    "clear_background_cache",
    "fetch_background",
    "resolve_background_url",
    "scene_background",
]
