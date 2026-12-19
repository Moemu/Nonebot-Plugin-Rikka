"""中二节奏成绩图的主题：字体、资源路径与忠实于游戏原始资产的语义键映射。"""

from __future__ import annotations

from typing import Optional

from ...constants import CHU_VERSION_MAP
from ...score.chunithm import PlayerChuInfo, PlayerChuScore
from ..web import DEFAULT_FONTS, MARK_PATH, file_url
from ._config import COVER_DIR, DEFAULT_CHARACTER_ID, ICON_DIR, PLATE_DIR, score_to_rank

FONTS = DEFAULT_FONTS

DIFFICULTY_KEYS: tuple[str, ...] = ("basic", "advanced", "expert", "master", "ultima", "worldsend")

Badge = tuple[str, str]

RANK_BADGES: dict[str, Badge] = {
    "SSS+": ("rank-sssp", "SSS+"),
    "SSS": ("rank-sss", "SSS"),
    "SS+": ("rank-ssp", "SS+"),
    "SS": ("rank-ss", "SS"),
    "S+": ("rank-sp", "S+"),
    "S": ("rank-s", "S"),
    "AAA": ("rank-a", "AAA"),
    "AA": ("rank-a", "AA"),
    "A": ("rank-a", "A"),
    "BBB": ("rank-b", "BBB"),
    "BB": ("rank-b", "BB"),
    "B": ("rank-b", "B"),
    "C": ("rank-c", "C"),
    "D": ("rank-c", "D"),
}

FULL_COMBO_BADGES: dict[str, Badge] = {
    "alljusticecritical": ("chu-ajc", "AJC"),
    "alljustice": ("chu-aj", "AJ"),
    "fullcombo": ("chu-fc", "FC"),
}

CLEAR_BADGES: dict[str, Badge] = {
    "catastrophy": ("chu-cata", "CATA"),
    "absolute": ("chu-abs", "ABS"),
    "brave": ("chu-brave", "BRAVE"),
    "hard": ("chu-hard", "HARD"),
    "clear": ("chu-clear", "CLEAR"),
    "failed": ("chu-failed", "FAILED"),
}

RATING_TIERS: tuple[tuple[float, str], ...] = (
    (17.00, "rainbow"),
    (16.00, "platinum"),
    (15.25, "gold"),
    (14.50, "silver"),
    (13.25, "bronze"),
    (12.00, "purple"),
    (10.00, "red"),
    (7.00, "orange"),
    (0.00, "green"),
)


def rating_tier_key(rating: float) -> str:
    return next(key for limit, key in RATING_TIERS if rating >= limit)


def score_badges(score: PlayerChuScore) -> list[Badge]:
    rank = score_to_rank(score.score)
    badges: list[Badge] = [RANK_BADGES.get(rank, ("rank-c", rank))]
    if score.full_combo is not None and score.full_combo.value in FULL_COMBO_BADGES:
        badges.append(FULL_COMBO_BADGES[score.full_combo.value])
    if score.clear is not None and score.clear.value in CLEAR_BADGES:
        badges.append(CLEAR_BADGES[score.clear.value])
    return badges


def cover_url(score: PlayerChuScore) -> Optional[str]:
    return song_cover_url(score.song_id)


def song_cover_url(song_id: int) -> Optional[str]:
    return file_url(COVER_DIR / f"{song_id}.png")


GENRE_STYLES: dict[str, Badge] = {
    "POPS & ANIME": ("genre-pops", "POPS & ANIME"),
    "流行 & 动漫": ("genre-pops", "流行 & 动漫"),
    "niconico": ("genre-nico", "niconico"),
    "東方Project": ("genre-touhou", "東方Project"),
    "东方Project": ("genre-touhou", "东方Project"),
    "VARIETY": ("genre-variety", "VARIETY"),
    "其他游戏": ("genre-variety", "其他游戏"),
    "イロドリミドリ": ("genre-variety", "イロドリミドリ"),
    "彩绿": ("genre-variety", "彩绿"),
    "ゲキマイ": ("genre-maimai", "ゲキマイ"),
    "音击舞萌": ("genre-maimai", "音击舞萌"),
    "ORIGINAL": ("genre-ongeki", "ORIGINAL"),
    "原创": ("genre-ongeki", "原创"),
    "WORLD'S END": ("genre-utage", "WORLD'S END"),
}


def genre_badge(genre: str) -> Badge:
    clean = genre.strip()
    return GENRE_STYLES.get(clean, ("meta-neutral", clean or "CHUNITHM"))


def version_name(version: int) -> str:
    if version in CHU_VERSION_MAP:
        return CHU_VERSION_MAP[version]
    matched = [k for k in CHU_VERSION_MAP if k <= version]
    return CHU_VERSION_MAP[max(matched)] if matched else str(version)


def character_url(player: PlayerChuInfo) -> Optional[str]:
    char_id = player.character_id if player.character_id is not None else DEFAULT_CHARACTER_ID
    return (
        file_url(ICON_DIR / f"{char_id}.png")
        or file_url(ICON_DIR / f"{DEFAULT_CHARACTER_ID}.png")
        or file_url(ICON_DIR / "CHU_UI_Character_0000_00_02.png")
        or file_url(MARK_PATH)
    )


def plate_url(player: PlayerChuInfo) -> Optional[str]:
    if player.name_plate_id:
        return file_url(PLATE_DIR / f"{player.name_plate_id}.png")
    return None
