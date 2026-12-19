from __future__ import annotations

import json
from pathlib import Path
from typing import Literal, Optional

from aiohttp import ClientSession, ClientTimeout
from nonebot import logger
from typing_extensions import TypedDict

from ..config import config
from ..constants import USER_AGENT

_DXRATING_TAGS_URL = "https://miruku.dxrating.net/api/v1/tags"
_SONG_TAGS_FILE = Path(config.static_resource_path) / "combined_tags.json"


class DxRatingTag(TypedDict):
    id: int
    localized_name: dict[str, str]
    localized_description: dict[str, str]
    group_id: int


class DxRatingTagGroup(TypedDict):
    id: int
    localized_name: dict[str, str]


class DxRatingTagSong(TypedDict):
    song_id: str
    """In fact, this is song name."""
    sheet_type: Literal["dx", "std"]
    sheet_difficulty: Literal["remaster", "master", "expert"]
    tag_id: int


class DxRatingCombinedTags(TypedDict):
    tags: list[DxRatingTag]
    tagGroups: list[DxRatingTagGroup]
    tagSongs: list[DxRatingTagSong]


SONG_TAGS_DATA_AVAILABLE: bool = False
_SONG_TAGS_DATA: DxRatingCombinedTags = {"tags": [], "tagGroups": [], "tagSongs": []}


def reload_song_tags() -> bool:
    """从磁盘重新加载 ``combined_tags.json``，返回标签数据是否可用。"""
    global SONG_TAGS_DATA_AVAILABLE, _SONG_TAGS_DATA
    if _SONG_TAGS_FILE.exists() and _SONG_TAGS_FILE.stat().st_size > 0:
        _SONG_TAGS_DATA = json.loads(_SONG_TAGS_FILE.read_text(encoding="utf-8"))
        SONG_TAGS_DATA_AVAILABLE = bool(_SONG_TAGS_DATA.get("tags") and _SONG_TAGS_DATA.get("tagSongs"))
    else:
        _SONG_TAGS_DATA = {"tags": [], "tagGroups": [], "tagSongs": []}
        SONG_TAGS_DATA_AVAILABLE = False
    return SONG_TAGS_DATA_AVAILABLE


def is_song_tags_available() -> bool:
    """实时返回乐曲标签数据是否可用（支持 ``.update tags`` 热重载）。"""
    return SONG_TAGS_DATA_AVAILABLE


async def update_local_tags_file() -> int:
    """从 DXRating 上游拉取最新谱面标签并保存到 ``combined_tags.json``，返回标签关联条数。"""
    _SONG_TAGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = _SONG_TAGS_FILE.with_suffix(".json.tmp")
    timeout = ClientTimeout(total=30)
    async with ClientSession(timeout=timeout, headers={"User-Agent": USER_AGENT}) as session:
        async with session.get(_DXRATING_TAGS_URL) as resp:
            resp.raise_for_status()
            content: DxRatingCombinedTags = await resp.json()

    if not isinstance(content, dict) or "tags" not in content or "tagSongs" not in content:
        raise ValueError("DXRating 标签接口返回格式异常")

    tmp.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
    tmp.replace(_SONG_TAGS_FILE)
    reload_song_tags()
    count = len(_SONG_TAGS_DATA.get("tagSongs", []))
    logger.info(f"已更新本地 combined_tags.json，共 {count} 条谱面标签关联")
    return count


reload_song_tags()


def get_songs_tags(
    song_name: str, song_type: Literal["dx", "std"], song_difficulty: Literal["remaster", "master", "expert"]
) -> list[str]:
    if not SONG_TAGS_DATA_AVAILABLE:
        return []
    tags = []
    for tag_song in _SONG_TAGS_DATA["tagSongs"]:
        if (
            tag_song["song_id"] == song_name
            and tag_song["sheet_type"] == song_type
            and tag_song["sheet_difficulty"] == song_difficulty.lower()
        ):
            tag_id = tag_song["tag_id"]
            for tag in _SONG_TAGS_DATA["tags"]:
                if tag["id"] == tag_id:
                    tags.append(tag["localized_name"].get("zh-Hans", "未知标签"))
                    break
    return tags


def get_song_by_tags(
    tags: list[str],
    song_type: Optional[Literal["dx", "std"]] = None,
    song_difficulty: Optional[Literal["remaster", "master", "expert"]] = None,
) -> list[str]:
    if not SONG_TAGS_DATA_AVAILABLE:
        return []
    song_names = []
    tag_ids = []
    for tag in _SONG_TAGS_DATA["tags"]:
        if tag["localized_name"].get("zh-Hans", "未知标签") in tags:
            tag_ids.append(tag["id"])
    for tag_song in _SONG_TAGS_DATA["tagSongs"]:
        if tag_song["tag_id"] in tag_ids:
            if song_type and tag_song["sheet_type"] != song_type:
                continue
            if song_difficulty and tag_song["sheet_difficulty"] != song_difficulty:
                continue
            song_names.append(tag_song["song_id"])
    return list(set(song_names))
