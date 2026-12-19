"""中二节奏 (CHUNITHM) 绘图模块

提供生成中二节奏 Best 30 + Selection 10 + New 20、成绩列表与单曲详情图的功能。

参考自:
    - [NightmareDreemurr/image-generator](https://github.com/NightmareDreemurr/image-generator)
    - [StartendInfinity/CometInfinity_Bot](https://github.com/StartendInfinity/CometInfinity_Bot)
"""

from .b30 import build_chu_bests_html, render_chu_bests
from .score import build_chu_scorelist_html, render_chu_scorelist
from .song import build_chu_song_html, render_chu_song

__all__ = [
    "build_chu_bests_html",
    "build_chu_scorelist_html",
    "build_chu_song_html",
    "render_chu_bests",
    "render_chu_scorelist",
    "render_chu_song",
]
