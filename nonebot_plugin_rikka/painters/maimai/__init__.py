"""舞萌DX 绘图模块

提供生成 Best 50、成绩列表、单曲详情、推分推荐与 Rating 趋势图的功能。

参考自: - maimaidx_draw (https://github.com/Yuri-YuzuChaN/nonebot-plugin-maimaidx)
"""

from .analysis import analysis_view, build_analysis_html, render_analysis
from .b50 import build_best50_html, render_best50
from .score import (
    build_recommend_html,
    build_scorelist_html,
    render_recommend,
    render_scorelist,
)
from .song import build_mai_song_html, render_mai_song
from .trend import build_trend_html, render_rating_trend

__all__ = [
    "analysis_view",
    "build_analysis_html",
    "build_best50_html",
    "build_mai_song_html",
    "build_recommend_html",
    "build_scorelist_html",
    "build_trend_html",
    "render_analysis",
    "render_best50",
    "render_mai_song",
    "render_rating_trend",
    "render_recommend",
    "render_scorelist",
]
