"""Read and refresh bounded snapshots of fixed, public Petit Planet sources."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import Any

from astrbot.api import logger

from .codex_sync import ENDPOINTS as CODEX_ENDPOINTS
from .codex_sync import PublicCodexClient

try:
    import aiohttp
except ImportError:  # Keep the bundled data usable without network dependencies.
    aiohttp = None

MAX_PAGE_BYTES = 1_500_000
TIMEOUT_SECONDS = 12
MIN_REFRESH_MINUTES = 1
MAX_REFRESH_MINUTES = 10080
DEFAULT_REFRESH_MINUTES = 60
REFRESH_MODE_KEY = "live_reference_mode"
REFRESH_MINUTES_KEY = "live_reference_refresh_minutes"
DIRECT_ACTIONS = {
    "图鉴": "图鉴",
    "物品": "物品",
    "食材": "食材",
    "菜谱": "菜谱",
    "食谱": "菜谱",
    "友邻": "友邻",
    "好友": "友邻",
    "花卉": "花卉",
    "花": "花卉",
    "杂交": "杂交",
    "花卉杂交": "杂交",
    "作物": "作物",
    "生物": "生物",
    "鱼类": "鱼类",
    "星屿": "星屿",
    "星海": "星海",
    "攻略": "攻略",
    "游戏资料": "游戏资料",
    "站点资料": "站点资料",
    "在线资料": "在线资料",
    "资料来源": "资料来源",
    "搜索": "搜索",
    "列表": "列表",
    "清单": "列表",
    "帮助": "帮助",
    "菜单": "帮助",
    "兑换码": "兑换码",
    "cdk": "兑换码",
    "菜价": "菜价",
    "今日菜价": "菜价",
    "排行": "排行",
    "巨物榜": "排行",
    "格连商店": "格连商店",
    "格连": "格连商店",
    "官方菜价": "官方菜价",
    "官方商店": "官方商店",
    "菜市看板": "菜市看板",
    "好星友市集": "菜市看板",
    "市集": "菜市看板",
    "组队": "组队",
    "联机组队": "组队",
    "邀请码": "邀请码",
    "寄售": "寄售",
    "求购": "求购",
    "星球分享": "星球分享",
    "星球": "星球分享",
    "米游社": "米游社",
}
DIRECT_PREFIX_RE = re.compile(
    "^/("
    + "|".join(map(re.escape, sorted(DIRECT_ACTIONS, key=len, reverse=True)))
    + r")(?=$|[\s\u3400-\u9fff])",
    re.IGNORECASE,
)
NEWS_URL = "https://planet.hoyoverse.com/zh-cn/news"
NEWS_FEED = (
    "https://sg-public-api-static.hoyoverse.com/content_v2_user/app/907f8382b1f64f32/"
    "getContentList?isPreview=0&iChanId={}&iPage=1&iPageSize=8&sLangKey=zh-cn"
)


@dataclass(frozen=True)
class Source:
    name: str
    url: str
    kind: str
    official: bool = False
    link_url: str = ""


# The news page loads its public lists client-side. Read the same anonymous lists.
# Do not add account, telemetry, authentication, or market endpoints here.
GAME8 = Source("Game8 攻略目录", "https://game8.co/games/Petit-Planet", "html")
SOURCES = (
    Source("星布谷地官网首页", "https://planet.hoyoverse.com/zh-cn/", "html", True),
    Source("星布谷地官方公告", NEWS_FEED.format(1280), "news", True, NEWS_URL),
    Source("星布谷地官方活动", NEWS_FEED.format(1278), "news", True, NEWS_URL),
    Source(
        "Petit Planet GitHub 资源索引",
        "https://raw.githubusercontent.com/petitplanet-life/petitplanet-resources/main/README.md",
        "markdown",
        link_url="https://github.com/petitplanet-life/petitplanet-resources",
    ),
    Source("PetitPlanet.life 社区目录", "https://petitplanet.life/", "html"),
    Source("星布谷地在线兑换码", "https://xinggu.i7f.cn/api/redeem-codes", "codex"),
)


def refresh_minutes(value: Any) -> int | None:
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,5}", value.strip()):
        value = int(value)
    if type(value) is int and MIN_REFRESH_MINUTES <= value <= MAX_REFRESH_MINUTES:
        return value
    return None


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _clean(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join("".join(c for c in value if c.isprintable() or c.isspace()).split())


class _TitleParser(HTMLParser):
    """Read headings, omitting scripts, navigation, and article bodies."""

    def __init__(self):
        super().__init__()
        self.ignored: list[str] = []
        self.tag = ""
        self.parts: list[str] = []
        self.titles: list[str] = []
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        if self.ignored:
            if tag in {
                "script",
                "style",
                "noscript",
                "svg",
                "iframe",
                "nav",
                "footer",
                "template",
            }:
                self.ignored.append(tag)
            return
        if tag in {
            "script",
            "style",
            "noscript",
            "svg",
            "iframe",
            "nav",
            "footer",
            "template",
        }:
            self.ignored.append(tag)
        elif tag in {"title", "h1", "h2", "h3"}:
            if self.tag:
                self.depth += 1
            else:
                self.tag = tag
                self.parts = []

    def handle_endtag(self, tag):
        if self.ignored:
            if tag == self.ignored[-1]:
                self.ignored.pop()
        elif tag in {"title", "h1", "h2", "h3"}:
            if self.depth:
                self.depth -= 1
            elif self.tag == tag:
                self.tag = ""
                if title := _clean("".join(self.parts)):
                    self.titles.append(title[:140])

    def handle_data(self, data):
        if not self.ignored and self.tag:
            self.parts.append(data)


def _record(
    source: Source,
    title: str,
    checked: str,
    *,
    url: str = "",
    topics: tuple[str, ...] = (),
    date: str = "",
    **extra: Any,
) -> dict[str, Any]:
    return {
        "name": title,
        "aliases": [source.name, "在线资料", "实时资料"],
        "category": "官方来源" if source.official else "社区来源",
        "topics": topics,
        "date": date,
        "source": {"site": source.name, "url": url or source.link_url or source.url},
        "official": source.official,
        "online": True,
        "checkedAt": checked,
        **extra,
    }


def parse_live_page(source: Source, body: str) -> list[dict[str, Any]]:
    if source not in SOURCES:
        raise ValueError("未知来源")
    checked = _now()
    if source.kind == "news":
        payload = json.loads(body)
        if not isinstance(payload, dict) or payload.get("retcode") != 0:
            raise ValueError("公告接口未返回成功")
        data = payload.get("data")
        entries = data.get("list") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            raise ValueError("公告列表格式已变化")
        rows = []
        for entry in entries[:8]:
            if not isinstance(entry, dict):
                continue
            title = _clean(entry.get("sTitle"))[:140]
            detail = str(entry.get("iInfoId"))
            if title and re.fullmatch(r"[0-9]{1,12}", detail):
                date = _clean(entry.get("dtStartTime"))[:10]
                rows.append(
                    _record(
                        source,
                        title,
                        checked,
                        url=f"{NEWS_URL}/detail/{detail}",
                        date=date,
                    )
                )
        if entries and not rows:
            raise ValueError("公告列表没有可识别的标题")
        return rows
    if source.kind == "html":
        parser = _TitleParser()
        parser.feed(body)
        parser.close()
        titles = parser.titles
    else:
        titles = []
        for line in body.splitlines():
            if line.startswith("#") or re.match(r"^\s*[-*]\s+\[", line):
                line = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
                line = re.split(r"\s+[-–—:]\s+", line.lstrip("#-* "), maxsplit=1)[0]
                if title := _clean(line):
                    titles.append(title[:95])
    titles = list(dict.fromkeys(titles))
    if not titles or re.search(
        r"access denied|cloudflare|just a moment|forbidden|not found",
        titles[0],
        re.IGNORECASE,
    ):
        raise ValueError("页面没有可读取的标题")
    return [
        _record(
            source,
            titles[0] if source.official else source.name,
            checked,
            topics=titles[:24],
        )
    ]


class LiveReferenceClient:
    def __init__(self):
        self._session = None
        self._codex = PublicCodexClient(timeout=TIMEOUT_SECONDS)

    def _get_session(self):
        if aiohttp is None:
            raise RuntimeError("当前环境缺少 aiohttp")
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=TIMEOUT_SECONDS),
                headers={
                    "User-Agent": "PlanetAssistant-AstrBot",
                    "Accept": "application/json,text/html,text/plain",
                },
                cookie_jar=aiohttp.DummyCookieJar(),
                trust_env=False,
            )
        return self._session

    async def _fetch_one(self, source: Source) -> list[dict[str, Any]]:
        if source not in SOURCES:
            raise ValueError("未知来源")
        if source.kind == "codex":
            codes = await self._codex.fetch_codes()
            return [
                _record(
                    source,
                    "星布谷地在线兑换码",
                    _now(),
                    topics=(
                        "兑换码",
                        *(str(row.get("code", "")) for row in codes[:60]),
                    ),
                    codes=codes,
                )
            ]
        session = self._get_session()
        try:
            async with session.get(source.url, allow_redirects=False) as response:
                if not 200 <= response.status < 300:
                    raise ValueError(f"HTTP {response.status}")
                if (
                    response.content_length is not None
                    and response.content_length > MAX_PAGE_BYTES
                ):
                    raise ValueError("响应超过大小限制")
                mime = response.content_type
                expected = {
                    "news": {"application/json"},
                    "html": {"text/html", "application/xhtml+xml"},
                    "markdown": {"text/plain", "text/markdown"},
                }
                mislabeled_game8 = source == GAME8 and mime == "application/json"
                if mime not in expected[source.kind] and not mislabeled_game8:
                    raise ValueError("响应类型不符")
                raw = bytearray()
                async for chunk in response.content.iter_chunked(32 * 1024):
                    if len(raw) + len(chunk) > MAX_PAGE_BYTES:
                        raise ValueError("响应超过大小限制")
                    raw.extend(chunk)
                body = raw.decode(response.charset or "utf-8", errors="replace")
                if mislabeled_game8 and not re.match(
                    r"^\s*(?:<!doctype\s+html\b|<html[\s>])",
                    body.lstrip("\ufeff"),
                    re.IGNORECASE,
                ):
                    raise ValueError("Game8 未返回 HTML 页面")
                return parse_live_page(source, body)
        except TimeoutError as exc:
            raise ValueError("请求超时") from exc
        except aiohttp.ClientError as exc:
            raise ValueError("网络连接失败") from exc
        except (LookupError, UnicodeError, json.JSONDecodeError, RecursionError) as exc:
            raise ValueError("无法解析来源响应") from exc

    async def fetch(self):
        sources = tuple(source for source in SOURCES if source.kind != "codex")
        results = await asyncio.gather(
            *(self._fetch_one(source) for source in sources), return_exceptions=True
        )
        return dict(zip(sources, results, strict=True))

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None


class LiveReferenceRefresh:
    def __init__(self, mode: str, minutes: int):
        self.client = LiveReferenceClient()
        self.codex = PublicCodexClient(timeout=TIMEOUT_SECONDS)
        self._codex_snapshots: dict[str, list[dict[str, Any]]] = {}
        self._codex_success: dict[str, str] = {}
        self._codex_errors: dict[str, str] = {}
        self.mode = mode
        self.minutes = minutes
        self._snapshots: dict[Source, list[dict[str, Any]]] = {}
        self._success: dict[Source, str] = {}
        self._errors: dict[Source, str] = {}
        self._attempted_at = self._checked_at = ""
        self._scheduler: asyncio.Task | None = None
        self._task: asyncio.Task | None = None
        self._started = self._closed = False

    def start(self) -> None:
        if not self._started and not self._closed:
            self._started = True
            if self.mode == "auto":
                self._schedule(immediate=True)

    def configure(self, mode: str, minutes: int) -> None:
        if (mode, minutes) == (self.mode, self.minutes):
            return
        was_auto = self.mode == "auto"
        self.mode, self.minutes = mode, minutes
        if self._scheduler is not None:
            self._scheduler.cancel()
            self._scheduler = None
        if self._started and not self._closed and mode == "auto":
            self._schedule(immediate=not was_auto)

    def _schedule(self, *, immediate: bool) -> None:
        async def loop():
            if immediate:
                await self.refresh()
            while True:
                await asyncio.sleep(self.minutes * 60)
                await self.refresh()

        self._scheduler = asyncio.create_task(loop())

    async def refresh(self) -> None:
        if self._closed:
            return
        # The caller can disconnect or the schedule can change without aborting a shared fetch.
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._update())
        await asyncio.shield(self._task)

    async def _update(self) -> None:
        self._attempted_at = _now()
        results, codex_result = await asyncio.gather(
            self.client.fetch(), self.codex.fetch(), return_exceptions=True
        )
        completed = _now()
        if isinstance(codex_result, dict):
            codex_results = codex_result
        else:
            logger.warning(
                "Planet Assistant public codex update failed: %s",
                type(codex_result).__name__,
            )
            codex_results = {key: codex_result for _, key in CODEX_ENDPOINTS}
        for _endpoint, key in CODEX_ENDPOINTS:
            result = codex_results.get(key)
            if isinstance(result, list):
                self._codex_snapshots[key] = result
                self._codex_success[key] = completed
                self._codex_errors.pop(key, None)
            else:
                self._codex_errors[key] = "公开资料暂不可用"
        if isinstance(results, BaseException):
            logger.warning(
                "Planet Assistant online reference update failed: %s",
                type(results).__name__,
            )
            results = {}
        for source in SOURCES:
            if source.kind == "codex":
                continue
            result = results.get(source)
            if isinstance(result, list):
                self._snapshots[source] = result
                self._success[source] = completed
                self._checked_at = completed
                self._errors.pop(source, None)
            else:
                self._errors[source] = (
                    str(result)
                    if isinstance(result, (ValueError, RuntimeError))
                    else "来源暂不可用"
                )

    def status(self) -> dict[str, Any]:
        return {
            "refreshing": self._task is not None and not self._task.done(),
            "attempted_at": self._attempted_at,
            "checked_at": self._checked_at,
            "sources": [
                *[
                    {
                        "name": f"星谷数据公开接口 · {label}",
                        "checked_at": self._codex_success.get(key, ""),
                        "error": self._codex_errors.get(key, ""),
                        "official": False,
                    }
                    for key, label in (
                        ("recipes", "菜谱"),
                        ("neighbors", "友邻"),
                        ("flowers", "花卉"),
                        ("starsea", "星海"),
                        ("codes", "兑换码"),
                    )
                ],
                *[
                    {
                        "name": source.name,
                        "checked_at": self._success.get(source, ""),
                        "error": self._errors.get(source, ""),
                        "official": source.official,
                    }
                    for source in SOURCES
                    if source.kind != "codex"
                ],
            ],
        }

    def codex_records(self, key: str) -> list[dict[str, Any]]:
        return list(self._codex_snapshots.get(key, ()))

    def records(self) -> list[dict[str, Any]]:
        ranked = sorted(SOURCES, key=lambda source: not source.official)
        public = [
            {
                **row,
                "online": True,
                "official": False,
                "checkedAt": self._codex_success.get(key, ""),
                "stale": bool(self._codex_errors.get(key)),
            }
            for key in ("recipes", "neighbors", "flowers", "codes")
            for row in self._codex_snapshots.get(key, ())
        ]
        starsea = self._codex_snapshots.get("starsea", [])
        if starsea:
            bundle = starsea[0]
            online_starsea = [
                {
                    **row,
                    "online": True,
                    "official": False,
                    "checkedAt": self._codex_success.get("starsea", ""),
                    "stale": bool(self._codex_errors.get("starsea")),
                }
                for row in [*bundle.get("species", []), *bundle.get("maps", [])]
            ]
            public.extend(online_starsea)
        codes = self._codex_snapshots.get("codes", [])
        if codes:
            public.append(
                {
                    "name": "兑换码",
                    "aliases": ["在线兑换码", "星空码"],
                    "category": "公开兑换码",
                    "topics": [
                        "兑换码",
                        *(str(row.get("code", "")) for row in codes[:60]),
                    ],
                    "source": {
                        "site": "星谷数据公开接口",
                        "url": "https://xinggu.i7f.cn/",
                        "scope": "社区接口记录的服务器范围与期限，未经官方兑换页面逐项核实；以官方兑换页当前信息为准。",
                    },
                    "online": True,
                    "official": False,
                    "checkedAt": self._codex_success.get("codes", ""),
                    "stale": bool(self._codex_errors.get("codes")),
                    "codes": codes,
                }
            )
        official = [
            {**row, "stale": source in self._errors}
            for source in ranked
            if source.kind != "codex"
            for row in self._snapshots.get(source, [])
        ]
        return official + public

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def refreshing(self) -> bool:
        return self._task is not None and not self._task.done()

    async def close(self) -> None:
        self._closed = True
        tasks = [task for task in (self._scheduler, self._task) if task is not None]
        self._scheduler = self._task = None
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.client.close()
        await self.codex.close()
