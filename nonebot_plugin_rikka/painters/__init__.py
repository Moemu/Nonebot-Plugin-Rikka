"""
Rikka 绘图模块
按游戏类型拆分为子包：
- painters.maimai: 舞萌DX
- painters.chunithm: 中二节奏
- painters.web: Jinja2 + Tailwind 渲染基座

v2.4.1 及之前的实现参考了 [Yuri-YuzuChaN/maimaiDX](https://github.com/Yuri-YuzuChaN/maimaiDX) 等人的开源项目
有关许可证说明及完整实现，请参考 [v2.4.1](https://github.com/Moemu/Nonebot-Plugin-Rikka/tree/v2.4.1)

v2.4.1 后续版本的排版是由 [@Moemu](https://github.com/Moemu) 使用 Gemini 4 基于 Tailwind 渲染基座设计的
渲染时需要 Playwright 运行时环境
"""

from .chunithm import render_chu_bests, render_chu_scorelist, render_chu_song
from .help import render_help
from .maimai import (
    render_analysis,
    render_best50,
    render_mai_song,
    render_rating_trend,
    render_recommend,
    render_scorelist,
)

__all__ = [
    "render_analysis",
    "render_best50",
    "render_chu_bests",
    "render_chu_scorelist",
    "render_chu_song",
    "render_help",
    "render_mai_song",
    "render_rating_trend",
    "render_recommend",
    "render_scorelist",
]
