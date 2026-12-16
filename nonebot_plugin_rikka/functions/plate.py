from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional, Sequence

from ..models.song import MaiSong
from ..score.maimai._schema import (
    PlayerMaiScore,
    ScoreFCType,
    ScoreFSType,
    ScoreRateType,
    SongDifficulty,
    SongType,
)
from ..score.maimai._service import parse_version_code


class InvalidPlateError(ValueError):
    """无效的舞萌牌子名称或不存在该牌子。"""


# 国服舞萌牌子代号 -> 5位起始版本号
PLATE_TO_VERSION: dict[str, int] = {
    "初": 10000,
    "真": 11000,
    "超": 12000,
    "檄": 13000,
    "橙": 14000,
    "晓": 15000,
    "桃": 16000,
    "樱": 17000,
    "紫": 18000,
    "堇": 18500,
    "白": 19000,
    "雪": 19500,
    "辉": 19900,
    "熊": 20000,
    "华": 20000,
    "爽": 21000,
    "煌": 21000,
    "星": 22000,
    "宙": 22000,
    "祭": 23000,
    "祝": 23000,
    "双": 24000,
    "宴": 24000,
    "镜": 25000,
    "彩": 25500,
    "丸": 26000,
    "回": 26500,
}

_VERSION_BOUNDARIES: tuple[int, ...] = tuple(sorted(set(PLATE_TO_VERSION.values()) | {30000}))

PLATE_ALIASES: dict[str, str] = {
    "暁": "晓",
    "櫻": "樱",
    "菫": "堇",
    "輝": "辉",
    "華": "华",
    "鏡": "镜",
    "廻": "回",
    "極": "极",
    "將": "将",
    "覇": "霸",
}

VALID_PLATE_KINDS: frozenset[str] = frozenset({"者", "将", "极", "舞舞", "神"})

_RATE_RANK: dict[ScoreRateType, int] = {
    ScoreRateType.D: 0,
    ScoreRateType.C: 1,
    ScoreRateType.B: 2,
    ScoreRateType.BB: 3,
    ScoreRateType.BBB: 4,
    ScoreRateType.A: 5,
    ScoreRateType.AA: 6,
    ScoreRateType.AAA: 7,
    ScoreRateType.S: 8,
    ScoreRateType.SP: 9,
    ScoreRateType.SS: 10,
    ScoreRateType.SSP: 11,
    ScoreRateType.SSS: 12,
    ScoreRateType.SSSP: 13,
}

_FC_RANK: dict[ScoreFCType, int] = {
    ScoreFCType.FC: 1,
    ScoreFCType.FCP: 2,
    ScoreFCType.AP: 3,
    ScoreFCType.APP: 4,
}

_FS_RANK: dict[ScoreFSType, int] = {
    ScoreFSType.SYNC: 1,
    ScoreFSType.FS: 2,
    ScoreFSType.FSP: 3,
    ScoreFSType.FSD: 4,
    ScoreFSType.FSDP: 5,
}


@dataclass(frozen=True)
class PlateSpec:
    """解析后的牌子规格。"""

    raw_name: str
    version_prefix: str
    kind: str
    min_version: int
    max_version: int
    song_type: SongType
    include_remaster: bool


@dataclass(frozen=True)
class PlateChartItem:
    """牌子内的单个待完成谱面项。"""

    song_id: int
    song_title: str
    difficulty: int
    level: str
    level_value: float
    song_type: SongType
    score: Optional[PlayerMaiScore] = None


@dataclass
class PlateProcessData:
    """牌子进度计算结果。"""

    spec: PlateSpec
    total_count: int
    cleared_count: int
    remained: list[PlateChartItem]
    counts_by_diff: list[int]


def parse_plate_name(plate_name: str) -> PlateSpec:
    """解析牌子名称（支持常见繁体别名），返回版本区间、谱面类型及是否包含 Re:MASTER。"""
    normalized_input = plate_name.strip()
    if len(normalized_input) < 2:
        raise InvalidPlateError(f"无效的牌子: {plate_name}")

    version_prefix = PLATE_ALIASES.get(normalized_input[0], normalized_input[0])
    kind = PLATE_ALIASES.get(normalized_input[1:], normalized_input[1:])

    if kind not in VALID_PLATE_KINDS:
        raise InvalidPlateError(f"无效的牌子: {plate_name}")

    if version_prefix == "真" and kind == "将":
        raise InvalidPlateError("真系没有真将哦")

    if version_prefix in ("舞", "霸"):
        min_ver, max_ver = 10000, 20000
        include_remaster = True
    elif version_prefix == "真":
        min_ver, max_ver = 10000, 12000
        include_remaster = False
    elif version_prefix in PLATE_TO_VERSION:
        min_ver = PLATE_TO_VERSION[version_prefix]
        next_vers = [v for v in _VERSION_BOUNDARIES if v > min_ver]
        max_ver = next_vers[0] if next_vers else 30000
        include_remaster = False
    else:
        raise InvalidPlateError(f"无效的牌子: {plate_name}")

    song_type = SongType.DX if min_ver >= 20000 else SongType.STANDARD
    return PlateSpec(
        raw_name=plate_name,
        version_prefix=version_prefix,
        kind=kind,
        min_version=min_ver,
        max_version=max_ver,
        song_type=song_type,
        include_remaster=include_remaster,
    )


def _merge_best_score(a: PlayerMaiScore, b: PlayerMaiScore) -> PlayerMaiScore:
    """合并同一谱面的两条成绩，各项判定（达成率/评级/FC/FS）取最优。"""
    best_rate = a.rate if _RATE_RANK.get(a.rate, -1) >= _RATE_RANK.get(b.rate, -1) else b.rate

    fc_a = _FC_RANK.get(a.fc, 0) if a.fc else 0
    fc_b = _FC_RANK.get(b.fc, 0) if b.fc else 0
    best_fc = a.fc if fc_a >= fc_b else b.fc

    fs_a = _FS_RANK.get(a.fs, 0) if a.fs else 0
    fs_b = _FS_RANK.get(b.fs, 0) if b.fs else 0
    best_fs = a.fs if fs_a >= fs_b else b.fs

    return PlayerMaiScore(
        song_id=a.song_id,
        song_name=a.song_name or b.song_name,
        song_type=a.song_type,
        song_level=a.song_level or b.song_level,
        song_difficulty=a.song_difficulty,
        achievements=max(a.achievements, b.achievements),
        dx_score=max(a.dx_score, b.dx_score),
        dx_star=max(a.dx_star, b.dx_star),
        dx_rating=max(a.dx_rating, b.dx_rating),
        rate=best_rate,
        fc=best_fc,
        fs=best_fs,
        song_level_value=a.song_level_value if a.song_level_value is not None else b.song_level_value,
        play_count=max(a.play_count or 0, b.play_count or 0) or None,
    )


def _is_chart_cleared(score: PlayerMaiScore, kind: str) -> bool:
    if kind == "者":
        return _RATE_RANK.get(score.rate, -1) >= _RATE_RANK[ScoreRateType.A] or score.achievements >= 80.0
    if kind == "将":
        return _RATE_RANK.get(score.rate, -1) >= _RATE_RANK[ScoreRateType.SSS] or score.achievements >= 100.0
    if kind == "极":
        return score.fc in (ScoreFCType.FC, ScoreFCType.FCP, ScoreFCType.AP, ScoreFCType.APP)
    if kind == "神":
        return score.fc in (ScoreFCType.AP, ScoreFCType.APP)
    if kind == "舞舞":
        return score.fs in (ScoreFSType.FSD, ScoreFSType.FSDP)
    return False


def get_plate_process_data(
    songs: Sequence[MaiSong],
    scores: Iterable[PlayerMaiScore],
    plate_name: str,
) -> PlateProcessData:
    """基于本地曲库与玩家全量成绩计算指定牌子的完成进度。"""
    spec = parse_plate_name(plate_name)

    score_map: dict[tuple[int, SongType, int], PlayerMaiScore] = {}
    for score in scores:
        if score.song_type != spec.song_type:
            continue
        base_id = score.song_id % 10000 if score.song_id < 100000 else score.song_id
        key = (base_id, score.song_type, score.song_difficulty.value)
        prev = score_map.get(key)
        score_map[key] = score if prev is None else _merge_best_score(prev, score)

    total_count = 0
    cleared_count = 0
    counts_by_diff = [0, 0, 0, 0, 0]
    remained: list[PlateChartItem] = []

    for song in songs:
        if song.disabled:
            continue

        diffs = song.difficulties.dx if spec.song_type == SongType.DX else song.difficulties.standard
        if not diffs:
            continue

        song_ver = parse_version_code(song.version, 0)
        for diff in diffs:
            if diff.difficulty == SongDifficulty.ReMASTER.value and not spec.include_remaster:
                continue

            diff_ver = parse_version_code(diff.version, song_ver)
            if not (spec.min_version <= diff_ver < spec.max_version):
                continue

            total_count += 1
            player_score = score_map.get((song.id, spec.song_type, diff.difficulty))
            if player_score is not None and _is_chart_cleared(player_score, spec.kind):
                cleared_count += 1
            else:
                if 0 <= diff.difficulty < len(counts_by_diff):
                    counts_by_diff[diff.difficulty] += 1
                remained.append(
                    PlateChartItem(
                        song_id=song.id,
                        song_title=song.title,
                        difficulty=diff.difficulty,
                        level=diff.level,
                        level_value=diff.level_value,
                        song_type=spec.song_type,
                        score=player_score,
                    )
                )

    return PlateProcessData(
        spec=spec,
        total_count=total_count,
        cleared_count=cleared_count,
        remained=remained,
        counts_by_diff=counts_by_diff,
    )
