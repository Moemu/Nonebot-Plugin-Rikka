from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from nonebot import get_plugin_config
from pydantic import BaseModel, validator


class Config(BaseModel):
    log_level: str = "debug"
    """接管全局日志时的控制台日志等级"""
    override_global_logger: bool = False
    """是否接管 NoneBot 全局日志处理器（会移除默认处理器并改写全局控制台格式，仅建议单 Rikka Bot 环境开启）"""
    add_alias_need_admin: bool = True
    """添加别名需要管理员权限"""
    static_resource_path: str = str(Path() / "static")
    """静态资源路径"""
    timezone: str = "Asia/Shanghai"
    """绘图时间使用的 IANA 时区名"""

    lxns_developer_api_key: Optional[str] = None
    """落雪咖啡屋开发者密钥"""
    divingfish_developer_api_key: Optional[str] = None
    """水鱼查分器开发者密钥"""
    divingfish_client_id: Optional[str] = None
    """水鱼查分器 Client ID"""
    divingfish_client_secret: Optional[str] = None
    """水鱼查分器 Client Secret"""

    enable_arcade_provider: bool = False
    """启用机台源查询（用于 PC 数导入与机台交互）"""
    enable_arcade_write: bool = False
    """启用机台写入操作（六倍票、强制登出、解锁铺面等）"""
    arcade_provider_http_proxy: Optional[str] = None
    """机台源的代理地址（当前不可用）"""

    maistatus_url: Optional[str] = "https://status.snowy.moe/status/maimai"
    """舞萌状态页地址，用于渲染 .maistatus """

    scorelist_font_main: Optional[str] = None
    """成绩图主字体文件"""
    scorelist_font_num: Optional[str] = None
    """成绩图数字字体文件"""

    enable_subscribe_function: bool = False
    """启用机厅列表更新订阅功能（需要平台支持，建议在测试后使用）"""

    @validator("static_resource_path")
    def validate_static_resource_path(cls, v: str) -> str:
        p = Path(v)
        if p.exists() and not p.is_dir():
            raise ValueError(f"资源路径不是有效目录: {v}")
        p.mkdir(parents=True, exist_ok=True)
        return str(p.resolve())

    @validator("timezone")
    def validate_timezone(cls, v: str) -> str:
        name = v.strip()
        try:
            ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError(f"无效的时区: {v}，请使用 IANA 时区名，例如 Asia/Shanghai") from None
        return name


config = get_plugin_config(Config)
