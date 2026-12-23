from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Coroutine, Sequence
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import partial
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

import aiohttp
from nonebot import get_driver, logger

from ..browser import get_browser, get_page_semaphore
from ..config import config
from ..constants import USER_AGENT

_BASE_MAI_RESOURCE_URL = "https://assets2.lxns.net/maimai"
_BASE_CHUNITHM_RESOURCE_URL = "https://assets2.lxns.net/chunithm"

_MAIN_FONT_FILENAME = "NotoSansSC-Bold.otf"
_MAIN_FONT_URLS: tuple[str, ...] = (
    "https://cdn.jsdelivr.net/gh/notofonts/noto-cjk@main/Sans/SubsetOTF/SC/NotoSansSC-Bold.otf",
    "https://raw.githubusercontent.com/notofonts/noto-cjk/main/Sans/SubsetOTF/SC/NotoSansSC-Bold.otf",
)
_main_font_lock: Optional[asyncio.Lock] = None
_main_font_attempted: bool = False

# 下载器默认参数（基于 assets2.lxns.net 实测吞吐甜点区与长尾超时表现）
DEFAULT_MAX_CONCURRENCY = 6
DEFAULT_INITIAL_RATE = 8.0
DEFAULT_MAX_RATE = 10.0
DEFAULT_MIN_RATE = 1.0
DEFAULT_RECOVERY_STREAK = 20
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_BATCH_BUDGET = 20.0

_NEGATIVE_TTL_NOT_FOUND = 6 * 3600.0
_NEGATIVE_TTL_TRANSIENT = 60.0
_COOKIE_REFRESH_COOLDOWN = 30.0
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _parse_retry_after(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    raw = value.strip()
    try:
        return max(0.0, float(raw))
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, (dt - datetime.now(timezone.utc)).total_seconds())
    except Exception:
        return None


class _HostRateLimiter:
    """按 Host 共享的有界并发 + 平滑令牌间隔 + AIMD 自适应限流器。"""

    def __init__(
        self,
        *,
        max_concurrency: int = DEFAULT_MAX_CONCURRENCY,
        min_concurrency: int = 1,
        initial_rate: float = DEFAULT_INITIAL_RATE,
        max_rate: float = DEFAULT_MAX_RATE,
        min_rate: float = DEFAULT_MIN_RATE,
        recovery_streak: int = DEFAULT_RECOVERY_STREAK,
    ) -> None:
        self.max_concurrency = max_concurrency
        self.min_concurrency = min_concurrency
        self.concurrency = max_concurrency
        self.rate = initial_rate
        self.max_rate = max_rate
        self.min_rate = min_rate
        self.recovery_streak = recovery_streak

        self._cond = asyncio.Condition()
        self._active = 0
        self._next_slot = 0.0
        self._cooldown_until = 0.0
        self._success_streak = 0

    async def acquire(self) -> None:
        while True:
            async with self._cond:
                while self._active >= self.concurrency:
                    await self._cond.wait()

                now = time.monotonic()
                if now < self._cooldown_until:
                    cooldown_wait = self._cooldown_until - now
                else:
                    cooldown_wait = 0.0
                    self._active += 1
                    scheduled = max(now, self._next_slot)
                    interval = (1.0 / self.rate) + random.uniform(0.0, 0.02)
                    self._next_slot = scheduled + interval
                    pace_wait = scheduled - now

            if cooldown_wait > 0:
                await asyncio.sleep(cooldown_wait)
                continue

            try:
                if pace_wait > 0:
                    await asyncio.sleep(pace_wait)
                # 排队等待期间若其它请求触发了全主机冷却，则顺延到冷却结束
                while (extra_cooldown := self._cooldown_until - time.monotonic()) > 0:
                    await asyncio.sleep(extra_cooldown)
            except BaseException:
                await self.release()
                raise
            return

    async def release(self) -> None:
        async with self._cond:
            self._active = max(0, self._active - 1)
            self._cond.notify(1)

    async def on_success(self) -> None:
        async with self._cond:
            self._success_streak += 1
            if self._success_streak < self.recovery_streak:
                return
            self._success_streak = 0
            self.rate = min(self.max_rate, self.rate + 0.5)
            if self.concurrency < self.max_concurrency and self.rate >= self.concurrency + 1:
                self.concurrency += 1
                self._cond.notify_all()

    async def on_throttled(self, retry_after: Optional[float], attempt: int) -> float:
        async with self._cond:
            self._success_streak = 0
            self.rate = max(self.min_rate, self.rate * 0.5)
            self.concurrency = max(self.min_concurrency, self.concurrency // 2)
            if retry_after is not None:
                wait = min(max(retry_after, 0.5), 30.0)
            else:
                base = min(1.0 * (2**attempt), 15.0)
                wait = random.uniform(base * 0.5, base)
            until = time.monotonic() + wait
            self._cooldown_until = max(self._cooldown_until, until)
            self._next_slot = max(self._next_slot, self._cooldown_until)
            return wait


class _LimiterGuard:
    def __init__(self, limiter: _HostRateLimiter) -> None:
        self._limiter = limiter

    async def __aenter__(self) -> _HostRateLimiter:
        await self._limiter.acquire()
        return self._limiter

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self._limiter.release()


# 进程级共享状态（随运行中的事件循环自动重建，兼容多循环测试）
_runtime_loop: Optional[asyncio.AbstractEventLoop] = None
_http_session: Optional[aiohttp.ClientSession] = None
_host_limiters: dict[str, _HostRateLimiter] = {}
_inflight: dict[Path, asyncio.Task[str]] = {}
_negative_cache: dict[Path, tuple[float, str]] = {}
_cookie_refresh_locks: dict[str, asyncio.Lock] = {}
_cookie_refresh_last: dict[str, float] = {}


def _ensure_loop_state() -> asyncio.AbstractEventLoop:
    global _runtime_loop, _http_session
    loop = asyncio.get_running_loop()
    if _runtime_loop is not loop:
        _runtime_loop = loop
        _http_session = None
        _host_limiters.clear()
        _inflight.clear()
        _cookie_refresh_locks.clear()
        _cookie_refresh_last.clear()
    return loop


async def _get_http_session() -> aiohttp.ClientSession:
    global _http_session
    _ensure_loop_state()
    if _http_session is None or _http_session.closed:
        connector = aiohttp.TCPConnector(limit=16, ttl_dns_cache=300)
        timeout = aiohttp.ClientTimeout(total=15, sock_connect=5, sock_read=8)
        _http_session = aiohttp.ClientSession(
            connector=connector,
            timeout=timeout,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "image/*,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9",
            },
        )
    return _http_session


def _get_host_limiter(host: str) -> _HostRateLimiter:
    _ensure_loop_state()
    limiter = _host_limiters.get(host)
    if limiter is None:
        limiter = _HostRateLimiter()
        _host_limiters[host] = limiter
    return limiter


async def close_resource_session() -> None:
    """关闭共享资源下载会话并清理运行时状态。"""
    global _http_session
    if _http_session is not None and not _http_session.closed:
        await _http_session.close()
    _http_session = None


try:
    _driver = get_driver()
    _driver.on_shutdown(close_resource_session)
except ValueError:
    pass


def _record_negative(cache_key: Path, reason: str, ttl: float) -> None:
    _negative_cache[cache_key] = (time.monotonic() + ttl, reason)


def _check_negative(cache_key: Path) -> Optional[str]:
    entry = _negative_cache.get(cache_key)
    if entry is None:
        return None
    expires_at, reason = entry
    if time.monotonic() < expires_at:
        return reason
    _negative_cache.pop(cache_key, None)
    return None


async def _refresh_host_cookies(host: str, url: str, session: aiohttp.ClientSession) -> None:
    """当源站意外返回 HTML Cookie 校验页时，通过共享浏览器上下文刷新一次会话 Cookie。"""
    _ensure_loop_state()
    lock = _cookie_refresh_locks.setdefault(host, asyncio.Lock())
    async with lock:
        if time.monotonic() - _cookie_refresh_last.get(host, 0.0) < _COOKIE_REFRESH_COOLDOWN:
            return
        logger.warning(f"资源源站 {host} 返回了 HTML 响应，尝试刷新会话 Cookie...")
        page_semaphore = await get_page_semaphore()
        async with page_semaphore:
            browser = await get_browser()
            context = await browser.new_context(
                user_agent=USER_AGENT,
                locale="zh-CN",
                extra_http_headers={"Accept": "*/*", "Accept-Language": "zh-CN,zh;q=0.9"},
            )
            try:
                page = await context.new_page()
                await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                cookies = await context.cookies([url])
                if cookies:
                    cookie_map = {c["name"]: c["value"] for c in cookies if "name" in c and "value" in c}
                    if cookie_map:
                        session.cookie_jar.update_cookies(cookie_map)
            finally:
                await context.close()
        _cookie_refresh_last[host] = time.monotonic()


def _atomic_write_bytes(save_path: Path, content: bytes) -> None:
    save_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = save_path.with_name(f".{save_path.name}.{random.randint(100000, 999999)}.tmp")
    try:
        tmp.write_bytes(content)
        tmp.replace(save_path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


async def _fetch_and_save(url: str, save_path: Path, postfix: str) -> str:
    cache_key = save_path.resolve()
    host = urlparse(url).netloc or "default"
    limiter = _get_host_limiter(host)
    session = await _get_http_session()

    refreshed_cookies = False
    last_error: Optional[Exception] = None

    for attempt in range(DEFAULT_MAX_ATTEMPTS):
        try:
            async with _LimiterGuard(limiter):
                async with session.get(url) as resp:
                    status = resp.status
                    if status == 404:
                        reason = f"下载失败：HTTP 404 ({url})"
                        _record_negative(cache_key, reason, _NEGATIVE_TTL_NOT_FOUND)
                        raise RuntimeError(reason)

                    if status in (429, 502, 503, 504):
                        retry_after = _parse_retry_after(resp.headers.get("Retry-After"))
                        wait = await limiter.on_throttled(retry_after, attempt)
                        last_error = RuntimeError(f"下载受限：HTTP {status} ({url})")
                        logger.warning(
                            f"资源请求触发 HTTP {status} ({host})，全局退避 {wait:.1f}s "
                            f"(并发={limiter.concurrency}, 速率={limiter.rate:.1f}/s, "
                            f"第 {attempt + 1}/{DEFAULT_MAX_ATTEMPTS} 次)"
                        )
                        continue

                    if status >= 400:
                        reason = f"下载失败：HTTP {status} ({url})"
                        _record_negative(cache_key, reason, _NEGATIVE_TTL_TRANSIENT)
                        raise RuntimeError(reason)

                    content = await resp.read()
                    ct = resp.headers.get("Content-Type", "").lower()

            if "html" in ct:
                if not refreshed_cookies:
                    refreshed_cookies = True
                    await _refresh_host_cookies(host, url, session)
                    continue
                reason = f"下载失败：源站返回非资源内容 (content-type: {ct})"
                _record_negative(cache_key, reason, _NEGATIVE_TTL_TRANSIENT)
                raise RuntimeError(reason)

            if not content:
                last_error = RuntimeError(f"下载失败：响应体为空 ({url})")
                await asyncio.sleep(0.3 * (attempt + 1))
                continue

            if postfix.lower() == ".png" and not content.startswith(_PNG_MAGIC):
                reason = f"下载失败：PNG 文件头校验未通过 ({url})"
                _record_negative(cache_key, reason, _NEGATIVE_TTL_TRANSIENT)
                raise RuntimeError(reason)

            await limiter.on_success()
            _atomic_write_bytes(save_path, content)
            _negative_cache.pop(cache_key, None)
            return str(cache_key)

        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            last_error = exc
            if attempt + 1 < DEFAULT_MAX_ATTEMPTS:
                delay = 0.4 * (attempt + 1) + random.uniform(0.0, 0.3)
                logger.debug(f"资源下载网络波动 ({url}): {exc}，{delay:.2f}s 后重试")
                await asyncio.sleep(delay)

    reason = f"下载失败（重试耗尽）: {last_error}"
    _record_negative(cache_key, reason, _NEGATIVE_TTL_TRANSIENT)
    raise RuntimeError(reason)


def _cleanup_inflight(cache_key: Path, task: asyncio.Task[str]) -> None:
    if _inflight.get(cache_key) is task:
        _inflight.pop(cache_key, None)
    if not task.cancelled():
        # 消费后台任务的异常，避免因外层预算超时先行返回而出现未检索异常警告
        task.exception()


async def download_resource(
    file_id: str,
    file_type: str,
    postfix: str = ".png",
    save_dir: str = "./static/mai/cover",
    base_dir: str = _BASE_MAI_RESOURCE_URL,
) -> str:
    """
    下载游戏资源文件（共享长连接池 + 按 Host 自适应限流 + 单飞去重 + 负缓存 + 原子落盘）。

    :param file_id: 资源文件 ID
    :param file_type: 资源文件类型，包括 `icon`, `plate`, `frame`, `jacket`, `music`, `trophy`
    :param postfix: 资源文件后缀，默认为 `.png`
    :param save_dir: 资源文件保存目录，默认为 `./static/mai/cover`
    :param base_dir: LXNS 资源路径
    """
    save_path = Path(save_dir) / f"{file_id}{postfix}"
    if save_path.exists() and save_path.stat().st_size > 0:
        return str(save_path.resolve())

    _ensure_loop_state()
    cache_key = save_path.resolve()

    if cached_err := _check_negative(cache_key):
        raise RuntimeError(cached_err)

    url = f"{base_dir}/{file_type}/{file_id}{postfix}"
    task = _inflight.get(cache_key)
    if task is None or task.done():
        task = asyncio.create_task(_fetch_and_save(url, save_path, postfix))
        _inflight[cache_key] = task
        task.add_done_callback(partial(_cleanup_inflight, cache_key))

    return await asyncio.shield(task)


async def prefetch_resources(
    coros: Sequence[Coroutine[Any, Any, Any]],
    *,
    budget: Optional[float] = DEFAULT_BATCH_BUDGET,
    label: str = "资源预取",
) -> tuple[int, int]:
    """并发预取一批资源；超过 ``budget`` 秒时先行返回，未完成项继续在后台静默落盘。"""
    if not coros:
        return 0, 0

    tasks = [asyncio.create_task(coro) for coro in coros]
    for task in tasks:
        task.add_done_callback(lambda t: None if t.cancelled() else t.exception())

    done, pending = await asyncio.wait(tasks, timeout=budget)
    if pending:
        budget_text = f"{budget:.0f}s" if budget is not None else "无限"
        logger.warning(
            f"{label} 达到 {budget_text} 时间预算，已完成 {len(done)}/{len(tasks)}，"
            f"剩余 {len(pending)} 项已转入后台继续下载"
        )
    return len(done), len(pending)


_STATIC_ROOT = Path(config.static_resource_path)

download_mai_icon = partial(
    download_resource, file_type="icon", postfix=".png", save_dir=str(_STATIC_ROOT / "mai" / "icon")
)
download_mai_plate = partial(
    download_resource, file_type="plate", postfix=".png", save_dir=str(_STATIC_ROOT / "mai" / "plate")
)
download_mai_frame = partial(
    download_resource, file_type="frame", postfix=".png", save_dir=str(_STATIC_ROOT / "mai" / "frame")
)
download_mai_jacket = partial(
    download_resource, file_type="jacket", postfix=".png", save_dir=str(_STATIC_ROOT / "mai" / "cover")
)
download_mai_music = partial(
    download_resource, file_type="music", postfix=".mp3", save_dir=str(_STATIC_ROOT / "mai" / "music")
)

download_chu_jacket = partial(
    download_resource,
    file_type="jacket",
    postfix=".png",
    save_dir=str(_STATIC_ROOT / "chu" / "cover"),
    base_dir=_BASE_CHUNITHM_RESOURCE_URL,
)
download_chu_icon = partial(
    download_resource,
    file_type="character",
    postfix=".png",
    save_dir=str(_STATIC_ROOT / "chu" / "icon"),
    base_dir=_BASE_CHUNITHM_RESOURCE_URL,
)
download_chu_trophy = partial(
    download_resource,
    file_type="trophy",
    postfix=".png",
    save_dir=str(_STATIC_ROOT / "chu" / "trophy"),
    base_dir=_BASE_CHUNITHM_RESOURCE_URL,
)
download_chu_plate = partial(
    download_resource,
    file_type="plate",
    postfix=".png",
    save_dir=str(_STATIC_ROOT / "chu" / "plate"),
    base_dir=_BASE_CHUNITHM_RESOURCE_URL,
)


async def ensure_main_font(*, force: bool = False) -> Optional[Path]:
    """缺失主字体时自动拉取开源 NotoSansSC-Bold.otf（仅拉取一次，失败时静默回退系统字体）。"""
    global _main_font_lock, _main_font_attempted

    from ..painters.web import resolve_main_font

    if existing := resolve_main_font():
        return existing
    if config.scorelist_font_main:
        logger.warning(f"配置的自定义主字体不存在，将回退系统字体: {config.scorelist_font_main}")
        return None
    if _main_font_attempted and not force:
        return None

    if _main_font_lock is None:
        _main_font_lock = asyncio.Lock()

    async with _main_font_lock:
        if existing := resolve_main_font():
            return existing
        if _main_font_attempted and not force:
            return None
        _main_font_attempted = True

        target = Path(config.static_resource_path) / "font" / _MAIN_FONT_FILENAME
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".otf.tmp")

        timeout = aiohttp.ClientTimeout(total=60)
        async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": USER_AGENT}) as session:
            for url in _MAIN_FONT_URLS:
                try:
                    logger.info(f"本地未找到中文字体，正在自动拉取开源主字体: {url}")
                    async with session.get(url) as resp:
                        resp.raise_for_status()
                        data = await resp.read()
                    if len(data) < 100_000:
                        raise RuntimeError(f"下载字体文件体积异常 ({len(data)} bytes)")
                    tmp.write_bytes(data)
                    tmp.replace(target)
                    logger.info(f"主字体已下载至 {target}")
                    return target
                except Exception as exc:
                    tmp.unlink(missing_ok=True)
                    logger.warning(f"拉取主字体失败 ({url}): {exc}")

        logger.warning("自动拉取开源主字体失败，渲染将临时回退到系统字体；也可通过 scorelist_font_main 指定本地字体")
        return None
