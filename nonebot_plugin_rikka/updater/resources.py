import asyncio
from functools import partial
from pathlib import Path
from typing import Optional

import aiohttp
from nonebot import logger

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


async def download_resource(
    file_id: str,
    file_type: str,
    postfix: str = ".png",
    save_dir: str = "./static/mai/cover",
    base_dir: str = _BASE_MAI_RESOURCE_URL,
) -> str:
    """
    下载游戏资源文件

    :param file_id: 资源文件 ID
    :param file_type: 资源文件类型，包括 `icon`, `plate`, `frame`, `jacket`, `music`, `trophy`
    :param postfix: 资源文件后缀，默认为 `.png`
    :param save_dir: 资源文件保存目录，默认为 `./static/mai/cover`
    :param base_dir: LXNS 资源路径
    """
    url = f"{base_dir}/{file_type}/{file_id}{postfix}"
    save_path = Path(save_dir) / f"{file_id}{postfix}"

    if save_path.exists():
        return str(save_path.resolve())

    page_semaphore = await get_page_semaphore()
    async with page_semaphore:
        browser = await get_browser()
        context = await browser.new_context(
            user_agent=USER_AGENT,
            locale="zh-CN",
            extra_http_headers={
                "Accept": "*/*",
                "Accept-Language": "zh-CN,zh;q=0.9",
            },
        )
        try:
            page = await context.new_page()

            # 第一步：触发 challenge 页面
            # 等 domcontentloaded 即可——challenge 脚本同步写入 Cookie，
            # 发生在 DOMContentLoaded 之前，不需要等 setTimeout 的重定向
            resp = await page.goto(url, wait_until="domcontentloaded", timeout=30_000)

            # 快路径：服务器直接返回了图片（没有 challenge）
            if resp is not None:
                ct = resp.headers.get("content-type", "")
                if resp.status < 400 and ("image" in ct or "octet-stream" in ct):
                    content = await resp.body()
                    save_path.parent.mkdir(parents=True, exist_ok=True)
                    save_path.write_bytes(content)
                    return str(save_path.resolve())

            # 慢路径：challenge 已把 Cookie 写入 context，用 APIRequestContext 重新请求
            # context.request 自动携带浏览器上下文中的全部 Cookie（含 document.cookie 写入的）
            api_resp = await context.request.get(
                url,
                headers={"Accept": "image/*,*/*;q=0.8"},
                timeout=30_000,
            )

            if api_resp.status >= 400:
                raise RuntimeError(f"下载失败：HTTP {api_resp.status}")

            ct = api_resp.headers.get("content-type", "")
            if "html" in ct.lower():
                raise RuntimeError(f"下载失败：二次请求仍返回 HTML，Cookie Challenge 未通过（content-type: {ct}）")

            content = await api_resp.body()
            if not content:
                raise RuntimeError("下载失败：响应体为空")

        finally:
            await context.close()

    save_path.parent.mkdir(parents=True, exist_ok=True)
    save_path.write_bytes(content)
    return str(save_path.resolve())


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
