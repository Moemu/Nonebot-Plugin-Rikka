"""中二节奏绘图路径与分数评级映射配置。"""

from pathlib import Path

from ...config import config

STATIC_DIR = Path(config.static_resource_path)
CHU_DIR = STATIC_DIR / "chu"
COVER_DIR = CHU_DIR / "cover"
ICON_DIR = CHU_DIR / "icon"
PLATE_DIR = CHU_DIR / "plate"

DEFAULT_CHARACTER_ID = 0

SCORE_TO_RANK = {
    (0, 499999): "D",
    (500000, 599999): "C",
    (600000, 699999): "B",
    (700000, 799999): "BB",
    (800000, 899999): "BBB",
    (900000, 924999): "A",
    (925000, 949999): "AA",
    (950000, 974999): "AAA",
    (975000, 989999): "S",
    (990000, 999999): "S+",
    (1000000, 1004999): "SS",
    (1005000, 1007499): "SS+",
    (1007500, 1008999): "SSS",
    (1009000, 1010000): "SSS+",
}


def score_to_rank(score: int) -> str:
    """根据分数获取评级"""
    for (low, high), rank in SCORE_TO_RANK.items():
        if low <= score <= high:
            return rank
    return "D"
