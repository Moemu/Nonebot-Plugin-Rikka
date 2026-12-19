"""舞萌DX Score providers registry and NoneBot dependency helpers.

本模块集中完成各个查分器实现类的单例初始化，并提供可用于
NoneBot 依赖注入的获取函数与统一查分器调度逻辑。
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from nonebot import get_driver
from nonebot_plugin_orm import async_scoped_session, get_scoped_session

from ...config import config
from ._base import BaseScoreProvider, PlayerNotBoundError
from ._schema import (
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
from ._service import (
    RatingTrendPoint,
    attach_play_counts,
    calculate_dx_star,
    compute_ap50_from_scores,
    compute_b50_from_scores,
    compute_pc50_from_scores,
    enrich_scores_metadata,
    ensure_songs_cache,
    filter_scores,
    parse_rating_trend,
)
from .providers.diving_fish import DivingFishParams, DivingFishScoreProvider
from .providers.lxns import LXNSParams, LXNSScoreProvider

# --- 单例初始化（每个实现类仅初始化一次） ---
_lxns_provider = LXNSScoreProvider()
_divingfish_provider = DivingFishScoreProvider()


def get_lxns_provider() -> LXNSScoreProvider:
    """获取 落雪咖啡屋 查分器的单例实例。"""
    return _lxns_provider


def get_divingfish_provider() -> DivingFishScoreProvider:
    """获取 水鱼 查分器的单例实例。"""
    return _divingfish_provider


def get_all_score_providers() -> Dict[str, BaseScoreProvider]:
    """获取当前已注册的全部查分器实例。"""
    return {
        "lxns": _lxns_provider,
        "divingfish": _divingfish_provider,
    }


async def auto_get_score_provider(
    user_id: str,
    session: Optional[async_scoped_session] = None,
) -> BaseScoreProvider[Any]:
    """根据 Bot 配置和用户绑定情况自动选择合适的查分器。

    选择逻辑：
    1. 若仅配置了一个查分器，优先返回该查分器（若用户仅绑定了落雪个人 API 且未配置水鱼，仍可走落雪）。
    2. 若用户仅绑定了水鱼（未绑定落雪），直接返回水鱼查分器。
    3. 若用户显式设置了 default_provider 且已绑定对应源，按默认源返回。
    4. 若未设置默认源，优先使用已绑定的水鱼，否则回退至落雪。
    """
    from ...database.crud import UserBindInfoORM

    db_session = session or get_scoped_session()
    bind_info = await UserBindInfoORM.get_user_bind_info(db_session, user_id)

    lxns_configured = bool(config.lxns_developer_api_key)
    df_configured = DivingFishScoreProvider.is_configured()

    has_lxns_bind = bool(bind_info and (bind_info.lxns_api_key or bind_info.mai_friend_code))
    has_df_bind = bool(bind_info and bind_info.diving_fish_oauth)

    if lxns_configured and not df_configured:
        return _lxns_provider
    if df_configured and not lxns_configured and not has_lxns_bind:
        return _divingfish_provider

    if not bind_info:
        return _lxns_provider

    if has_df_bind and not has_lxns_bind and df_configured:
        return _divingfish_provider

    if bind_info.default_provider == "divingfish" and df_configured:
        return _divingfish_provider
    if bind_info.default_provider == "lxns":
        return _lxns_provider

    if has_df_bind and df_configured:
        return _divingfish_provider

    return _lxns_provider


# --- 生命周期清理：在 NoneBot 关闭时释放网络会话 ---
driver = get_driver()


@driver.on_shutdown
async def _close_score_providers():
    for provider in get_all_score_providers().values():
        await provider.close()


__all__ = [
    "BaseScoreProvider",
    "PlayerNotBoundError",
    "LXNSParams",
    "LXNSScoreProvider",
    "DivingFishParams",
    "DivingFishScoreProvider",
    "get_lxns_provider",
    "get_divingfish_provider",
    "get_all_score_providers",
    "auto_get_score_provider",
    "PlayerMaiInfo",
    "PlayerMaiB50",
    "PlayerMaiScore",
    "PlayerMaiCollection",
    "PlayerMaiTrophy",
    "SongDifficulty",
    "SongType",
    "ScoreFCType",
    "ScoreFSType",
    "ScoreRateType",
    "TrophyColor",
    "attach_play_counts",
    "calculate_dx_star",
    "compute_ap50_from_scores",
    "compute_b50_from_scores",
    "compute_pc50_from_scores",
    "enrich_scores_metadata",
    "ensure_songs_cache",
    "filter_scores",
    "RatingTrendPoint",
    "parse_rating_trend",
]
