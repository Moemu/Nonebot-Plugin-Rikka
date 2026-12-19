USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/58.0.3029.110 Safari/537.3"
)

MAI_VERSION_MAP = {
    100: "maimai",
    110: "maimai PLUS",
    120: "GreeN",
    130: "GreeN PLUS",
    140: "ORANGE",
    150: "ORANGE PLUS",
    160: "PiNK",
    170: "PiNK PLUS",
    180: "MURASAKi",
    185: "MURASAKi PLUS",
    190: "MiLK",
    195: "MiLK PLUS",
    199: "FiNALE",
    200: "舞萌DX",
    210: "舞萌DX 2021",
    220: "舞萌DX 2022",
    230: "舞萌DX 2023",
    240: "舞萌DX 2024",
    250: "舞萌DX 2025",
    255: "舞萌DX 2026",
    260: "舞萌DX 2027",
}

# 现版本 Rating 的旧/新谱面分界（5 位整数）。
# 1.60 客户端 UserRate..ctor: OldFlag = RomVersion < 25500 —— 25500（舞萌DX 2026）
# 与 26000（舞萌DX 2027）的谱面都计入现版本 B15；1.65 起该阈值变为 26000。
MAI_RATING_NEW_VERSION = 25500

CHU_VERSION_MAP = {
    10000: "CHUNITHM",
    10500: "CHUNITHM PLUS",
    11000: "CHUNITHM AIR",
    11500: "CHUNITHM AIR PLUS",
    12000: "CHUNITHM STAR",
    12500: "CHUNITHM STAR PLUS",
    13000: "CHUNITHM AMAZON",
    13500: "CHUNITHM AMAZON PLUS",
    14000: "CHUNITHM CRYSTAL",
    14500: "CHUNITHM CRYSTAL PLUS",
    15000: "CHUNITHM PARADISE",
    15500: "CHUNITHM PARADISE LOST",
    20000: "CHUNITHM NEW!!",
    20500: "CHUNITHM NEW PLUS!!",
    21000: "CHUNITHM SUN",
    21500: "CHUNITHM SUN PLUS",
    22000: "CHUNITHM LUMINOUS",
    22500: "CHUNITHM LUMINOUS PLUS",
    23000: "CHUNITHM VERSE",
    23500: "CHUNITHM X-VERSE",
    24000: "CHUNITHM X-VERSE-X",
}
