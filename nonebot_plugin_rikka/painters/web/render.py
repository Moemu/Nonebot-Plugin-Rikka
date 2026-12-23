"""Jinja2 模板渲染与 Chromium 截图。

* 模板在 ``templates/``，样式类直接写在模板里（Tailwind）；
* Python 侧只准备「视图数据」（字符串、数字、图片地址、语义键），不拼 HTML；
* ``score.css`` 是 Tailwind 编译产物，随包分发，运行时不需要 Node。
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from ...config import config

WEB_DIR = Path(__file__).parent
ASSET_DIR = WEB_DIR / "assets"
TEMPLATE_DIR = WEB_DIR / "templates"
CSS_PATH = ASSET_DIR / "score.css"
DEFAULT_NUM_FONT = ASSET_DIR / "fonts" / "PlusJakartaSans-SemiBold.woff2"
"""随包分发的开源几何无衬线数字字体（Plus Jakarta Sans SemiBold, SIL OFL 1.1），舞萌与中二共用。"""
MARK_PATH = ASSET_DIR / "mark.png"

RENDER_DIR = Path(config.static_resource_path) / ".rikka-render"
"""临时 HTML 的落盘目录，与静态资源同盘，封面与字体都能用 ``file://`` 加载。"""

_env = Environment(
    loader=FileSystemLoader(TEMPLATE_DIR),
    autoescape=True,
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
    auto_reload=True,
)


_FULLWIDTH_ASCII = str.maketrans({code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)} | {0x3000: 0x20})


def halfwidth_ascii(text: str) -> str:
    """把机台全角英数符号（``ＲＩＫＫＡ``）转为半角，保留日文假名与特殊符号。"""
    return text.translate(_FULLWIDTH_ASCII)


PROVIDER_CN_NAMES: dict[str, str] = {
    "lxns": "落雪查分器",
    "diving-fish": "水鱼查分器",
    "divingfish": "水鱼查分器",
}


def _clean_sync_date(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    text = raw.strip()
    if "T" in text:
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if dt.tzinfo is not None:
                dt = dt.astimezone(ZoneInfo(config.timezone))
            return dt.strftime("%Y-%m-%d %H:%M")
        except ValueError:
            pass
    return text


def format_footer_time(
    *,
    provider: Optional[str],
    sync_date: Optional[str],
    timestamp: Optional[str] = None,
) -> str:
    """生成页脚右侧文本：``数据来源 落雪查分器(2026-12-16 21:40) · 绘制时间：2026-12-16 22:00``。"""
    stamp = timestamp or datetime.now(ZoneInfo(config.timezone)).strftime("%Y-%m-%d %H:%M")
    clean_sync = _clean_sync_date(sync_date)
    cn_name = PROVIDER_CN_NAMES.get(provider.lower(), provider) if provider else ("落雪查分器" if clean_sync else None)
    if cn_name:
        source = f"{cn_name}({clean_sync})" if clean_sync else cn_name
        return f"数据来源 {source} · 绘制时间 {stamp}"
    return f"绘制时间 {stamp}"


def file_url(path: Optional[Path]) -> Optional[str]:
    """存在则返回 ``file://`` 地址，否则 ``None``（模板里据此显示占位）。"""
    return path.resolve().as_uri() if path is not None and path.exists() else None


def resolve_main_font() -> Optional[Path]:
    """按优先级解析主字体：自定义配置 → 本地已有 ResourceHanRoundedCN-Bold → 自动拉取的 NotoSansSC-Bold → None(退回系统字体)。"""
    if config.scorelist_font_main:
        custom = Path(config.scorelist_font_main)
        return custom if custom.exists() else None
    static_root = Path(config.static_resource_path)
    font_dir = static_root / "font"
    for base in (font_dir, static_root):
        for filename in ("ResourceHanRoundedCN-Bold.ttf", "NotoSansSC-Bold.otf"):
            candidate = base / filename
            if candidate.exists():
                return candidate
    return None


def resolve_num_font() -> Optional[Path]:
    """按优先级解析数字字体：自定义配置 → 随包内置的开源 PlusJakartaSans-SemiBold.woff2。"""
    if config.scorelist_font_num:
        custom = Path(config.scorelist_font_num)
        if custom.exists():
            return custom
    return DEFAULT_NUM_FONT if DEFAULT_NUM_FONT.exists() else None


@dataclass(frozen=True)
class Fonts:
    """``main`` 正文与中日文，``num`` 数字；缺省时按运行期实时解析，缺文件自动回退系统字体。"""

    main: Optional[Path] = None
    num: Optional[Path] = None

    @property
    def faces(self) -> list[tuple[str, str]]:
        main_path = self.main if self.main is not None else resolve_main_font()
        num_path = self.num if self.num is not None else resolve_num_font()
        result: list[tuple[str, str]] = []
        if main_path is not None and main_path.exists():
            result.append(("RikkaMain", main_path.resolve().as_uri()))
        if num_path is not None and num_path.exists():
            result.append(("RikkaNum", num_path.resolve().as_uri()))
        return result


DEFAULT_FONTS = Fonts()


def render_html(
    template: str, fonts: Fonts = DEFAULT_FONTS, *, min_height: Optional[int] = None, **context: Any
) -> str:
    """渲染一个页面模板为完整 HTML。"""
    return _env.get_template(template).render(
        fonts=fonts.faces,
        css=CSS_PATH.read_text(encoding="utf-8"),
        mark=file_url(MARK_PATH),
        min_height=min_height,
        **context,
    )


async def capture(html: str, *, width: int) -> bytes:
    """把完整 HTML 渲染成 PNG（需要 Playwright + Chromium）。"""
    from ...browser import get_browser, get_page_semaphore

    RENDER_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".html", dir=RENDER_DIR, encoding="utf-8", delete=False) as handle:
        handle.write(html)
    path = Path(handle.name)

    try:
        async with await get_page_semaphore():
            browser = await get_browser()
            context = await browser.new_context(viewport={"width": width, "height": 100})
            try:
                page = await context.new_page()
                await page.goto(path.resolve().as_uri(), wait_until="load")
                await page.evaluate("document.fonts.ready")
                return await page.locator("main").screenshot(type="png")
            finally:
                await context.close()
    finally:
        path.unlink(missing_ok=True)
