from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import ROUND_DOWN, Decimal
from typing import Any, Iterable, Literal, Mapping, Optional, TypeVar

from nonebot_plugin_orm import async_scoped_session

from ...constants import MAI_RATING_NEW_VERSION
from ...database import MaiPlayCountORM, MaiSongORM
from ...models.song import MaiSong, SongNotes
from ...models.song import SongDifficulty as MaiSongDifficulty
from ._schema import PlayerMaiB50, PlayerMaiScore, ScoreFCType, SongDifficulty, SongType

S = TypeVar("S", bound=list[PlayerMaiScore] | PlayerMaiB50)

DX_STAR_THRESHOLDS: tuple[float, ...] = (0.85, 0.90, 0.93, 0.95, 0.97)


def get_current_rating_version() -> int:
    """返回现版本谱面的版本下界（1.60 客户端 OldFlag 阈值 25500；2026 与 2027 谱面同属现版本）。"""
    return MAI_RATING_NEW_VERSION


def parse_version_code(version: int | str | None, fallback: int = 0) -> int:
    """将曲目或谱面版本号标准化为 5 位整数（例如 260 -> 26000, '26000' -> 26000）。"""
    if version is None or version == "":
        return fallback
    try:
        value = int(version)
    except (TypeError, ValueError):
        return fallback
    if 0 < value < 1000:
        return value * 100
    return value


def get_chart_difficulty(
    song: MaiSong,
    song_type: SongType,
    difficulty: int,
) -> Optional[MaiSongDifficulty]:
    """根据谱面类型和难度索引从本地曲目中查找对应谱面定义。"""
    if song_type == SongType.DX:
        diffs = song.difficulties.dx
    elif song_type == SongType.STANDARD:
        diffs = song.difficulties.standard
    else:
        return None

    for item in diffs:
        if item.difficulty == difficulty:
            return item
    if 0 <= difficulty < len(diffs):
        return diffs[difficulty]
    return None


def get_chart_version(
    song: MaiSong,
    song_type: SongType,
    difficulty: int,
) -> int:
    """获取指定谱面的 5 位版本号，缺省时回退到曲目主版本号。"""
    song_ver = parse_version_code(song.version, 0)
    chart_diff = get_chart_difficulty(song, song_type, difficulty)
    if chart_diff is None:
        return song_ver
    return parse_version_code(chart_diff.version, song_ver)


def get_chart_max_dx_score(diff: MaiSongDifficulty) -> int:
    """根据谱面物量计算理论最高 DX 分数。"""
    notes = diff.notes
    if isinstance(notes, SongNotes):
        total = notes.total or (notes.tap + notes.hold + notes.slide + notes.touch + notes.break_)
        return total * 3
    if isinstance(notes, dict):
        total = int(notes.get("total", 0))
        if not total:
            total = sum(int(notes.get(k, 0)) for k in ("tap", "hold", "slide", "touch", "break_", "break"))
        return total * 3
    return 0


def calculate_dx_star(dx_score: int, max_dx_score: int) -> int:
    """根据 DX 分数与理论满分计算 DX 星级（0~5）。"""
    if dx_score <= 0 or max_dx_score <= 0:
        return 0
    ratio = dx_score / max_dx_score
    for star, threshold in enumerate(DX_STAR_THRESHOLDS):
        if ratio < threshold:
            return star
    return 5


async def ensure_songs_cache(session: Optional[async_scoped_session] = None) -> dict[int, MaiSong]:
    """确保本地曲库内存缓存已加载，返回 song_id -> MaiSong 映射。"""
    if not MaiSongORM._cache and session is not None:
        await MaiSongORM.refresh_cache(session)
    return MaiSongORM._cache


def enrich_score_metadata(
    score: PlayerMaiScore,
    songs_map: Mapping[int, MaiSong],
) -> PlayerMaiScore:
    """用本地曲库补全单条成绩的 DX 星级、定数、曲名与标级（不修改入参对象）。"""
    base_id = score.song_id % 10000 if score.song_id < 100000 else score.song_id
    song = songs_map.get(base_id)
    if song is None:
        return score

    diff = get_chart_difficulty(song, score.song_type, score.song_difficulty.value)
    dx_star = score.dx_star
    song_level_value = score.song_level_value
    song_level = score.song_level
    song_name = score.song_name or song.title

    if diff is not None:
        if dx_star == 0 and score.dx_score > 0:
            dx_star = calculate_dx_star(score.dx_score, get_chart_max_dx_score(diff))
        if song_level_value is None:
            song_level_value = diff.level_value
        if not song_level:
            song_level = diff.level

    if (
        dx_star == score.dx_star
        and song_level_value == score.song_level_value
        and song_level == score.song_level
        and song_name == score.song_name
    ):
        return score

    return replace(
        score,
        song_name=song_name,
        song_level=song_level,
        song_level_value=song_level_value,
        dx_star=dx_star,
    )


def enrich_scores_metadata(
    scores: Iterable[PlayerMaiScore],
    songs_map: Mapping[int, MaiSong],
) -> list[PlayerMaiScore]:
    """批量补全成绩列表的本地曲库元数据。"""
    return [enrich_score_metadata(score, songs_map) for score in scores]


def _score_rank_key(score: PlayerMaiScore) -> tuple[float, int, float]:
    return (score.dx_rating or 0.0, score.dx_score or 0, score.achievements or 0.0)


def deduplicate_scores(scores: Iterable[PlayerMaiScore]) -> list[PlayerMaiScore]:
    """按 (song_id, song_type, song_difficulty) 去重，保留表现更优的记录。"""
    unique: dict[tuple[int, SongType, SongDifficulty], PlayerMaiScore] = {}
    for score in scores:
        key = (score.song_id, score.song_type, score.song_difficulty)
        prev = unique.get(key)
        if prev is None or _score_rank_key(score) > _score_rank_key(prev):
            unique[key] = score
    return list(unique.values())


def split_scores_by_version(
    scores: Iterable[PlayerMaiScore],
    songs_map: Mapping[int, MaiSong],
    current_version: Optional[int] = None,
) -> tuple[list[PlayerMaiScore], list[PlayerMaiScore]]:
    """将成绩按谱面版本划分为 (旧版本列表, 现版本列表)，自动跳过宴会场谱面。"""
    cur_ver = current_version if current_version is not None else get_current_rating_version()
    old_scores: list[PlayerMaiScore] = []
    new_scores: list[PlayerMaiScore] = []

    for score in deduplicate_scores(scores):
        if score.song_type == SongType.UTAGE:
            continue
        base_id = score.song_id % 10000 if score.song_id < 100000 else score.song_id
        song = songs_map.get(base_id)
        if song is None:
            continue
        chart_ver = get_chart_version(song, score.song_type, score.song_difficulty.value)
        if chart_ver >= cur_ver:
            new_scores.append(score)
        else:
            old_scores.append(score)

    return old_scores, new_scores


def compute_b50_from_scores(
    scores: Iterable[PlayerMaiScore],
    songs_map: Mapping[int, MaiSong],
    current_version: Optional[int] = None,
) -> PlayerMaiB50:
    """从全量成绩计算 Best 50（旧版本 B35 + 现版本 B15）。"""
    enriched = enrich_scores_metadata(scores, songs_map)
    old_scores, new_scores = split_scores_by_version(enriched, songs_map, current_version)
    old_scores.sort(key=_score_rank_key, reverse=True)
    new_scores.sort(key=_score_rank_key, reverse=True)
    return PlayerMaiB50(standard=old_scores[:35], dx=new_scores[:15])


def compute_ap50_from_scores(
    scores: Iterable[PlayerMaiScore],
    songs_map: Mapping[int, MaiSong],
    current_version: Optional[int] = None,
) -> PlayerMaiB50:
    """从全量成绩计算 AP 50。"""
    ap_scores = [s for s in scores if s.fc in (ScoreFCType.AP, ScoreFCType.APP)]
    return compute_b50_from_scores(ap_scores, songs_map, current_version)


def compute_pc50_from_scores(
    scores: Iterable[PlayerMaiScore],
    songs_map: Mapping[int, MaiSong],
    current_version: Optional[int] = None,
) -> PlayerMaiB50:
    """从已注入游玩次数的全量成绩计算 PC 50（旧版本前 35 + 现版本前 15）。"""
    enriched = enrich_scores_metadata(scores, songs_map)
    old_scores, new_scores = split_scores_by_version(enriched, songs_map, current_version)
    old_scores.sort(key=lambda s: (s.play_count or 0, s.dx_rating or 0.0, s.achievements or 0.0), reverse=True)
    new_scores.sort(key=lambda s: (s.play_count or 0, s.dx_rating or 0.0, s.achievements or 0.0), reverse=True)
    return PlayerMaiB50(standard=old_scores[:35], dx=new_scores[:15])


def _trunc_1(value: float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.0"), rounding=ROUND_DOWN)


_DIFF_NAME_TO_ENUM: dict[str, SongDifficulty] = {
    "BASIC": SongDifficulty.BASIC,
    "ADVANCED": SongDifficulty.ADVANCED,
    "EXPERT": SongDifficulty.EXPERT,
    "MASTER": SongDifficulty.MASTER,
    "REMASTER": SongDifficulty.ReMASTER,
}


def filter_scores(
    scores: Iterable[PlayerMaiScore],
    songs_map: Mapping[int, MaiSong],
    *,
    level: Optional[str] = None,
    level_value: Optional[float] = None,
    ach: Optional[float] = None,
    diff: Optional[Literal["BASIC", "ADVANCED", "EXPERT", "MASTER", "REMASTER"]] = None,
) -> list[PlayerMaiScore]:
    """按等级/定数/达成率(精确到一位小数截断)/难度筛选成绩，按达成率降序返回。"""
    enriched = enrich_scores_metadata(scores, songs_map)
    matched: list[PlayerMaiScore] = []

    if level is not None:
        matched = [s for s in enriched if s.song_level == level]
    elif level_value is not None:
        matched = [s for s in enriched if s.song_level_value is not None and s.song_level_value == level_value]
    elif ach is not None:
        target = _trunc_1(ach)
        matched = [s for s in enriched if s.achievements and _trunc_1(s.achievements) == target]
    elif diff is not None:
        target_diff = _DIFF_NAME_TO_ENUM.get(diff.upper())
        if target_diff is not None:
            matched = [s for s in enriched if s.song_difficulty == target_diff]
    else:
        matched = enriched

    matched.sort(key=lambda s: s.achievements or 0.0, reverse=True)
    return matched


async def attach_play_counts(
    scores: S,
    session: async_scoped_session,
    user_id: str,
) -> S:
    """从本地游玩次数表为成绩列表或 B50 对象补充 play_count。"""
    score_list = scores if isinstance(scores, list) else scores.dx + scores.standard
    if not score_list:
        return scores

    song_ids = [(score.song_id + 10000 if score.song_type == SongType.DX else score.song_id) for score in score_list]
    play_map = await MaiPlayCountORM.get_user_play_count_map(session, user_id, song_ids)

    for score in score_list:
        song_key = score.song_id + 10000 if score.song_type == SongType.DX else score.song_id
        play_count = play_map.get((song_key, score.song_difficulty.value))
        if play_count is not None:
            score.play_count = play_count

    return scores


@dataclass(frozen=True)
class RatingTrendPoint:
    """某一天的 DX Rating；``standard`` / ``dx`` 分别是旧版本、现版本谱面的合计（即 B35 / B15）。

    ``version`` 是这条记录所属的游戏版本号（如 26000），用于在趋势图上按版本区分颜色。
    """

    day: date
    total: int
    standard: int
    dx: int
    version: int = 0


def parse_rating_trend(trends: Iterable[Mapping[str, Any]]) -> list[RatingTrendPoint]:
    """把各版本的趋势记录合并为按日期升序、每天一条的列表；日期无法解析的记录丢弃，同一天保留最后一条。"""
    points: dict[date, RatingTrendPoint] = {}
    for item in trends:
        try:
            day = datetime.fromisoformat(str(item.get("date", "")).replace("Z", "+00:00")).date()
        except ValueError:
            continue
        points[day] = RatingTrendPoint(
            day=day,
            total=int(item.get("total", 0)),
            standard=int(item.get("standard_total", 0)),
            dx=int(item.get("dx_total", 0)),
            version=int(item.get("version", 0)),
        )
    return [points[day] for day in sorted(points)]
