"""基于 Jinja2 模板 + Tailwind CSS 的成绩图渲染基座。

修改模板或样式后用 ``scripts/render_preview.py`` 实时预览。
"""

from .render import (
    ASSET_DIR,
    DEFAULT_FONTS,
    MARK_PATH,
    TEMPLATE_DIR,
    Fonts,
    capture,
    file_url,
    format_footer_time,
    halfwidth_ascii,
    render_html,
    resolve_main_font,
)

__all__ = [
    "ASSET_DIR",
    "DEFAULT_FONTS",
    "MARK_PATH",
    "TEMPLATE_DIR",
    "Fonts",
    "capture",
    "file_url",
    "format_footer_time",
    "halfwidth_ascii",
    "render_html",
    "resolve_main_font",
]
