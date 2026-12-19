"""玩家成分分析视图与独立卡片：把标签统计整理成雷达图 / 条形图数据，供 B50 底部与独立 ``.analysis`` 渲染。"""

from __future__ import annotations

from typing import Any, Optional, Sequence

from ...functions.analysis import PlayerStrength
from ...score.maimai import PlayerMaiInfo, PlayerMaiScore
from ..web import capture, format_footer_time, render_html
from ..web.charts import radar
from .b50 import CREDIT, REPO, WIDTH, player_view
from .theme import FONTS


def analysis_view(strength: PlayerStrength) -> dict[str, Any]:
    """难度标签条形图按数值降序；``BASE`` 是参与统计的成绩数。"""
    bars = sorted(strength.difficulty_strengths.items(), key=lambda kv: kv[1], reverse=True)
    peak = max(value for _, value in bars) or 1
    return {
        "stats": [("BASE", f"B{sum(value for _, value in bars)}")],
        "patterns": radar(list(strength.patterns_strengths.items())),
        "bars": [{"label": label, "value": value, "percent": round(value / peak * 100, 1)} for label, value in bars],
        "evaluates": radar(list(strength.song_evaluates.items())),
    }


def build_analysis_html(
    player: PlayerMaiInfo,
    strength: PlayerStrength,
    scores: Sequence[PlayerMaiScore] = (),
    *,
    provider: Optional[str] = None,
    timestamp: Optional[str] = None,
) -> str:
    """独立成分分析卡片（基于 B100 成绩统计，不附带 B50 曲目列表）。"""
    ratings = [int(s.dx_rating) for s in scores if s.dx_rating]
    levels = [s.song_level_value for s in scores if s.song_level_value]
    avg_rating = f"{sum(ratings) / len(ratings):.1f}" if ratings else "-"
    avg_ach = f"{sum(s.achievements for s in scores) / len(scores):.2f}%" if scores else "-"
    avg_const = f"{sum(levels) / len(levels):.2f}" if levels else "-"

    return render_html(
        "maimai/analysis.html.j2",
        FONTS,
        width=WIDTH,
        credit=CREDIT,
        repo=REPO,
        source_time=format_footer_time(provider=provider, sync_date=player.upload_time, timestamp=timestamp),
        player=player_view(
            player,
            [
                ("AVG RATING", avg_rating),
                ("AVG ACH", avg_ach),
                ("AVG CONST", avg_const),
            ],
        ),
        analysis=analysis_view(strength),
    )


async def render_analysis(
    player: PlayerMaiInfo,
    strength: PlayerStrength,
    scores: Sequence[PlayerMaiScore] = (),
    *,
    provider: Optional[str] = None,
) -> bytes:
    """渲染舞萌 DX 独立成分分析卡（B100），返回 PNG。"""
    return await capture(build_analysis_html(player, strength, scores, provider=provider), width=WIDTH)
