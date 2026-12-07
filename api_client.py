from __future__ import annotations

import json
from typing import Any

try:
    import aiohttp
except ImportError:  # Offline queries can still run without aiohttp.
    aiohttp = None

USER_AGENT = "PlanetAssistant-AstrBot/0.1.0 (+https://github.com/DustyNora/Astrbot-Plugin-Planet-Assistant)"
MAX_RESPONSE_BYTES = 4 * 1024 * 1024


class PlanetApiError(RuntimeError):
    """A data source could not return a usable response."""


class PlanetHttpError(PlanetApiError):
    def __init__(self, status: int):
        super().__init__(f"API returned HTTP {status}")
        self.status = status


class JsonHttpClient:
    """Bounded async JSON transport shared by the read-only API clients."""

    def __init__(self, timeout: float = 8.0):
        self.timeout = timeout
        self._session: aiohttp.ClientSession | None = None

    def _get_session(self) -> aiohttp.ClientSession:
        if aiohttp is None:
            raise PlanetApiError("aiohttp is unavailable in this AstrBot runtime")
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self.timeout),
                headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                cookie_jar=aiohttp.DummyCookieJar(),
            )
        return self._session

    async def _get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        session = self._get_session()
        try:
            async with session.get(
                url, params=params, headers=headers, allow_redirects=False
            ) as response:
                if not 200 <= response.status < 300:
                    raise PlanetHttpError(response.status)
                if (response.content_length or 0) > MAX_RESPONSE_BYTES:
                    raise PlanetApiError("API response exceeds the size limit")
                raw = bytearray()
                # read(n) may return before EOF; enforce the cap throughout streaming.
                async for chunk in response.content.iter_chunked(64 * 1024):
                    if len(raw) + len(chunk) > MAX_RESPONSE_BYTES:
                        raise PlanetApiError("API response exceeds the size limit")
                    raw.extend(chunk)
                try:
                    return json.loads(raw)
                except (ValueError, RecursionError) as exc:
                    raise PlanetApiError("API returned invalid JSON") from exc
        except PlanetApiError:
            raise
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise PlanetApiError(f"API request failed: {type(exc).__name__}") from exc

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None


class PlanetApiClient(JsonHttpClient):
    """Client for the plugin's public, read-only community requests."""

    def __init__(
        self, base_url: str = "https://xbgd.sanha2333.cn/api", timeout: float = 8.0
    ):
        super().__init__(timeout)
        self.base_url = base_url.rstrip("/")

    async def get_json(
        self, endpoint: str, *, params: dict[str, Any] | None = None
    ) -> Any:
        parts = endpoint.split("/")
        if not all(
            part and part.isascii() and part.replace("-", "").isalnum()
            for part in parts
        ):
            raise ValueError("endpoint must be a relative API path")
        return await self._get_json(f"{self.base_url}/{endpoint}", params=params)
