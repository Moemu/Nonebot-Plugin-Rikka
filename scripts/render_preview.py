"""用真实玩家分布的基线数据渲染成绩图，供人工审查视觉基线。

    uv run python scripts/render_preview.py            # 编译 Tailwind 并输出到 ./.preview
    uv run python scripts/render_preview.py --html     # 额外保存 HTML，可直接用浏览器打开调样式
    uv run python scripts/render_preview.py --watch    # 模板 / input.css / tailwind.config.js 变化时自动重编译并重绘

舞萌 B50 采用基线真实玩家的完整 50 曲成绩（Mafuyu☆ · 14945），保留真实高分段下
紫谱 / 白谱 / 红谱比例、高密度 SSS+ 与 SYNC、少量 SSS / FC / FC+ / FDX / FS+ 与 1~4 星分布。
"""

from __future__ import annotations

import argparse
import asyncio
import random
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

import nonebot

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
nonebot.init(static_resource_path=str(ROOT / "static"))
nonebot.load_plugin("nonebot_plugin_rikka")

from nonebot_plugin_rikka.browser import shutdown_browser  # noqa: E402
from nonebot_plugin_rikka.functions.analysis import (  # noqa: E402
    PlayerStrength,
    get_player_strength,
)
from nonebot_plugin_rikka.functions.command_help import (  # noqa: E402
    build_help_sections,
)
from nonebot_plugin_rikka.functions.n50 import calc_dx_rating  # noqa: E402
from nonebot_plugin_rikka.functions.recommend_songs import (  # noqa: E402
    RecommendSong,
    RecommendSongs,
)
from nonebot_plugin_rikka.models.chu_song import (  # noqa: E402
    ChuSong,
    ChuSongDifficulties,
    ChuSongDifficulty,
    ChuSongNotes,
)
from nonebot_plugin_rikka.models.song import (  # noqa: E402
    MaiSong,
    SongDifficulties,
    SongNotes,
)
from nonebot_plugin_rikka.models.song import (  # noqa: E402
    SongDifficulty as MaiChartDifficulty,
)
from nonebot_plugin_rikka.painters.chunithm import (  # noqa: E402
    build_chu_bests_html,
    build_chu_scorelist_html,
    build_chu_song_html,
)
from nonebot_plugin_rikka.painters.help import build_help_html  # noqa: E402
from nonebot_plugin_rikka.painters.maimai import (  # noqa: E402
    build_analysis_html,
    build_best50_html,
    build_mai_song_html,
    build_recommend_html,
    build_scorelist_html,
    build_trend_html,
)
from nonebot_plugin_rikka.painters.web import (  # noqa: E402
    ASSET_DIR,
    TEMPLATE_DIR,
    capture,
)
from nonebot_plugin_rikka.score.chunithm._schema import (  # noqa: E402
    ChuClearType,
    ChuDifficulty,
    ChuFullComboType,
    ChuTrophy,
    PlayerChuBests,
    PlayerChuInfo,
    PlayerChuScore,
)
from nonebot_plugin_rikka.score.maimai import RatingTrendPoint  # noqa: E402
from nonebot_plugin_rikka.score.maimai._schema import (  # noqa: E402
    PlayerMaiB50,
    PlayerMaiCollection,
    PlayerMaiInfo,
    PlayerMaiScore,
    PlayerMaiTrophy,
    ScoreFCType,
    ScoreFSType,
    ScoreRateType,
    SongDifficulty,
    SongType,
    TrophyColor,
)

# (song_id, title, is_dx, diff, level_val, ach, rating, dx_score, max_dx, fc, fs, stars, pc)
MAI_MAX_DX: dict[int, int] = {}

_EXP, _MAS, _REM = SongDifficulty.EXPERT, SongDifficulty.MASTER, SongDifficulty.ReMASTER

REAL_B35_ROWS = [
    (1797, "バベル", True, _EXP, 13.7, 100.5263, 308, 2124, 2346, None, "sync", 2, 18),
    (1803, "MORNINGLOOM", True, _REM, 13.7, 100.6405, 308, 1966, 2148, None, "sync", 2, None),
    (1716, "バカ通信", True, _REM, 13.6, 100.5407, 306, 2756, 2991, None, "sync", 2, 9),
    (1568, "INTERNET OVERDOSE", True, _MAS, 13.5, 100.6257, 303, 2214, 2466, None, "sync", 1, 24),
    (
        1488,
        "スカーレット警察のゲットーパトロール24時",
        True,
        _EXP,
        13.5,
        100.6525,
        303,
        1934,
        2133,
        None,
        "sync",
        2,
        None,
    ),
    (1451, "Transcend Lights", True, _REM, 13.5, 100.5065, 303, 1672, 1827, None, "sync", 2, None),
    (1585, "Sunday Night feat. Kanata.N", True, _REM, 13.5, 100.5401, 303, 1645, 1830, None, "sync", 1, None),
    (417, "ウミユリ海底譚", False, _MAS, 13.4, 100.5367, 301, 2050, 2277, "fc", "sync", 2, 31),
    (1410, "ヴァンパイア", True, _MAS, 13.4, 100.6133, 301, 2047, 2247, None, "sync", 2, None),
    (1745, "氷滅の135小節", True, _EXP, 13.4, 100.5979, 301, 1985, 2220, None, "sync", 1, None),
    (587, "白ゆき", True, _MAS, 13.4, 100.6412, 301, 1931, 2157, "fc", "fsd", 1, 12),
    (1464, "Falling", True, _REM, 13.4, 100.7290, 301, 1750, 1902, "fcp", None, 2, None),
    (146, "39", True, _REM, 13.4, 100.5441, 301, 1533, 1725, None, "sync", 1, None),
    (835, "Believe the Rainbow", False, _MAS, 13.4, 100.7135, 301, 1260, 1335, "fcp", "sync", 3, None),
    (1566, "Knight Rider", True, _MAS, 13.8, 100.3161, 299, 2392, 2628, None, "sync", 2, None),
    (606, "The wheel to the right", False, _EXP, 13.3, 100.5951, 299, 2352, 2616, "fc", "sync", 1, None),
    (690, "ダンスロボットダンス", False, _MAS, 13.3, 100.5781, 299, 2245, 2478, None, "sync", 2, None),
    (1437, "三妖精SAY YA!!!", True, _MAS, 13.3, 100.6193, 299, 2205, 2406, None, "sync", 2, None),
    (1680, "Shining Ray ～僕らの絆～", True, _EXP, 13.3, 100.5187, 299, 2142, 2385, None, "sync", 1, None),
    (
        425,
        "東方妖々夢 ～the maximum moving about～",
        False,
        _MAS,
        13.3,
        100.5164,
        299,
        2114,
        2340,
        "fc",
        "sync",
        2,
        None,
    ),
    (1485, "フォニイ", True, _MAS, 13.3, 100.6814, 299, 2073, 2259, None, "sync", 2, 15),
    (1586, "PERSONA feat. PANXI", True, _MAS, 13.3, 100.5055, 299, 1973, 2199, None, "sync", 1, None),
    (466, "Jimang Shot", False, _MAS, 13.3, 100.5415, 299, 1936, 2130, None, "sync", 2, None),
    (566, "天火明命", False, _EXP, 13.3, 100.6003, 299, 1909, 2142, None, "sync", 1, None),
    (621, "ARROW", False, _MAS, 13.3, 100.5115, 299, 1724, 1971, None, "sync", 1, None),
    (388, "きたさいたま2000", False, _EXP, 13.3, 100.5154, 299, 1630, 1911, "fcp", None, 1, None),
    (674, "Magical Flavor", True, _REM, 13.3, 100.7521, 299, 1571, 1779, "fc", "sync", 1, None),
    (802, "不思議の国のクリスマス", False, _MAS, 13.3, 100.5097, 299, 1481, 1638, "fc", "sync", 2, None),
    (1633, "OMAKENO Stroke", True, _MAS, 13.8, 100.1505, 298, 1985, 2187, None, "sync", 2, None),
    (574, "Selector", False, _MAS, 13.8, 100.0217, 298, 1902, 2154, None, "sync", 1, None),
    (1447, "エゴロック", True, _MAS, 13.8, 100.0638, 298, 1864, 2070, None, "sync", 2, None),
    (1527, "enchanted wanderer", True, _MAS, 13.8, 100.2670, 298, 1626, 1782, None, "sync", 2, None),
    (1512, "きゅうくらりん", True, _MAS, 13.7, 100.4337, 297, 2306, 2577, None, "sync", 1, 27),
    (
        658,
        "人里に下ったアタイがいつの間にか社畜になっていた件",
        False,
        _EXP,
        13.2,
        100.6919,
        297,
        1977,
        2181,
        "fc",
        "sync",
        2,
        None,
    ),
    (488, "Lividi", False, _EXP, 13.2, 100.7103, 297, 1672, 1887, "fc", "sync", 1, None),
]

REAL_B15_ROWS = [
    (1869, "ホラフキパペット", True, _MAS, 13.6, 100.5984, 306, 2090, 2268, None, "sync", 2, 8),
    (1821, "Ref:rain (for 7th Heaven)", True, _MAS, 14.0, 100.0632, 302, 3265, 3675, None, "sync", 1, None),
    (1835, "はいよろこんで", True, _MAS, 13.2, 100.5113, 297, 2236, 2514, None, "sync", 1, 14),
    (1850, "あいたい星人", True, _MAS, 13.2, 100.5814, 297, 2022, 2256, None, "sync", 1, None),
    (1872, "ゼロトーキング", True, _EXP, 13.2, 100.7354, 297, 1839, 2034, "fc", "sync", 2, None),
    (1859, "ありきたりな恋の歌", True, _MAS, 13.7, 100.3544, 296, 2537, 2793, None, "sync", 2, None),
    (1826, "Lover's Trick", True, _MAS, 13.7, 100.0649, 296, 1996, 2244, None, "sync", 1, None),
    (1847, "M@GICAL☆CURE! LOVE ♥ SHOT!", True, _MAS, 13.6, 100.3108, 294, 2517, 2841, None, "sync", 1, 19),
    (1818, "World's end BLACKBOX", True, _EXP, 13.1, 100.5876, 294, 2381, 2637, "fcp", None, 2, None),
    (1829, "Drivessover", True, _MAS, 13.6, 100.2209, 294, 2104, 2361, None, "sync", 1, None),
    (1916, "有頂天ドリーマーズ", True, _MAS, 13.1, 100.6550, 294, 1773, 1935, "fc", "sync", 2, None),
    (1876, "Retribution ～ Cycle of Redemption ～", True, _EXP, 13.0, 100.6792, 292, 2197, 2406, None, "sync", 2, None),
    (835, "Believe the Rainbow", True, _MAS, 13.0, 100.6733, 292, 1501, 1593, "fc", "sync", 3, None),
    (1845, "マヌルネコのうた", True, _MAS, 13.0, 100.6658, 292, 1389, 1509, "fc", "sync", 2, None),
    (1911, "Overdose", True, _MAS, 13.0, 100.6169, 292, 1282, 1404, "fc", "fsp", 2, 6),
]


def _build_mai_rows(rows: list[tuple]) -> list[PlayerMaiScore]:
    result: list[PlayerMaiScore] = []
    for song_id, title, is_dx, diff, lv, ach, ra, dx_sc, max_dx, fc, fs, stars, pc in rows:
        rate = ScoreRateType.SSSP if ach >= 100.5 else ScoreRateType.SSS
        score = PlayerMaiScore(
            song_id=song_id,
            song_name=title,
            song_type=SongType.DX if is_dx else SongType.STANDARD,
            song_level=f"{int(lv)}{'+' if round(lv % 1, 1) >= 0.6 else ''}",
            song_level_value=lv,
            song_difficulty=diff,
            achievements=ach,
            dx_score=dx_sc,
            dx_star=stars,
            dx_rating=ra,
            rate=rate,
            fc=ScoreFCType(fc) if fc else None,
            fs=ScoreFSType(fs) if fs else None,
            play_count=pc,
        )
        MAI_MAX_DX[id(score)] = max_dx
        result.append(score)
    return result


def mai_demo() -> tuple[PlayerMaiInfo, PlayerMaiB50]:
    best50 = PlayerMaiB50(standard=_build_mai_rows(REAL_B35_ROWS), dx=_build_mai_rows(REAL_B15_ROWS))
    rating = sum(int(s.dx_rating) for s in best50.standard + best50.dx)
    player = PlayerMaiInfo(
        name="Ｍａｆｕｙｕ☆",
        rating=rating,
        course_rank=0,
        class_rank=15,
        trophy=PlayerMaiTrophy(id=1, name="ゴシックは魔法乙女", color=TrophyColor.RAINBOW),
        icon=PlayerMaiCollection(id=406322, name="icon"),
        name_plate=PlayerMaiCollection(id=505701, name="plate"),
        upload_time="2026-12-16 21:40",
    )
    return player, best50


# 推分推荐 demo：(song_id, 曲名, 是否 DX 谱, 难度下标, 定数, 拟合定数, 当前达成率)，达成率为 0 表示未游玩
RECOMMEND_FLOOR = 292
"""demo 玩家的 B50 底线（50 曲中的最低 Rating）。"""

RECOMMEND_ROWS = [
    # 旧版本谱面
    (417, "ウミユリ海底譚", False, 3, 13.4, 13.36, 100.0212),
    (606, "The wheel to the right", False, 2, 13.3, 13.28, 99.5034),
    (658, "人里に下ったアタイがいつの間にか社畜になっていた件", False, 2, 13.2, 13.21, 0.0),
    (574, "Selector", False, 3, 13.8, 13.75, 99.3210),
    (1485, "フォニイ", True, 3, 13.3, 13.26, 99.5000),
    (466, "Jimang Shot", False, 3, 13.3, 13.30, 0.0),
    (1818, "World's end BLACKBOX", True, 2, 13.1, 13.08, 100.3770),
    (488, "Lividi", False, 2, 13.2, 13.19, 100.1506),
    (835, "Believe the Rainbow", True, 4, 13.4, 13.39, 0.0),
    (674, "Magical Flavor", True, 4, 13.3, 13.29, 99.6521),
    # 新版本谱面
    (1797, "バベル", True, 2, 13.7, 13.66, 99.6007),
    (1803, "MORNINGLOOM", True, 4, 13.7, 13.71, 0.0),
    (1568, "INTERNET OVERDOSE", True, 3, 13.5, 13.52, 100.0231),
    (1716, "バカ通信", True, 4, 13.6, 13.58, 0.0),
    (1821, "Ref:rain (for 7th Heaven)", True, 3, 14.0, 13.97, 99.2008),
    (1835, "はいよろこんで", True, 3, 13.2, 13.24, 100.4880),
    (1633, "OMAKENO Stroke", True, 3, 13.8, 13.77, 99.4012),
    (1847, "M@GICAL☆CURE! LOVE ♥ SHOT!", True, 3, 13.6, 13.62, 0.0),
    (1859, "ありきたりな恋の歌", True, 3, 13.7, 13.69, 100.0355),
    (1872, "ゼロトーキング", True, 2, 13.2, 13.18, 99.8210),
]


def _recommend_song(
    song_id: int, title: str, is_dx: bool, diff: int, lv: float, fit: float, now_ach: float
) -> RecommendSong:
    """目标达成率按线上同一规则推算：从当前成绩的下一个半档起，取第一个 Rating 超过 B50 底线的档位。"""
    target = max(97, ((int(now_ach * 2) // 1) + 1) / 2.0)
    while calc_dx_rating(lv, target) <= RECOMMEND_FLOOR:
        target += 0.5
    return RecommendSong(
        song_id=song_id,
        title=title,
        type="dx" if is_dx else "standard",
        level_index=diff,  # type: ignore[arg-type]
        difficulty_value=lv,
        difficulty_value_fit=fit,
        dx_score=0.0,
        target_dx_rating=calc_dx_rating(lv, target),
        target_achievements=target,
        old_dx_rating=calc_dx_rating(lv, now_ach) if now_ach else 0,
        old_achievements=now_ach,
    )


def mai_recommend_demo() -> RecommendSongs:
    picks = [_recommend_song(*row) for row in RECOMMEND_ROWS]
    return RecommendSongs(old_version=picks[:10], new_version=picks[10:])


def mai_strength_demo() -> PlayerStrength:
    """B100 标签统计 demo：数值是带该标签的曲目数（一张谱可带多个标签）。"""
    return PlayerStrength(
        patterns_strengths=dict(
            zip(
                [
                    "转圈",
                    "绝赞段",
                    "扫键",
                    "散打",
                    "交互",
                    "反手",
                    "一笔画",
                    "错位",
                    "跳拍",
                    "纵连",
                    "爆发",
                    "拆弹",
                    "定拍",
                    "大位移",
                ],
                [38, 21, 17, 44, 52, 19, 9, 12, 7, 23, 31, 5, 11, 26],
            )
        ),
        difficulty_strengths={"水": 18, "诈称谱": 6, "正常铺": 76},
        song_evaluates={"底力谱": 41, "体力谱": 22, "高物量": 27, "键盘谱": 9, "星星谱": 3},
    )


def mai_trend_demo() -> list[RatingTrendPoint]:
    """Rating 趋势 demo：上一版本末段 + 现版本。版本更替时 B15 清零，Rating 会断崖回落。"""
    rng = random.Random(20261219)

    def walk(days: int, begin: int, end: int) -> list[int]:
        """隔几天才有新成绩的阶梯：先随机每日增量，再整体缩放让末值正好等于 ``end``。"""
        deltas = [rng.choice([0, 0, 0, -12, -5, 3, 6, 9, 14, 20, 25]) for _ in range(days)]
        ratio = (end - begin) / sum(deltas)
        values, current = [], begin
        for delta in deltas[:-1]:
            current += round(delta * ratio)
            values.append(current)
        return [*values, end]

    def segment(
        start: date, days: int, standard: tuple[int, int], dx: tuple[int, int], version: int
    ) -> list[RatingTrendPoint]:
        return [
            RatingTrendPoint(day=start + timedelta(days=i), total=s + d, standard=s, dx=d, version=version)
            for i, (s, d) in enumerate(zip(walk(days, *standard), walk(days, *dx)))
        ]

    return [
        *segment(date(2025, 11, 1), 226, (10640, 10665), (4360, 4470), 25000),  # 舞萌DX 2025 末段
        *segment(date(2026, 7, 25), 145, (10050, 10510), (900, 4435), 25500),  # 舞萌DX 2026：B15 从零涨回
    ]


CHU_TITLES = [
    "系ぎて",
    "PANDORA PARADOXXX",
    "Xaleid◆scopiX",
    "QZKago Requiem",
    "宙天",
    "ガラテアの螺旋",
    "Löschen",
    "ここからはじまるプロローグ。 (Kanon Remix)",
    "World's end loneliness",
    "Titania",
    "ムーンライト伝説",
    "Garakuta Doll Play",
    "この中に1人、妹がいる！ ～ 前略、お兄ちゃんへ。君が好きです。",
    "ヒバナ",
    "the EmpErroR",
    "Ultimate taste",
    "VERTeX",
    "LUCIA",
    "BREaK! BREaK! BREaK!",
    "[X]",
]

CHU_LEVELS: dict[int, float] = {}


def chu_scores(rng: random.Random, count: int, offset: int) -> list[PlayerChuScore]:
    covers = sorted(int(p.stem) for p in (ROOT / "static/chu/cover").glob("*.png") if p.stem.isdigit())
    scores = []
    for i in range(count):
        level = round(rng.uniform(14.3, 15.3), 1)
        # 真实 17.0+ 玩家分布：绝大多数为 SSS+ / SSS，少量 SS+；以 MASTER 为主，穿插少量 ULTIMA 与 EXPERT
        score = rng.choices(
            [1009650, 1009320, 1009080, 1008640, 1007890, 1006400],
            weights=[26, 30, 22, 12, 7, 3],
        )[0]
        if i == 3:
            score = 1010000
        bonus = 2.15 if score >= 1009000 else (2.0 + (score - 1007500) / 15000 if score >= 1007500 else 1.65)
        diff = ChuDifficulty.ULTIMA if i % 9 == 4 else (ChuDifficulty.EXPERT if i % 14 == 11 else ChuDifficulty.MASTER)
        fc: Optional[ChuFullComboType] = (
            ChuFullComboType.AJC
            if score == 1010000
            else rng.choices([ChuFullComboType.AJ, ChuFullComboType.FC, None], weights=[42, 24, 34])[0]
        )
        clear = rng.choices(
            [ChuClearType.CLEAR, ChuClearType.HARD, ChuClearType.BRAVE, ChuClearType.ABSOLUTE],
            weights=[58, 18, 14, 10],
        )[0]
        item = PlayerChuScore(
            song_id=covers[(offset + i * 7) % len(covers)],
            song_name=CHU_TITLES[(offset + i) % len(CHU_TITLES)],
            song_level=f"{int(level)}{'+' if round(level % 1, 1) >= 0.5 else ''}",
            song_difficulty=diff,
            score=score,
            rating=round(level + bonus, 2),
            over_power=0.0,
            clear=clear,
            full_combo=fc,
        )
        CHU_LEVELS[id(item)] = level
        scores.append(item)
    return sorted(scores, key=lambda s: s.rating, reverse=True)


def chu_demo() -> tuple[PlayerChuInfo, PlayerChuBests]:
    rng = random.Random(20261217)
    bests = PlayerChuBests(
        bests=chu_scores(rng, 30, 0), selections=chu_scores(rng, 10, 100), new_bests=chu_scores(rng, 20, 200)
    )
    active = bests.bests + bests.new_bests
    player = PlayerChuInfo(
        name="Ｍａｆｕｙｕ☆",
        rating=round(sum(s.rating for s in active) / len(active), 2),
        friend_code=123456789,
        level=214,
        over_power=3812.44,
        over_power_progress=0.62,
        total_play_count=2048,
        trophy=ChuTrophy(id=1, name="ゴシックは魔法乙女", color="platina"),
        character_id=17920,
        upload_time="2026-12-16 21:40",
    )
    return player, bests


def mai_song_demo() -> tuple[MaiSong, list[PlayerMaiScore], list[str]]:
    diffs = [
        MaiChartDifficulty(
            type="dx",
            difficulty=0,
            level="4",
            level_value=4.0,
            level_fit=3.85,
            note_designer="-",
            version="22000",
            notes=SongNotes(total=152, tap=126, hold=18, slide=4, touch=0, break_=4),
        ),
        MaiChartDifficulty(
            type="dx",
            difficulty=1,
            level="7",
            level_value=7.4,
            level_fit=7.32,
            note_designer="-",
            version="22000",
            notes=SongNotes(total=286, tap=218, hold=34, slide=16, touch=12, break_=6),
        ),
        MaiChartDifficulty(
            type="dx",
            difficulty=2,
            level="10",
            level_value=10.3,
            level_fit=10.24,
            note_designer="ロシェ＠ペンギン",
            version="22000",
            notes=SongNotes(total=478, tap=332, hold=52, slide=46, touch=36, break_=12),
        ),
        MaiChartDifficulty(
            type="dx",
            difficulty=3,
            level="13",
            level_value=13.3,
            level_fit=13.19,
            note_designer="隅田川星人",
            version="22000",
            notes=SongNotes(total=753, tap=516, hold=78, slide=86, touch=48, break_=25),
        ),
        MaiChartDifficulty(
            type="dx",
            difficulty=4,
            level="13+",
            level_value=13.7,
            level_fit=13.68,
            note_designer="アマリリス",
            version="24000",
            notes=SongNotes(total=884, tap=612, hold=84, slide=102, touch=54, break_=32),
        ),
    ]
    song = MaiSong(
        id=1485,
        title="フォニイ",
        artist="ツミキ",
        genre="niconicoボーカロイド",
        bpm=170,
        version=22000,
        difficulties=SongDifficulties(standard=[], dx=diffs, utage=None),
    )
    scores = [
        PlayerMaiScore(
            song_id=1485,
            song_name="フォニイ",
            song_type=SongType.DX,
            song_level="10",
            song_level_value=10.3,
            song_difficulty=SongDifficulty.EXPERT,
            achievements=100.8920,
            dx_score=1378,
            dx_star=4,
            dx_rating=231,
            rate=ScoreRateType.SSSP,
            fc=ScoreFCType.AP,
            fs=ScoreFSType.FSD,
            play_count=3,
        ),
        PlayerMaiScore(
            song_id=1485,
            song_name="フォニイ",
            song_type=SongType.DX,
            song_level="13",
            song_level_value=13.3,
            song_difficulty=SongDifficulty.MASTER,
            achievements=100.6814,
            dx_score=2073,
            dx_star=2,
            dx_rating=299,
            rate=ScoreRateType.SSSP,
            fc=ScoreFCType.FC,
            fs=ScoreFSType.SYNC,
            play_count=15,
        ),
        PlayerMaiScore(
            song_id=1485,
            song_name="フォニイ",
            song_type=SongType.DX,
            song_level="13+",
            song_level_value=13.7,
            song_difficulty=SongDifficulty.ReMASTER,
            achievements=100.3412,
            dx_score=2412,
            dx_star=1,
            dx_rating=296,
            rate=ScoreRateType.SSS,
            fs=ScoreFSType.SYNC,
            play_count=7,
        ),
    ]
    aliases = ["神明", "Phony", "佛尼", "虚假", "可不神明"]
    return song, scores, aliases


def chu_song_demo(cover_id: int) -> tuple[ChuSong, list[PlayerChuScore], list[str]]:
    diffs = [
        ChuSongDifficulty(
            difficulty=0,
            level="4",
            level_value=4.0,
            note_designer="-",
            notes=ChuSongNotes(total=310, tap=240, hold=48, slide=12, air=10, flick=0),
        ),
        ChuSongDifficulty(
            difficulty=1,
            level="8+",
            level_value=8.5,
            note_designer="-",
            notes=ChuSongNotes(total=590, tap=430, hold=76, slide=54, air=30, flick=0),
        ),
        ChuSongDifficulty(
            difficulty=2,
            level="12+",
            level_value=12.8,
            note_designer="Techno Kitchen",
            notes=ChuSongNotes(total=1180, tap=820, hold=136, slide=148, air=62, flick=14),
        ),
        ChuSongDifficulty(
            difficulty=3,
            level="14+",
            level_value=14.8,
            note_designer="Moon Strix",
            notes=ChuSongNotes(total=1864, tap=1248, hold=184, slide=246, air=112, flick=74),
        ),
        ChuSongDifficulty(
            difficulty=4,
            level="15",
            level_value=15.1,
            note_designer="暴走P vs 某S氏",
            notes=ChuSongNotes(total=2240, tap=1512, hold=210, slide=286, air=128, flick=104),
        ),
    ]
    song = ChuSong(
        id=cover_id,
        title="Campus mode!!",
        artist="初星学園 (田淵智也)",
        genre="流行 & 动漫",
        bpm=185,
        version=23000,
        difficulties=ChuSongDifficulties(difficulties=diffs),
    )
    scores = [
        PlayerChuScore(
            song_id=cover_id,
            song_name="Campus mode!!",
            song_level="14+",
            song_difficulty=ChuDifficulty.MASTER,
            score=1009320,
            rating=16.95,
            over_power=0.0,
            clear=ChuClearType.BRAVE,
            full_combo=ChuFullComboType.AJ,
        ),
        PlayerChuScore(
            song_id=cover_id,
            song_name="Campus mode!!",
            song_level="15",
            song_difficulty=ChuDifficulty.ULTIMA,
            score=1008640,
            rating=17.17,
            over_power=0.0,
            clear=ChuClearType.HARD,
            full_combo=ChuFullComboType.FC,
        ),
    ]
    aliases = ["校园模式", "学马仕ED", "Campus mode"]
    return song, scores, aliases


async def render_all(out: Path, save_html: bool) -> None:
    stamp = "2026-12-16 22:00"
    mai_player, mai_b50 = mai_demo()
    df_player = PlayerMaiInfo(
        name=mai_player.name,
        rating=mai_player.rating,
        course_rank=mai_player.course_rank,
        trophy=mai_player.trophy,
        icon=mai_player.icon,
        name_plate=mai_player.name_plate,
        upload_time=None,
    )
    utage_sample = PlayerMaiScore(
        song_id=388,
        song_name="[協]きたさいたま2000",
        song_type=SongType.UTAGE,
        song_level="14?",
        song_difficulty=SongDifficulty.MASTER,
        achievements=100.3210,
        dx_score=1820,
        dx_star=2,
        dx_rating=0,
        rate=ScoreRateType.SSS,
        fc=ScoreFCType.FC,
    )
    chu_player, chu_bests = chu_demo()
    mai_song, mai_song_scores, mai_aliases = mai_song_demo()
    chu_song, chu_song_scores, chu_aliases = chu_song_demo(chu_bests.bests[0].song_id)
    jobs: dict[str, tuple[str, int]] = {
        "mai_b50": (
            build_best50_html(
                mai_player,
                mai_b50,
                provider="lxns",
                max_dx_score=lambda s: MAI_MAX_DX.get(id(s)),
                timestamp=stamp,
                analysis=get_player_strength(mai_b50.standard + mai_b50.dx),
            ),
            1440,
        ),
        "mai_analysis": (
            build_analysis_html(
                mai_player,
                mai_strength_demo(),
                mai_b50.standard + mai_b50.dx,
                provider="lxns",
                timestamp=stamp,
            ),
            1440,
        ),
        "mai_trend": (build_trend_html(mai_player, mai_trend_demo(), provider="lxns", timestamp=stamp), 1440),
        "mai_trend_detailed": (
            build_trend_html(mai_player, mai_trend_demo(), detailed=True, provider="lxns", timestamp=stamp),
            1440,
        ),
        "mai_scorelist": (
            build_scorelist_html(
                df_player,
                [*mai_b50.standard[:17], utage_sample],
                "13+ 成绩列表 - 第 1/2 页",
                provider="diving-fish",
                max_dx_score=lambda s: MAI_MAX_DX.get(id(s)),
                timestamp=stamp,
            ),
            1440,
        ),
        "mai_recommend": (
            build_recommend_html(
                mai_player, mai_recommend_demo(), min_dx_rating=RECOMMEND_FLOOR, provider="lxns", timestamp=stamp
            ),
            1440,
        ),
        "mai_song": (
            build_mai_song_html(
                mai_song,
                mai_song_scores,
                song_type="dx",
                aliases=mai_aliases,
                provider="lxns",
                timestamp=stamp,
            ),
            1080,
        ),
        "chu_b30": (
            build_chu_bests_html(
                chu_player, chu_bests, provider="lxns", level_value=lambda s: CHU_LEVELS.get(id(s)), timestamp=stamp
            ),
            1440,
        ),
        "chu_scorelist": (
            build_chu_scorelist_html(
                chu_player,
                chu_bests.bests[:15],
                "RECENT 50",
                provider="lxns",
                level_value=lambda s: CHU_LEVELS.get(id(s)),
                timestamp=stamp,
            ),
            1440,
        ),
        "chu_song": (
            build_chu_song_html(
                chu_song,
                chu_song_scores,
                aliases=chu_aliases,
                provider="lxns",
                timestamp=stamp,
            ),
            1080,
        ),
        "help": (build_help_html(build_help_sections(), timestamp=stamp), 1440),
        "help_mai": (
            build_help_html(
                build_help_sections(root="mai"),
                title="舞萌 DX 子指令",
                subtitle="使用 .mai <子指令> 调用，b50 / minfo 等也可以直接作为命令发送",
                timestamp=stamp,
            ),
            1440,
        ),
    }
    for name, (html, width) in jobs.items():
        if save_html:
            (out / f"{name}.html").write_text(html, encoding="utf-8")
        (out / f"{name}.png").write_bytes(await capture(html, width=width))
        print(out / f"{name}.png")


def build_css() -> None:
    """编译 Tailwind（需要先在 assets 目录 ``npm install``）。"""
    subprocess.run("npm run build --silent", cwd=ASSET_DIR, shell=True, check=True)


def _watched_mtime() -> float:
    files = [*TEMPLATE_DIR.rglob("*.j2"), ASSET_DIR / "input.css", ASSET_DIR / "tailwind.config.js"]
    return max(f.stat().st_mtime for f in files)


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / ".preview")
    parser.add_argument("--html", action="store_true", help="同时保存 HTML")
    parser.add_argument("--watch", action="store_true", help="模板或样式变化时自动重绘")
    parser.add_argument("--no-build", action="store_true", help="跳过 Tailwind 编译")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    try:
        last = 0.0
        while True:
            current = _watched_mtime()
            if current != last:
                last = current
                if not args.no_build:
                    build_css()
                await render_all(args.out, args.html)
            if not args.watch:
                break
            await asyncio.sleep(0.5)
    finally:
        await shutdown_browser()


if __name__ == "__main__":
    asyncio.run(main())
