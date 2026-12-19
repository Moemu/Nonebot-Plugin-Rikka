"""舞萌 Best 50 成绩图：把成绩数据整理成视图字典，交给 ``maimai/b50.html.j2`` 渲染。"""

from __future__ import annotations

from typing import Any, Callable, Optional

from ...database.crud import MaiSongORM
from ...functions.analysis import PlayerStrength
from ...models.song import BuddyNotes
from ...score.maimai import PlayerMaiB50, PlayerMaiInfo, PlayerMaiScore
from ..web import capture, format_footer_time, halfwidth_ascii, render_html
from .theme import (
    DIFFICULTY_KEYS,
    FONTS,
    avatar_url,
    cover_url,
    dan_info,
    plate_url,
    rating_tier_key,
    score_badges,
)

WIDTH = 1440
MIN_HEIGHT = 1619
"""满 50 曲（Best 35 + Best 15 共 10 行）时的整页高度。"""
CREDIT = "by Muika (@Moemu)"
REPO = "github.com/Moemu/Nonebot-Plugin-Rikka"

MaxDxScore = Callable[[PlayerMaiScore], Optional[int]]

CHART_KINDS: dict[str, tuple[str, str]] = {
    "dx": ("DX", "chart-dx"),
    "utage": ("宴", "chart-utage"),
}


def lookup_max_dx_score(score: PlayerMaiScore) -> Optional[int]:
    """谱面物量 × 3；曲库未命中时返回 ``None``，卡片只显示当前 DX 分。"""
    base_id = score.song_id % 10000 if score.song_id < 100000 else score.song_id
    song = MaiSongORM.get_song_sync(score.song_id) or MaiSongORM.get_song_sync(base_id)
    if song is None:
        return None
    if score.song_type.value == "utage":
        if not song.difficulties.utage:
            return None
        notes = song.difficulties.utage[0].notes
        total = notes.left.total + notes.right.total if isinstance(notes, BuddyNotes) else notes.total
        return total * 3
    charts = song.difficulties.dx if score.song_type.value == "dx" else song.difficulties.standard
    index = score.song_difficulty.value
    return charts[index].notes.total * 3 if index < len(charts) else None


def card_view(score: PlayerMaiScore, max_dx_score: Optional[int]) -> dict[str, Any]:
    level = f"{score.song_level_value:.1f}" if score.song_level_value else score.song_level
    kind, kind_style = CHART_KINDS.get(score.song_type.value, ("SD", "chart-sd"))
    diff_idx = min(max(score.song_difficulty.value, 0), len(DIFFICULTY_KEYS) - 1)
    diff_key = "utage" if score.song_type.value == "utage" else DIFFICULTY_KEYS[diff_idx]
    return {
        "cover": cover_url(score),
        "kind": kind,
        "kind_style": kind_style,
        "title": score.song_name,
        "achievements": f"{score.achievements:.4f}",
        "diff_key": diff_key,
        "level": level,
        "rating": int(score.dx_rating),
        "badges": score_badges(score),
        "song_id": score.song_id,
        "play_count": score.play_count,
        "stars": min(score.dx_star or 0, 5),
        "dx_score": f"{score.dx_score}/{max_dx_score}" if max_dx_score else str(score.dx_score),
    }


def section_view(title: str, scores: list[PlayerMaiScore], max_dx: MaxDxScore) -> dict[str, Any]:
    ratings = [int(score.dx_rating) for score in scores if score.song_type.value != "utage"]
    span = f"{min(ratings)}–{max(ratings)}" if ratings else "-"
    return {
        "title": title,
        "stats": [
            ("AVG", f"{sum(ratings) / len(ratings):.1f}" if ratings else "-"),
            ("RANGE", span),
        ],
        "cards": [card_view(score, max_dx(score)) for score in scores],
    }


def player_view(player: PlayerMaiInfo, metrics: list[tuple[str, str]]) -> dict[str, Any]:
    dan = dan_info(player.course_rank)
    return {
        "name": halfwidth_ascii(player.name),
        "avatar": avatar_url(player),
        "plate": plate_url(player),
        "rating": player.rating,
        "tier_key": rating_tier_key(player.rating),
        "dan": {"name": dan[0], "tone": dan[1]} if dan else None,
        "trophy": {"name": player.trophy.name, "color": player.trophy.color.value.lower()} if player.trophy else None,
        "metrics": metrics,
    }


def build_best50_html(
    player: PlayerMaiInfo,
    best50: PlayerMaiB50,
    *,
    provider: Optional[str] = None,
    max_dx_score: MaxDxScore = lookup_max_dx_score,
    timestamp: Optional[str] = None,
    analysis: Optional[PlayerStrength] = None,
) -> str:
    """数据 → 完整 HTML，不依赖浏览器；传入 ``analysis`` 时在页面底部追加成分分析。"""
    all_scores = best50.standard + best50.dx
    levels = [s.song_level_value for s in all_scores if s.song_level_value]
    metrics = [
        ("BEST 35", str(sum(int(s.dx_rating) for s in best50.standard))),
        ("BEST 15", str(sum(int(s.dx_rating) for s in best50.dx))),
        ("AVG CONST", f"{sum(levels) / len(levels):.2f}" if levels else "-"),
    ]

    from .analysis import analysis_view

    return render_html(
        "maimai/b50.html.j2",
        FONTS,
        width=WIDTH,
        min_height=MIN_HEIGHT,
        credit=CREDIT,
        repo=REPO,
        source_time=format_footer_time(provider=provider, sync_date=player.upload_time, timestamp=timestamp),
        player=player_view(player, metrics),
        sections=[
            section_view("BEST 35", best50.standard, max_dx_score),
            section_view("BEST 15", best50.dx, max_dx_score),
        ],
        analysis=analysis_view(analysis) if analysis else None,
    )


async def render_best50(
    player: PlayerMaiInfo,
    best50: PlayerMaiB50,
    *,
    provider: Optional[str] = None,
    analysis: Optional[PlayerStrength] = None,
) -> bytes:
    """渲染玩家 Best 50 成绩图，返回 PNG。"""
    return await capture(build_best50_html(player, best50, provider=provider, analysis=analysis), width=WIDTH)
