"""舞萌 DX 单曲详情 + 游玩成绩合并卡片，交由 ``song.html.j2`` 渲染。"""

from __future__ import annotations

from typing import Any, Literal, Optional, Sequence

from ...functions.song_tags import get_songs_tags, is_song_tags_available
from ...models.song import (
    BuddyNotes,
    MaiSong,
    SongDifficulty,
    SongDifficultyUtage,
    SongNotes,
)
from ...score.maimai import PlayerMaiScore
from ..web import capture, format_footer_time, render_html
from .b50 import CHART_KINDS, CREDIT, REPO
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
SheetKind = Literal["dx", "standard", "utage"]


def calc_dx_stars(dx: int) -> int:
    """根据 DX 分数百分比计算星级 (0-5)。"""
    if dx <= 85:
        return 0
    elif dx <= 90:
        return 1
    elif dx <= 93:
        return 2
    elif dx <= 95:
        return 3
    elif dx <= 97:
        return 4
    else:
        return 5


NOTE_COLUMNS: tuple[str, ...] = ("TOTAL", "TAP", "HOLD", "SLIDE", "TOUCH", "BREAK")

RATING_THRESHOLDS: tuple[tuple[str, str, float, float], ...] = (
    ("rank-sssp", "SSS+", 100.5, 0.224),
    ("rank-sss", "SSS", 100.0, 0.216),
    ("rank-ssp", "SS+", 99.5, 0.211),
    ("rank-ss", "SS", 99.0, 0.208),
    ("rank-sp", "S+", 98.0, 0.203),
    ("rank-s", "S", 97.0, 0.200),
)

_TAG_DIFFS: tuple[tuple[int, Literal["expert", "master", "remaster"]], ...] = (
    (2, "expert"),
    (3, "master"),
    (4, "remaster"),
)


def _resolve_sheet_kind(
    song: MaiSong,
    scores: Optional[Sequence[PlayerMaiScore]],
    song_type: Optional[SheetKind],
) -> SheetKind:
    if song_type is not None:
        if song_type == "utage" and song.difficulties.utage:
            return "utage"
        if song_type == "dx" and song.difficulties.dx:
            return "dx"
        if song_type == "standard" and song.difficulties.standard:
            return "standard"
    if scores:
        raw = scores[0].song_type.value
        if raw == "utage" and song.difficulties.utage:
            return "utage"
        if raw == "dx" and song.difficulties.dx:
            return "dx"
        if raw == "standard" and song.difficulties.standard:
            return "standard"
    if song.difficulties.dx:
        return "dx"
    if song.difficulties.standard:
        return "standard"
    return "utage"


def _format_notes(notes: SongNotes) -> list[str]:
    return [
        str(notes.total),
        str(notes.tap) if notes.tap else "-",
        str(notes.hold) if notes.hold else "-",
        str(notes.slide) if notes.slide else "-",
        str(notes.touch) if notes.touch else "-",
        str(notes.break_) if notes.break_ else "-",
    ]


def _clean_aliases(song_title: str, aliases: Sequence[str]) -> list[str]:
    seen: dict[str, None] = {}
    base = song_title.strip()
    for item in aliases:
        clean = item.strip()
        if clean and clean != base:
            seen[clean] = None
    return list(seen)


def _collect_tags(
    song: MaiSong,
    kind: SheetKind,
    diffs: Sequence[SongDifficulty],
    override: Optional[Sequence[tuple[str, str]]],
) -> list[dict[str, str]]:
    if override is not None:
        return [{"diff_key": diff_key, "name": name} for diff_key, name in override]
    if kind == "utage" or not is_song_tags_available():
        return []
    sheet: Literal["dx", "std"] = "dx" if kind == "dx" else "std"
    seen: set[tuple[str, str]] = set()
    items: list[dict[str, str]] = []
    for idx, diff_key in _TAG_DIFFS:
        if idx >= len(diffs):
            continue
        for tag in get_songs_tags(song.title, sheet, diff_key):
            if (diff_key, tag) not in seen:
                seen.add((diff_key, tag))
                items.append({"diff_key": diff_key, "name": tag})
    return items


def _utage_views(
    utage_list: Sequence[SongDifficultyUtage],
    scores: Optional[Sequence[PlayerMaiScore]],
) -> tuple[Optional[str], list[dict[str, Any]], list[tuple[str, str]], list[dict[str, Any]]]:
    utage = utage_list[0]
    subtitle = f"【{utage.kanji}】{utage.description}".strip() if utage.description else f"【{utage.kanji}】"
    note_rows: list[dict[str, Any]] = []
    if isinstance(utage.notes, BuddyNotes):
        max_dx = (utage.notes.left.total + utage.notes.right.total) * 3
        note_rows.append(
            {
                "diff_key": "utage",
                "constant": f"{utage.kanji} · 1P",
                "fit": "-",
                "notes": _format_notes(utage.notes.left),
            }
        )
        note_rows.append(
            {
                "diff_key": "utage",
                "constant": f"{utage.kanji} · 2P",
                "fit": "-",
                "notes": _format_notes(utage.notes.right),
            }
        )
    else:
        max_dx = utage.notes.total * 3
        note_rows.append(
            {"diff_key": "utage", "constant": utage.kanji or "宴", "fit": "-", "notes": _format_notes(utage.notes)}
        )

    score_rows: list[dict[str, Any]] = []
    score_stats: list[tuple[str, str]] = []
    if scores is not None:
        score = scores[0] if scores else None
        if score is not None:
            stars = score.dx_star or (calc_dx_stars(int(score.dx_score / max_dx * 100)) if max_dx > 0 else 0)
            score_rows.append(
                {
                    "diff_key": "utage",
                    "played": True,
                    "primary": f"{score.achievements:.4f}%",
                    "badges": score_badges(score),
                    "rating": None,
                    "dx_score": f"{score.dx_score}/{max_dx}" if max_dx else str(score.dx_score),
                    "stars": min(stars, 5),
                    "play_count": score.play_count,
                    "has_pc_col": bool(score.play_count),
                }
            )
            score_stats = [("PLAYED", "1/1")]
        else:
            score_rows.append({"diff_key": "utage", "played": False})
            score_stats = [("PLAYED", "0/1")]

    return subtitle, score_rows, score_stats, note_rows


def build_mai_song_html(
    song: MaiSong,
    scores: Optional[Sequence[PlayerMaiScore]] = None,
    *,
    song_type: Optional[SheetKind] = None,
    aliases: Sequence[str] = (),
    tags: Optional[Sequence[tuple[str, str]]] = None,
    provider: Optional[str] = None,
    sync_date: Optional[str] = None,
    timestamp: Optional[str] = None,
) -> str:
    """把舞萌单曲详情与（可选的）玩家单曲成绩整理为完整 HTML。"""
    kind = _resolve_sheet_kind(song, scores, song_type)
    kind_label, kind_style = CHART_KINDS.get(kind, ("SD", "chart-sd"))

    header_badges: list[Badge] = [(kind_style, kind_label), genre_badge(song.genre)]
    if song.map:
        header_badges.append(("meta-neutral", song.map))
    if song.locked:
        header_badges.append(("meta-lock", "需解锁"))

    subtitle: Optional[str] = None
    has_fit = False
    threshold_rows: list[dict[str, Any]] = []
    tag_items: list[dict[str, str]] = []

    if kind == "utage" and song.difficulties.utage:
        subtitle, score_rows, score_stats, note_rows = _utage_views(song.difficulties.utage, scores)
    else:
        diffs = song.difficulties.dx if kind == "dx" else song.difficulties.standard
        has_fit = any(bool(d.level_fit) for d in diffs)

        note_rows = []
        for idx, diff in enumerate(diffs[: len(DIFFICULTY_KEYS)]):
            diff_key = DIFFICULTY_KEYS[idx]
            note_rows.append(
                {
                    "diff_key": diff_key,
                    "constant": f"{diff.level_value:.1f}",
                    "fit": f"{diff.level_fit:.2f}" if diff.level_fit else "-",
                    "notes": _format_notes(diff.notes),
                }
            )

        charter_candidates = [
            (idx, d) for idx, d in enumerate(diffs[: len(DIFFICULTY_KEYS)]) if idx >= 2 and d.level_value > 0
        ] or [(idx, d) for idx, d in enumerate(diffs[: len(DIFFICULTY_KEYS)]) if d.level_value > 0]
        for idx, diff in charter_candidates:
            charter = diff.note_designer.strip() if diff.note_designer else "-"
            threshold_rows.append(
                {
                    "diff_key": DIFFICULTY_KEYS[idx],
                    "charter": charter if charter else "-",
                    "ratings": [
                        str(int(diff.level_value * factor * ach + 1e-9)) for _, _, ach, factor in RATING_THRESHOLDS
                    ],
                }
            )

        score_rows = []
        score_stats = []
        if scores is not None:
            by_diff = {s.song_difficulty.value: s for s in scores if s.song_type.value == kind}
            if not by_diff:
                by_diff = {s.song_difficulty.value: s for s in scores}
            has_any_pc = any(bool(s.play_count) for s in by_diff.values())
            played_count = 0
            for idx, diff in enumerate(diffs[: len(DIFFICULTY_KEYS)]):
                diff_key = DIFFICULTY_KEYS[idx]
                score = by_diff.get(idx)
                if score is not None:
                    played_count += 1
                    max_dx = diff.notes.total * 3
                    stars = score.dx_star or (calc_dx_stars(int(score.dx_score / max_dx * 100)) if max_dx > 0 else 0)
                    score_rows.append(
                        {
                            "diff_key": diff_key,
                            "played": True,
                            "primary": f"{score.achievements:.4f}%",
                            "badges": score_badges(score),
                            "rating": int(score.dx_rating),
                            "dx_score": f"{score.dx_score}/{max_dx}" if max_dx else str(score.dx_score),
                            "stars": min(stars, 5),
                            "play_count": score.play_count,
                            "has_pc_col": has_any_pc,
                        }
                    )
                else:
                    score_rows.append({"diff_key": diff_key, "played": False})
            score_stats = [("PLAYED", f"{played_count}/{len(diffs[: len(DIFFICULTY_KEYS)])}")]

        tag_items = _collect_tags(song, kind, diffs, tags)

    song_view = {
        "cover": song_cover_url(song.id),
        "badges": header_badges,
        "title": song.title,
        "artist": song.artist,
        "subtitle": subtitle,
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
        has_fit=has_fit,
        note_columns=NOTE_COLUMNS,
        note_rows=note_rows,
        threshold_headers=[(style_key, label) for style_key, label, _, _ in RATING_THRESHOLDS],
        threshold_rows=threshold_rows,
        tags=tag_items,
        aliases=_clean_aliases(song.title, aliases),
    )


async def render_mai_song(
    song: MaiSong,
    scores: Optional[Sequence[PlayerMaiScore]] = None,
    *,
    song_type: Optional[SheetKind] = None,
    aliases: Sequence[str] = (),
    provider: Optional[str] = None,
    sync_date: Optional[str] = None,
) -> bytes:
    """渲染舞萌单曲详情与游玩成绩合并卡，返回 PNG。"""
    html = build_mai_song_html(
        song,
        scores,
        song_type=song_type,
        aliases=aliases,
        provider=provider,
        sync_date=sync_date,
    )
    return await capture(html, width=WIDTH)
