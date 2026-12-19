"""舞萌 DX Rating 趋势图：整理成折线图数据，交给 ``maimai/trend.html.j2`` 渲染。"""

from __future__ import annotations

from typing import Optional, Sequence

from ...constants import MAI_VERSION_MAP
from ...score.maimai import PlayerMaiInfo, RatingTrendPoint
from ..web import capture, format_footer_time, render_html
from ..web.charts import Point, kernel_smooth, line_chart
from .b50 import CREDIT, REPO, WIDTH, player_view
from .theme import FONTS

VERSION_COLORS = ("#685DC8", "#1F9E8E", "#E08A1E", "#D6455B", "#3B82C4", "#C2559E", "#7A8B99")
"""版本配色：最新的版本用主题强调色，往前的版本依次取后面的颜色，所以只有一个版本时和换色前一样。"""


def build_trend_html(
    player: PlayerMaiInfo,
    points: Sequence[RatingTrendPoint],
    *,
    detailed: bool = False,
    provider: Optional[str] = None,
    timestamp: Optional[str] = None,
) -> str:
    """Rating 趋势（按日期升序，至少一条）→ 完整 HTML；``detailed`` 时把新旧版本谱面堆叠成面积。"""
    totals = [point.total for point in points]
    change = totals[-1] - totals[0]

    # 日级成绩是阶梯状的：先按时间做约 n/160 天带宽的高斯平滑（首末值不变），再插值成平滑的趋势线
    bandwidth = len(points) / 160
    days = [point.day.toordinal() for point in points]

    def line(values: Sequence[int]) -> list[Point]:
        return kernel_smooth(list(zip(days, values)), bandwidth)

    series: list[tuple[str, list[Point]]] = [("total", line(totals))]
    if detailed:
        # 旧版本谱面 + 新版本谱面 = 合计：堆叠成面积，顶边就是合计线
        series = [
            ("standard", line([point.standard for point in points])),
            ("dx", line([point.dx for point in points])),
        ]

    # 颜色即游戏版本：合计线（简版连同下方区域）按版本换色；只有一个版本时没有要区分的颜色，图例留空
    versions = sorted({point.version for point in points}, reverse=True)
    palette = {version: VERSION_COLORS[index % len(VERSION_COLORS)] for index, version in enumerate(versions)}
    chart = line_chart(series, [palette[point.version] for point in points], stacked=detailed)
    chart["legend"] = (
        [(palette[version], MAI_VERSION_MAP.get(version // 100) or "最新") for version in reversed(versions)]
        if len(versions) > 1
        else []
    )

    return render_html(
        "maimai/trend.html.j2",
        FONTS,
        width=WIDTH,
        credit=CREDIT,
        repo=REPO,
        source_time=format_footer_time(provider=provider, sync_date=player.upload_time, timestamp=timestamp),
        player=player_view(
            player,
            [
                ("CURRENT", f"{totals[-1]:,}"),
                ("PEAK", f"{max(totals):,}"),
                ("CHANGE", f"{change:+,}"),
            ],
        ),
        detailed=detailed,
        stats=[
            ("PERIOD", f"{points[0].day:%Y-%m-%d} → {points[-1].day:%Y-%m-%d}"),
            ("POINTS", str(len(points))),
        ],
        chart=chart,
    )


async def render_rating_trend(
    player: PlayerMaiInfo,
    points: Sequence[RatingTrendPoint],
    *,
    detailed: bool = False,
    provider: Optional[str] = None,
) -> bytes:
    """渲染玩家 DX Rating 趋势图，返回 PNG。"""
    return await capture(build_trend_html(player, points, detailed=detailed, provider=provider), width=WIDTH)
