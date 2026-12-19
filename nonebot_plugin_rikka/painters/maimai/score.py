"""舞萌成绩列表图（Recent 50 / 分页成绩列表）与推分推荐图。

``render_scorelist`` 与 ``b50`` 共用同一套 Jinja2 模板与卡片样式。
"""

from __future__ import annotations

from typing import Any, Optional

from ...functions.recommend_songs import RecommendSong, RecommendSongs
from ...score.maimai import PlayerMaiInfo, PlayerMaiScore
from ..web import capture, format_footer_time, render_html
from .b50 import (
    CHART_KINDS,
    CREDIT,
    REPO,
    WIDTH,
    MaxDxScore,
    lookup_max_dx_score,
    player_view,
    section_view,
)
from .theme import DIFFICULTY_KEYS, FONTS, song_cover_url

MIN_HEIGHT = 1573
"""单分区满 50 曲（10 行 × 5 列）时的整页高度。"""


def build_scorelist_html(
    player: PlayerMaiInfo,
    scores: list[PlayerMaiScore],
    title: str = "RECENT 50",
    *,
    provider: Optional[str] = None,
    max_dx_score: MaxDxScore = lookup_max_dx_score,
    timestamp: Optional[str] = None,
) -> str:
    """把单分区成绩列表（Recent 50 / 条件筛选列表）渲染为完整 HTML。"""
    page_scores = scores[:50]
    levels = [s.song_level_value for s in page_scores if s.song_level_value]
    avg_ach = f"{sum(s.achievements for s in page_scores) / len(page_scores):.2f}%" if page_scores else "-"
    metrics = [
        ("COUNT", str(len(page_scores))),
        ("AVG ACH", avg_ach),
        ("AVG CONST", f"{sum(levels) / len(levels):.2f}" if levels else "-"),
    ]

    return render_html(
        "maimai/b50.html.j2",
        FONTS,
        width=WIDTH,
        min_height=MIN_HEIGHT,
        credit=CREDIT,
        repo=REPO,
        source_time=format_footer_time(provider=provider, sync_date=player.upload_time, timestamp=timestamp),
        player=player_view(player, metrics),
        sections=[section_view(title, page_scores, max_dx_score)],
        analysis=None,
    )


async def render_scorelist(
    player: PlayerMaiInfo,
    scores: list[PlayerMaiScore],
    title: str = "RECENT 50",
    *,
    provider: Optional[str] = None,
) -> bytes:
    """渲染舞萌 Recent 50 / 分页成绩列表，返回 PNG。"""
    return await capture(build_scorelist_html(player, scores, title, provider=provider), width=WIDTH)


def recommend_card_view(song: RecommendSong, floor: int) -> dict[str, Any]:
    kind, kind_style = CHART_KINDS.get(song.type, ("SD", "chart-sd"))
    diff_key = DIFFICULTY_KEYS[min(max(song.level_index, 0), len(DIFFICULTY_KEYS) - 1)]
    return {
        "cover": song_cover_url(song.song_id),
        "kind": kind,
        "kind_style": kind_style,
        "title": song.title,
        "diff_key": diff_key,
        "song_id": song.song_id,
        "level": f"{song.difficulty_value:.1f}",
        "fit": f"{song.difficulty_value_fit:.2f}",
        "target": f"{song.target_achievements:.4f}",
        "current": f"{song.old_achievements:.4f}" if song.old_achievements else None,
        "rating": song.target_dx_rating,
        "gain": song.target_dx_rating - floor,
    }


def recommend_section_view(title: str, songs: list[RecommendSong], floor: int) -> dict[str, Any]:
    gains = [song.target_dx_rating - floor for song in songs]
    return {
        "title": title,
        "stats": [
            ("AVG GAIN", f"+{sum(gains) / len(gains):.1f}" if gains else "-"),
            ("MAX GAIN", f"+{max(gains)}" if gains else "-"),
        ],
        "cards": [recommend_card_view(song, floor) for song in songs],
    }


def build_recommend_html(
    player: PlayerMaiInfo,
    songs: RecommendSongs,
    *,
    min_dx_rating: int,
    provider: Optional[str] = None,
    timestamp: Optional[str] = None,
) -> str:
    """推分推荐数据 → 完整 HTML；卡片上的 Rating 增量相对 B50 底线 ``min_dx_rating`` 计算。"""
    picks = songs.old_version + songs.new_version
    levels = [song.difficulty_value for song in picks]
    metrics = [
        ("B50 FLOOR", str(min_dx_rating)),
        ("COUNT", str(len(picks))),
        ("AVG CONST", f"{sum(levels) / len(levels):.2f}" if levels else "-"),
    ]

    return render_html(
        "maimai/recommend.html.j2",
        FONTS,
        width=WIDTH,
        credit=CREDIT,
        repo=REPO,
        source_time=format_footer_time(provider=provider, sync_date=player.upload_time, timestamp=timestamp),
        player=player_view(player, metrics),
        sections=[
            recommend_section_view("旧版本谱面推荐", songs.old_version, min_dx_rating),
            recommend_section_view("新版本谱面推荐", songs.new_version, min_dx_rating),
        ],
    )


async def render_recommend(
    player: PlayerMaiInfo,
    songs: RecommendSongs,
    *,
    min_dx_rating: int,
    provider: Optional[str] = None,
) -> bytes:
    """渲染推分推荐图，返回 PNG。"""
    return await capture(
        build_recommend_html(player, songs, min_dx_rating=min_dx_rating, provider=provider), width=WIDTH
    )
