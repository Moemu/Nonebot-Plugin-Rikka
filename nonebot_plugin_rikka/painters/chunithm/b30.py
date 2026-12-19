"""中二节奏 Best 30 + Selection 10 + New 20 成绩图：整理视图字典，交给 ``chunithm/b30.html.j2``。"""

from __future__ import annotations

from typing import Any, Callable, Optional

from nonebot import logger

from ...database.crud import ChuSongORM
from ...score.chunithm import PlayerChuBests, PlayerChuInfo, PlayerChuScore
from ..web import capture, format_footer_time, halfwidth_ascii, render_html
from .theme import (
    DIFFICULTY_KEYS,
    FONTS,
    character_url,
    cover_url,
    plate_url,
    rating_tier_key,
    score_badges,
)

WIDTH = 1440
CREDIT = "by Muika (@Moemu)"
REPO = "github.com/Moemu/Nonebot-Plugin-Rikka"
MIN_HEIGHT = 1599
"""满 50 曲（Best 30 + New 20 共 10 行）时的整页高度；含 Selection 10 满 60 曲时自动撑高。"""

LevelValue = Callable[[PlayerChuScore], Optional[float]]


def lookup_level_value(score: PlayerChuScore) -> Optional[float]:
    """曲库定数；曲库未命中时返回 ``None``，卡片退回显示等级文字。"""
    song = ChuSongORM.get_song_sync(score.song_id)
    if song is None:
        logger.warning(f"曲目 {score.song_id} 不存在乐曲对象！")
        return None
    diffs = song.difficulties.difficulties
    idx = score.song_difficulty.value
    return float(diffs[idx].level_value) if idx < len(diffs) else None


def card_view(score: PlayerChuScore, index: int, level_value: Optional[float]) -> dict[str, Any]:
    diff_idx = min(max(score.song_difficulty.value, 0), len(DIFFICULTY_KEYS) - 1)
    return {
        "index": index,
        "cover": cover_url(score),
        "title": score.song_name,
        "score": f"{score.score:,}",
        "diff_key": DIFFICULTY_KEYS[diff_idx],
        "level": f"{level_value:.1f}" if level_value else score.song_level,
        "rating": f"{score.rating:.2f}",
        "badges": score_badges(score),
        "song_id": score.song_id,
    }


def section_view(
    title: str,
    scores: list[PlayerChuScore],
    level_value: LevelValue,
    *,
    start_index: int = 1,
) -> dict[str, Any]:
    ratings = [score.rating for score in scores if score.song_difficulty.value != 5]
    span = f"{min(ratings):.2f}–{max(ratings):.2f}" if ratings else "-"
    return {
        "title": title,
        "stats": [
            ("AVG", f"{sum(ratings) / len(ratings):.4f}" if ratings else "-"),
            ("RANGE", span),
        ],
        "cards": [card_view(score, start_index + i, level_value(score)) for i, score in enumerate(scores)],
    }


def player_view(player: PlayerChuInfo, scores: list[PlayerChuScore], level_value: LevelValue) -> dict[str, Any]:
    levels = [lv for s in scores if (lv := level_value(s)) is not None]
    op_label = "OVER POWER"
    if player.over_power_progress:
        pct = player.over_power_progress * 100 if player.over_power_progress <= 1 else player.over_power_progress
        op_label = f"OVER POWER · {pct:.2f}%"

    third_metric = (
        ("PLAY COUNT", f"{player.total_play_count:,}") if player.total_play_count else ("COUNT", str(len(scores)))
    )
    metrics = [
        (op_label, f"{player.over_power:,.2f}"),
        ("AVG CONST", f"{sum(levels) / len(levels):.2f}" if levels else "-"),
        third_metric,
    ]
    return {
        "name": halfwidth_ascii(player.name),
        "level": player.level,
        "character": character_url(player),
        "plate": plate_url(player),
        "rating": f"{player.rating:.2f}",
        "tier_key": rating_tier_key(player.rating),
        "trophy": {"name": player.trophy.name, "color": player.trophy.color} if player.trophy else None,
        "metrics": metrics,
    }


def build_chu_bests_html(
    player: PlayerChuInfo,
    bests: PlayerChuBests,
    *,
    provider: str = "lxns",
    level_value: LevelValue = lookup_level_value,
    timestamp: Optional[str] = None,
) -> str:
    """数据 → 完整 HTML，不依赖浏览器。"""
    active_50 = bests.bests + bests.new_bests
    return render_html(
        "chunithm/b30.html.j2",
        FONTS,
        width=WIDTH,
        min_height=MIN_HEIGHT,
        credit=CREDIT,
        repo=REPO,
        source_time=format_footer_time(provider=provider, sync_date=player.upload_time, timestamp=timestamp),
        player=player_view(player, active_50, level_value),
        sections=[
            section_view("BEST 30", bests.bests, level_value),
            section_view("SELECTION 10", bests.selections, level_value),
            section_view("NEW 20", bests.new_bests, level_value),
        ],
    )


async def render_chu_bests(
    player: PlayerChuInfo,
    bests: PlayerChuBests,
    *,
    provider: str = "lxns",
) -> bytes:
    """渲染中二节奏 Best 30 + Selection 10 + New 20 成绩图，返回 PNG。"""
    return await capture(build_chu_bests_html(player, bests, provider=provider), width=WIDTH)
