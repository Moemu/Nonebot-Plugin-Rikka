"""中二节奏成绩列表图（Recent 50 / AJ 50 / 分页成绩列表），与 ``b30`` 共用同一套模板与卡片样式。"""

from __future__ import annotations

from typing import Optional

from ...score.chunithm import PlayerChuInfo, PlayerChuScore
from ..web import capture, format_footer_time, render_html
from .b30 import (
    CREDIT,
    REPO,
    WIDTH,
    LevelValue,
    lookup_level_value,
    player_view,
    section_view,
)
from .theme import FONTS

MIN_HEIGHT = 1553
"""单分区满 50 曲（10 行 × 5 列）时的整页高度。"""


def build_chu_scorelist_html(
    player: PlayerChuInfo,
    scores: list[PlayerChuScore],
    title: str = "RECENT 50",
    *,
    provider: str = "lxns",
    level_value: LevelValue = lookup_level_value,
    timestamp: Optional[str] = None,
) -> str:
    """把单分区成绩列表渲染为完整 HTML。"""
    page_scores = scores[:50]
    return render_html(
        "chunithm/b30.html.j2",
        FONTS,
        width=WIDTH,
        min_height=MIN_HEIGHT,
        credit=CREDIT,
        repo=REPO,
        source_time=format_footer_time(provider=provider, sync_date=player.upload_time, timestamp=timestamp),
        player=player_view(player, page_scores, level_value),
        sections=[section_view(title, page_scores, level_value)],
    )


async def render_chu_scorelist(
    player: PlayerChuInfo,
    scores: list[PlayerChuScore],
    title: str = "RECENT 50",
    *,
    provider: str = "lxns",
) -> bytes:
    """渲染中二节奏 Recent 50 / 分页成绩列表，返回 PNG。"""
    return await capture(build_chu_scorelist_html(player, scores, title, provider=provider), width=WIDTH)
