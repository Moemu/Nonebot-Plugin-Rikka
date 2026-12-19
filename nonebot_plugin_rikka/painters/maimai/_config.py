"""舞萌 DX 绘图路径配置。"""

from pathlib import Path

from ...config import config

STATIC_DIR = Path(config.static_resource_path)
MAI_DIR = STATIC_DIR / "mai"
FONT_DIR = STATIC_DIR / "font"
PIC_DIR = MAI_DIR / "pic"
COVER_DIR = MAI_DIR / "cover"
PLATE_DIR = MAI_DIR / "plate"
ICON_DIR = MAI_DIR / "icon"

DEFAULT_ICON_ID = 309503
DEFAULT_PLATE_ID = 300501
