"""中二节奏单曲详情 + 游玩成绩合并卡片，交由 ``song.html.j2`` 渲染。"""

from __future__ import annotations

from typing import Any, Optional, Sequence

from ...models.chu_song import ChuSong, ChuSongNotes
from ...score.chunithm import PlayerChuScore
from ..web import capture, format_footer_time, render_html
from .b30 import CREDIT, REPO
from .theme import (
    DIFFICULTY_KEYS,
    FONTS,
    Badge,
    genre_badge,
    score_badges,
    song_cover_url,
    version_name,
)

WIDTH = 1080

NOTE_COLUMNS: tuple[str, ...] = ("TOTAL", "TAP", "HOLD", "SLIDE", "AIR", "FLICK")

RATING_THRESHOLDS: tuple[tuple[str, str, float], ...] = (
    ("rank-sssp", "SSS+", 2.15),
    ("rank-sss", "SSS", 2.00),
    ("rank-ssp", "SS+", 1.50),
    ("rank-ss", "SS", 1.00),
    ("rank-sp", "S+", 0.60),
    ("rank-s", "S", 0.00),
)


def _format_notes(notes: ChuSongNotes) -> list[str]:
    return [
        str(notes.total),
        str(notes.tap) if notes.tap else "-",
        str(notes.hold) if notes.hold else "-",
        str(notes.slide) if notes.slide else "-",
        str(notes.air) if notes.air else "-",
        str(notes.flick) if notes.flick else "-",
    ]


def _clean_aliases(song_title: str, aliases: Sequence[str]) -> list[str]:
    seen: dict[str, None] = {}
    base = song_title.strip()
    for item in aliases:
        clean = item.strip()
        if clean and clean != base:
            seen[clean] = None
    return list(seen)


def build_chu_song_html(
    song: ChuSong,
    scores: Optional[Sequence[PlayerChuScore]] = None,
    *,
    aliases: Sequence[str] = (),
    provider: Optional[str] = None,
    sync_date: Optional[str] = None,
    timestamp: Optional[str] = None,
) -> str:
    """把中二节奏单曲详情与（可选的）玩家单曲成绩整理为完整 HTML。"""
    diffs = song.difficulties.difficulties
    header_badges: list[Badge] = [genre_badge(song.genre)]

    note_rows: list[dict[str, Any]] = []
    for diff in diffs:
        diff_idx = min(max(int(diff.difficulty), 0), len(DIFFICULTY_KEYS) - 1)
        diff_key = DIFFICULTY_KEYS[diff_idx]
        if diff.difficulty == 5 or diff.level_value <= 0:
            constant = f"{diff.kanji or ''} {diff.level}".strip() or diff.level
        else:
            constant = f"{diff.level_value:.1f}"
        note_rows.append(
            {
                "diff_key": diff_key,
                "constant": constant,
                "fit": "-",
                "notes": _format_notes(diff.notes),
            }
        )

    charter_candidates = [d for d in diffs if int(d.difficulty) >= 2 and d.level_value > 0] or [
        d for d in diffs if d.level_value > 0
    ]
    threshold_rows: list[dict[str, Any]] = []
    for diff in charter_candidates:
        diff_idx = min(max(int(diff.difficulty), 0), len(DIFFICULTY_KEYS) - 1)
        charter = diff.note_designer.strip() if diff.note_designer else "-"
        threshold_rows.append(
            {
                "diff_key": DIFFICULTY_KEYS[diff_idx],
                "charter": charter if charter else "-",
                "ratings": [f"{diff.level_value + bonus:.2f}" for _, _, bonus in RATING_THRESHOLDS],
            }
        )

    score_rows: list[dict[str, Any]] = []
    score_stats: list[tuple[str, str]] = []
    if scores is not None:
        by_diff = {s.song_difficulty.value: s for s in scores}
        played_count = 0
        for diff in diffs:
            diff_idx = min(max(int(diff.difficulty), 0), len(DIFFICULTY_KEYS) - 1)
            diff_key = DIFFICULTY_KEYS[diff_idx]
            score = by_diff.get(int(diff.difficulty))
            if score is not None:
                played_count += 1
                score_rows.append(
                    {
                        "diff_key": diff_key,
                        "played": True,
                        "primary": f"{score.score:,}",
                        "badges": score_badges(score),
                        "rating": f"{score.rating:.2f}" if diff.difficulty != 5 and score.rating > 0 else None,
                        "dx_score": None,
                        "stars": 0,
                        "play_count": None,
                        "has_pc_col": False,
                    }
                )
            else:
                score_rows.append({"diff_key": diff_key, "played": False})
        score_stats = [("PLAYED", f"{played_count}/{len(diffs)}")]

    song_view = {
        "cover": song_cover_url(song.id),
        "badges": header_badges,
        "title": song.title,
        "artist": song.artist,
        "subtitle": None,
        "metrics": [
            ("SONG ID", str(song.id)),
            ("BPM", str(song.bpm)),
            ("VERSION", version_name(song.version)),
        ],
    }

    return render_html(
        "song.html.j2",
        FONTS,
        width=WIDTH,
        credit=CREDIT,
        repo=REPO,
        source_time=format_footer_time(provider=provider, sync_date=sync_date, timestamp=timestamp),
        song=song_view,
        score_rows=score_rows,
        score_stats=score_stats,
        has_fit=False,
        note_columns=NOTE_COLUMNS,
        note_rows=note_rows,
        threshold_headers=[(style_key, label) for style_key, label, _ in RATING_THRESHOLDS],
        threshold_rows=threshold_rows,
        tags=[],
        aliases=_clean_aliases(song.title, aliases),
    )


async def render_chu_song(
    song: ChuSong,
    scores: Optional[Sequence[PlayerChuScore]] = None,
    *,
    aliases: Sequence[str] = (),
    provider: Optional[str] = None,
    sync_date: Optional[str] = None,
) -> bytes:
    """渲染中二节奏单曲详情与游玩成绩合并卡，返回 PNG。"""
    html = build_chu_song_html(
        song,
        scores,
        aliases=aliases,
        provider=provider,
        sync_date=sync_date,
    )
    return await capture(html, width=WIDTH)
