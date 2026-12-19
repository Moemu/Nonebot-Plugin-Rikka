"""舞萌成绩图的主题：字体、资源路径与忠实于游戏原始资产的标签映射。"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from ...constants import MAI_VERSION_MAP
from ...score.maimai import PlayerMaiCollection, PlayerMaiInfo, PlayerMaiScore
from ..web import DEFAULT_FONTS, MARK_PATH, file_url
from ._config import (
    COVER_DIR,
    DEFAULT_ICON_ID,
    DEFAULT_PLATE_ID,
    ICON_DIR,
    PIC_DIR,
    PLATE_DIR,
)

FONTS = DEFAULT_FONTS

DIFFICULTY_KEYS: tuple[str, ...] = ("basic", "advanced", "expert", "master", "remaster")

Badge = tuple[str, str]
"""(LABEL_STYLE 键, 显示文字)"""

RATE_BADGES: dict[str, Badge] = {
    "sssp": ("rank-sssp", "SSS+"),
    "sss": ("rank-sss", "SSS"),
    "ssp": ("rank-ssp", "SS+"),
    "ss": ("rank-ss", "SS"),
    "sp": ("rank-sp", "S+"),
    "s": ("rank-s", "S"),
    "aaa": ("rank-a", "AAA"),
    "aa": ("rank-a", "AA"),
    "a": ("rank-a", "A"),
    "bbb": ("rank-b", "BBB"),
    "bb": ("rank-b", "BB"),
    "b": ("rank-b", "B"),
    "c": ("rank-c", "C"),
    "d": ("rank-c", "D"),
}

FC_BADGES: dict[str, Badge] = {
    "app": ("combo-app", "AP+"),
    "ap": ("combo-ap", "AP"),
    "fcp": ("combo-fcp", "FC+"),
    "fc": ("combo-fc", "FC"),
}

FS_BADGES: dict[str, Badge] = {
    "fsdp": ("sync-fdxp", "FDX+"),
    "fsd": ("sync-fdx", "FDX"),
    "fsp": ("sync-fsp", "FS+"),
    "fs": ("sync-fs", "FS"),
    "sync": ("sync-sync", "SYNC"),
}

COURSE_NAMES: dict[int, str] = {
    0: "初心者",
    1: "初段",
    2: "二段",
    3: "三段",
    4: "四段",
    5: "五段",
    6: "六段",
    7: "七段",
    8: "八段",
    9: "九段",
    10: "十段",
    11: "真初段",
    12: "真二段",
    13: "真三段",
    14: "真四段",
    15: "真五段",
    16: "真六段",
    17: "真七段",
    18: "真八段",
    19: "真九段",
    20: "真十段",
    21: "真皆传",
    22: "里皆传",
}

RATING_PILL_TIERS: tuple[tuple[int, str], ...] = (
    (15000, "rainbow"),
    (14500, "gold"),
    (14000, "gold"),
    (13000, "silver"),
    (12000, "bronze"),
    (10000, "purple"),
    (7000, "red"),
    (4000, "orange"),
    (0, "green"),
)


def rating_tier_key(rating: int) -> str:
    return next(key for limit, key in RATING_PILL_TIERS if rating >= limit)


def dan_info(course_rank: int) -> Optional[tuple[str, str]]:
    name = COURSE_NAMES.get(course_rank)
    if name is None:
        return None
    if course_rank == 0:
        return (name, "rookie")
    if course_rank <= 10:
        return (name, "normal")
    if course_rank <= 20:
        return (name, "shin")
    return (name, "kaiden")


def score_badges(score: PlayerMaiScore) -> list[Badge]:
    badges: list[Badge] = [RATE_BADGES.get(score.rate.value, ("rank-c", score.rate.value.upper()))]
    if score.fc is not None and score.fc.value in FC_BADGES:
        badges.append(FC_BADGES[score.fc.value])
    if score.fs is not None and score.fs.value in FS_BADGES:
        badges.append(FS_BADGES[score.fs.value])
    return badges


def cover_url(score: PlayerMaiScore) -> Optional[str]:
    return song_cover_url(score.song_id)


def song_cover_url(song_id: int) -> Optional[str]:
    for candidate in (song_id, song_id + 10000, song_id % 10000):
        if candidate != 0 and (url := file_url(COVER_DIR / f"{candidate}.png")):
            return url
    return file_url(COVER_DIR / "0.png") if song_id == 0 else None


GENRE_STYLES: dict[str, Badge] = {
    "POPSアニメ": ("genre-pops", "POPS & アニメ"),
    "POPS & アニメ": ("genre-pops", "POPS & アニメ"),
    "流行&动漫": ("genre-pops", "流行 & 动漫"),
    "niconicoボーカロイド": ("genre-nico", "niconico & ボーカロイド"),
    "niconico & ボーカロイド": ("genre-nico", "niconico & ボーカロイド"),
    "東方Project": ("genre-touhou", "東方Project"),
    "东方Project": ("genre-touhou", "東方Project"),
    "ゲームバラエティ": ("genre-variety", "ゲーム & バラエティ"),
    "ゲーム & バラエティ": ("genre-variety", "ゲーム & バラエティ"),
    "其他游戏": ("genre-variety", "其他游戏"),
    "maimai": ("genre-maimai", "maimai"),
    "舞萌": ("genre-maimai", "舞萌"),
    "オンゲキCHUNITHM": ("genre-ongeki", "オンゲキ & CHUNITHM"),
    "オンゲキ & CHUNITHM": ("genre-ongeki", "オンゲキ & CHUNITHM"),
    "音击&中二节奏": ("genre-ongeki", "音击 & 中二节奏"),
    "宴会場": ("genre-utage", "宴会場"),
}


def genre_badge(genre: str) -> Badge:
    clean = genre.strip()
    return GENRE_STYLES.get(clean, ("meta-neutral", clean or "maimai"))


def version_name(version: int) -> str:
    if version in MAI_VERSION_MAP:
        return MAI_VERSION_MAP[version]
    code = version // 100 if version >= 1000 else version
    if code in MAI_VERSION_MAP:
        return MAI_VERSION_MAP[code]
    matched = [k for k in MAI_VERSION_MAP if k <= code]
    return MAI_VERSION_MAP[max(matched)] if matched else str(version)


def _collection_url(
    folder: Path,
    item: Optional[PlayerMaiCollection],
    default_id: int,
    legacy_fallback: str,
) -> Optional[str]:
    if item is not None and (url := file_url(folder / f"{item.id}.png")):
        return url
    if url := file_url(folder / f"{default_id}.png"):
        return url
    return file_url(PIC_DIR / legacy_fallback)


def avatar_url(player: PlayerMaiInfo) -> Optional[str]:
    return _collection_url(ICON_DIR, player.icon, DEFAULT_ICON_ID, "UI_Icon_309503.png") or file_url(MARK_PATH)


def plate_url(player: PlayerMaiInfo) -> Optional[str]:
    return _collection_url(PLATE_DIR, player.name_plate, DEFAULT_PLATE_ID, "UI_Plate_300501.png")
