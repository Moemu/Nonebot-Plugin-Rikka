import random
import re
from asyncio import TimeoutError
from datetime import datetime, timedelta
from functools import wraps
from io import BytesIO
from pathlib import Path
from time import perf_counter
from traceback import format_exc
from typing import Literal, Optional

from aiohttp.client_exceptions import ClientResponseError
from arclet.alconna import Alconna, AllParam, Args
from nonebot import get_driver, logger, on_message
from nonebot.adapters import Bot, Event
from nonebot.exception import FinishedException
from nonebot.matcher import current_bot, current_event
from nonebot.params import Depends
from nonebot.rule import to_me
from nonebot_plugin_alconna import (
    AlconnaMatch,
    At,
    CommandMeta,
    Match,
    Subcommand,
    UniMessage,
    on_alconna,
)
from nonebot_plugin_alconna.uniseg import Image as UniImage
from nonebot_plugin_orm import async_scoped_session
from nonebot_plugin_session import (
    EventSession,
    SessionIdType,
    SessionLevel,
    extract_session,
)

from .config import config
from .constants import CHU_VERSION_MAP, MAI_VERSION_MAP
from .database import (
    LocationSubscriptionORM,
    MaiPlayCountORM,
    MaiSongAliasORM,
    MaiSongORM,
    QueueReportORM,
    QueueStore,
    QueueStoreORM,
    UserBindInfoORM,
)
from .database.crud import ChuSongAliasORM, ChuSongORM
from .extra_proxy import (
    download_update_packages,
    get_maistatus,
    get_update_event,
    run_extend_score_workflow,
    run_extend_ticket_workflow,
    run_extent_force_logout,
    run_give_collectible_workflow,
    run_map_workflow,
    run_unlock_workflow,
)
from .functions.analysis import get_player_strength
from .functions.chart import build_chart_archive
from .functions.fortunate import generate_today_fortune
from .functions.location import (
    get_chu_locations,
    get_mai_locations,
    list_locations,
    location_sync,
    search_locations,
)
from .functions.lxns import (
    convert_to_lxns_maimai_format,
    get_updated_score,
    upload_to_lxns_maimai,
)
from .functions.maistatus import capture_maimai_status_png
from .functions.n50 import get_players_n50
from .functions.plate import InvalidPlateError, get_plate_process_data
from .functions.process import (
    ProcessDataError,
    get_level_process_data,
)
from .functions.qr_code import extract_qr_code
from .functions.queue import (
    QUEUE_HISTORY_WINDOW_DAYS,
    QueuePrediction,
    QueueQueryRequest,
    QueueReportPoint,
    QueueReportRequest,
    build_queue_prediction,
    is_queue_open,
    parse_clock_minutes,
    parse_queue_keyword,
)
from .functions.recommend_songs import get_player_raise_score_songs
from .functions.song_tags import (
    get_songs_tags,
    is_song_tags_available,
    update_local_tags_file,
)
from .models.chu_song import ChuSong
from .models.queue import parse_aliases, parse_machines
from .models.song import MaiSong
from .painters.web.render import PROVIDER_CN_NAMES
from .renderer import ChuPicRenderer, MaiPicRenderer
from .score.chunithm import (
    LXNSChuScoreProvider,
    PlayerChuScore,
    get_lxns_chu_provider,
)
from .score.chunithm.providers.lxns import LXNSChuParams
from .score.maimai import (
    DivingFishParams,
    DivingFishScoreProvider,
    LXNSScoreProvider,
    PlayerNotBoundError,
    SongType,
    attach_play_counts,
    auto_get_score_provider,
    compute_ap50_from_scores,
    compute_pc50_from_scores,
    ensure_songs_cache,
    filter_scores,
    get_divingfish_provider,
    get_lxns_provider,
    parse_rating_trend,
)
from .updater.songs import (
    update_chu_song_database,
    update_local_chart_file,
    update_maimai_song_database,
    update_song_alias_list,
)
from .utils import get_chusong_by_id_or_alias, get_maisong_by_id_or_alias, is_float

renderer = MaiPicRenderer()
chu_renderer = ChuPicRenderer()


def _format_elapsed(seconds: float) -> str:
    ms = seconds * 1000
    return f"{ms:.0f}ms" if ms < 1000 else f"{seconds:.2f}s"


def _build_render_stats_text(provider: str, query_seconds: float, draw_seconds: float) -> str:
    source = PROVIDER_CN_NAMES.get(provider.lower(), provider)
    return (
        f"数据来源: {source}\n"
        f"查询延迟: {_format_elapsed(query_seconds)}\n"
        f"绘图用时: {_format_elapsed(draw_seconds)}\n"
    )


async def _send_message(
    target: str,
    message: str,
    images: Optional[list[bytes | BytesIO]] = None,
    *,
    finish: bool = False,
    at: Optional[bool] = None,
):
    if at is None:
        session = extract_session(current_bot.get(), current_event.get())
        at = session.level in (SessionLevel.LEVEL2, SessionLevel.LEVEL3)

    response = UniMessage()

    for image in images or []:
        response.append(UniImage(raw=image))

    if at:
        response.append(At(flag="user", target=target))
    if message:
        response += message

    if finish:
        await response.finish()
    else:
        await response.send()


def _build_maisong_info_message(song: MaiSong) -> tuple[str, list[bytes | BytesIO]]:
    """Reuseable builder for song info replies."""
    base_id = song.id - 100000 if song.id > 100000 else (song.id - 10000 if song.id > 10000 else song.id)
    song_cover = Path(config.static_resource_path) / "mai" / "cover" / f"{base_id}.png"

    if not song_cover.exists():
        dx_song_id = base_id + 10000  # DX 版封面
        song_cover = Path(config.static_resource_path) / "mai" / "cover" / f"{dx_song_id}.png"
        if not song_cover.exists():
            logger.warning(f"未找到乐曲 {song.id} 的封面图片")
            song_cover = Path(config.static_resource_path) / "mai" / "cover" / "0.png"

    response_difficulties_content = []

    if song.difficulties.standard:
        std_diffs = "/".join([str(diff.level_value) for diff in song.difficulties.standard])
        response_difficulties_content.append(f"定数: {std_diffs}")

        if song.difficulties.standard[0].level_fit is not None:
            fit_diffs = "/".join(
                [
                    "{:.2f}".format(diff.level_fit) if diff.level_fit is not None else f"{diff.level}"
                    for diff in song.difficulties.standard
                ]
            )
            response_difficulties_content.append(f"拟合定数: {fit_diffs}")

        if is_song_tags_available():
            song_tags_content = []
            tags_expert = get_songs_tags(song.title, "std", "expert")
            tags_master = get_songs_tags(song.title, "std", "master")
            if tags_expert:
                song_tags_content.append(f"{', '.join(tags_expert)}(Expert)")
            if tags_master:
                song_tags_content.append(f"{', '.join(tags_master)}(Master)")
            if len(song.difficulties.standard) == 5:
                tags_remaster = get_songs_tags(song.title, "std", "remaster")
                song_tags_content.append(f"{', '.join(tags_remaster)}(Re:master)" if tags_remaster else "")
            if song_tags_content:
                response_difficulties_content.append("铺面标签: " + "; ".join(song_tags_content))

    if song.difficulties.dx:
        dx_diffs = "/".join([str(diff.level_value) for diff in song.difficulties.dx])
        response_difficulties_content.append(f"定数(DX): {dx_diffs}")

        if song.difficulties.dx[0].level_fit is not None:
            fit_diffs = "/".join(
                [
                    "{:.2f}".format(diff.level_fit) if diff.level_fit is not None else f"{diff.level}"
                    for diff in song.difficulties.dx
                ]
            )
            response_difficulties_content.append(f"拟合定数(DX): {fit_diffs}")

        if is_song_tags_available():
            song_tags_content = []
            tags_expert = get_songs_tags(song.title, "dx", "expert")
            tags_master = get_songs_tags(song.title, "dx", "master")
            if tags_expert:
                song_tags_content.append(f"{', '.join(tags_expert)}(Expert)")
            if tags_master:
                song_tags_content.append(f"{', '.join(tags_master)}(Master)")
            if len(song.difficulties.dx) == 5:
                tags_remaster = get_songs_tags(song.title, "dx", "remaster")
                song_tags_content.append(f"{', '.join(tags_remaster)}(Re:master)" if tags_remaster else "")
            if song_tags_content:
                response_difficulties_content.append("铺面标签(DX): " + "; ".join(song_tags_content))

    return (
        (
            _MAI_SONG_INFO_TEMPLATE.format(
                title=song.title,
                id=song.id,
                artist=song.artist,
                genre=song.genre,
                bpm=song.bpm,
                version=MAI_VERSION_MAP.get(song.version // 100, "未知版本"),
            )
        )
        + ("\n".join(response_difficulties_content)),
        [song_cover.read_bytes()] if song_cover.exists() else [],
    )


def _build_chusong_info_message(song: ChuSong) -> tuple[str, list[bytes | BytesIO]]:

    song_cover = Path(config.static_resource_path) / "chu" / "cover" / f"{song.id}.png"

    if not song_cover.exists():

        logger.warning(f"未找到中二节奏乐曲 {song.id} 的封面图片")

        song_cover = Path(config.static_resource_path) / "chu" / "cover" / "CHU_UI_Jacket_0000.png"

    diff_values = "/".join([str(d.level_value) for d in song.difficulties.difficulties])

    return (
        _CHU_SONG_INFO_TEMPLATE.format(
            title=song.title,
            id=song.id,
            artist=song.artist,
            genre=song.genre,
            bpm=song.bpm,
            version=CHU_VERSION_MAP.get(song.version, f"未知版本 ({song.version})"),
            diff_values=diff_values,
        ),
        [song_cover.read_bytes()] if song_cover.exists() else [],
    )


def catch_exception(reply_prefix: str = "发生了未知错误", reply_error: bool = True):

    def decorator(func):

        @wraps(func)
        async def wrapper(*args, **kwargs):

            try:

                return await func(*args, **kwargs)
            except FinishedException:
                raise
            except PlayerNotBoundError as exc:
                logger.warning(f"用户未绑定查分器: {exc}")
                await _send_message(current_event.get().get_user_id(), str(exc), finish=True)
            except TimeoutError:
                logger.error(format_exc())
                reply_message = f"{reply_prefix}: 上游服务请求超时，或许等一下再试试？" if reply_error else reply_prefix
                await _send_message(current_event.get().get_user_id(), reply_message, finish=True)
            except Exception as exc:
                logger.error(format_exc())
                reply_message = f"{reply_prefix}: {str(exc)}" if reply_error else reply_prefix
                await _send_message(current_event.get().get_user_id(), reply_message, finish=True)

        return wrapper

    return decorator


def _parse_trend_time_window(raw_time_range: str) -> tuple[int | None, str | None]:
    """将时间入参解析为天数窗口。"""

    text = raw_time_range.strip().lower()
    if not text:
        return None, None

    normalized = text
    for token in ("以内", "之内", "内", "最近", "近"):
        normalized = normalized.replace(token, "")
    normalized = normalized.strip()

    match = re.fullmatch(
        r"(\d+)(天|日|周|星期|个月|個月|月|d|day|days|w|week|weeks|month|months)",
        normalized,
    )
    if not match:
        return None, None

    value = int(match.group(1))
    unit = match.group(2)
    if value <= 0:
        return None, None

    if unit in {"天", "日", "d", "day", "days"}:
        return value, f"近{value}天"
    if unit in {"周", "星期", "w", "week", "weeks"}:
        return value * 7, f"近{value}周"
    if unit in {"个月", "個月", "月", "month", "months"}:
        return value * 30, f"近{value}个月"

    return None, None


COMMAND_PREFIXES = [".", "/"]

_MAI_SONG_INFO_TEMPLATE = """[舞萌DX] 乐曲信息
{title}({id})
艺术家: {artist}
分类: {genre}
BPM: {bpm}
版本: {version}
"""

_CHU_SONG_INFO_TEMPLATE = """[中二节奏] 乐曲信息
{title}({id})
艺术家: {artist}
分类: {genre}
BPM: {bpm}
版本: {version}
定数: {diff_values}
"""

_DIFFICULTY_VALUE_MAP = {"BASIC": 0, "ADVANCED": 1, "EXPERT": 2, "MASTER": 3, "REMASTER": 4, "RE:MASTER": 4}

alconna_help = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "help",
        meta=CommandMeta("显示帮助信息", usage=".help"),
    ),
    priority=50,
    block=False,
    rule=to_me(),
)

alconna_bind = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "bind",
        Subcommand("help"),
        Subcommand("lxns", Args["token", str], help_text=".bind lxns <落雪咖啡屋的个人 API 密钥> 绑定落雪咖啡屋查分器"),
        Subcommand("divingfish", help_text=".bind divingfish 绑定水鱼查分器"),
        meta=CommandMeta("[查分器相关]绑定游戏账号/查分器"),
    ),
    priority=10,
    block=True,
    skip_for_unmatch=False,
    rule=to_me(),
)

alconna_import = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "import",
        Subcommand("divingfish", help_text="导入成绩到水鱼查分器"),
        Subcommand("lxns", help_text="导入成绩到落雪查分器"),
        Subcommand("all", help_text="同时导入成绩到落雪和水鱼查分器"),
        Args["qr_code", str],
        meta=CommandMeta("[舞萌DX]导入游玩次数或同步成绩到查分器", usage=".import [divingfish|lxns|all] <qr_code>"),
    ),
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_queue = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "排卡",
        Args["args?", AllParam(str)],
        meta=CommandMeta(
            "[排卡] 群聊排卡查询、报卡与店铺管理",
            usage=".排卡 帮助",
        ),
    ),
    aliases={"queue"},
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_ticket = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "ticket",
        Args["qr_code", str],
        meta=CommandMeta("[舞萌DX]发送六倍票", usage=".ticket <qr_code>"),
    ),
    priority=10,
    block=True,
    rule=to_me(),
    permission=lambda: config.enable_arcade_write,
)

alconna_logout = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "logout",
        Args["qr_code", str],
        meta=CommandMeta("[舞萌DX]尝试强制登出", usage=".logout <qr_code>"),
    ),
    priority=10,
    block=True,
    rule=to_me(),
    permission=lambda: config.enable_arcade_write,
)

alconna_unlock = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "unlock",
        Args["qr_code", str],
        meta=CommandMeta("[舞萌DX]解锁新框紫铺", usage=".unlock <qr_code>"),
    ),
    priority=10,
    block=True,
    rule=to_me(),
    permission=lambda: config.enable_arcade_write,
)

alconna_give = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "give",
        Args["kind", str],
        Args["item_id", int],
        Args["qr_code", str],
        meta=CommandMeta("[舞萌DX]发放收藏品", usage=".give <类型> <物品ID> <qr_code>"),
    ),
    priority=10,
    block=True,
    rule=to_me(),
    permission=lambda: config.enable_arcade_write,
)

alconna_map = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "map",
        Args["map_query", str],
        Args["qr_code", str],
        meta=CommandMeta("[舞萌DX]跑图", usage=".map <地图ID|名称> <qr_code>"),
    ),
    priority=10,
    block=True,
    rule=to_me(),
    permission=lambda: config.enable_arcade_write,
)

alconna_unbind = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "unbind",
        Args["provider", Literal["all", "lxns", "divingfish", "maimai"]],
        meta=CommandMeta("[查分器相关]解绑查分器账号", usage=".unbind <all|lxns|divingfish|maimai>"),
    ),
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_source = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "source",
        Args["provider", str],
        meta=CommandMeta("[查分器相关]设置默认查分器", usage=".source <lxns|divingfish>"),
    ),
    priority=10,
    block=True,
    aliases={"provider"},
    rule=to_me(),
)


alconna_alias = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "alias",
        Subcommand("help"),
        Subcommand(
            "add", Args["song_id", int], Args["alias", str], help_text=".alias add <乐曲ID> <别名> 添加乐曲别名"
        ),
        Subcommand("update", help_text=".alias update 更新本地乐曲别名列表"),
        Subcommand("query", Args["name", AllParam(str)], help_text=".alias query <id|别名> 查询该歌曲有什么别名"),
        meta=CommandMeta("[舞萌DX]乐曲别名管理"),
    ),
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_plate_process = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        r"re:(.+)进度\s?(.+)?",
        meta=CommandMeta(
            "[舞萌DX]牌子进度",
            usage=".真极进度 / .熊将进度 难 / .紫舞舞进度",
        ),
    ),
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_level_process = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        r"re:([0-9]+\+?)\s?([abcdsfxp\+]+)\s?([\u4e00-\u9fa5]+)?进度\s?([0-9]+)?\s?(.+)?",
        meta=CommandMeta(
            "[舞萌DX]等级进度",
            usage=".13+ sss 进度 / .14 ap 进度",
        ),
    ),
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_update = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "update",
        Subcommand("songs", help_text=".update songs 更新乐曲信息数据库"),
        Subcommand("alias", help_text=".update alias 更新乐曲别名列表"),
        Subcommand("chart", help_text=".update chart 更新 music_chart.json 文件"),
        Subcommand("tags", help_text=".update tags 更新谱面标签 combined_tags.json 文件"),
        meta=CommandMeta("[舞萌DX]更新乐曲信息、别名、拟合定数或标签"),
    ),
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_fortune = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "fortune",
        meta=CommandMeta("[舞萌DX]获取今日上机运势"),
    ),
    aliases={"今日舞萌"},
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_analysis = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "analysis",
        meta=CommandMeta("[舞萌DX]根据 B100 获取玩家成分"),
    ),
    aliases={"底力分析", "成分分析"},
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_trend = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "trend",
        Args["time_range?", str],
        Args["render_mode?", Literal["simple", "detailed"]],
        meta=CommandMeta(
            "[舞萌DX]生成玩家 DX Rating 趋势（需绑定落雪查分器）",
            usage=".trend [7天|1个月] [simple|detailed]",
        ),
    ),
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_recommend = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "recommend",
        meta=CommandMeta("[舞萌DX]生成随机推分曲目"),
    ),
    aliases={"什么推分", "推分", "推分推荐"},
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_maistatus = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "maistatus",
        meta=CommandMeta("[舞萌DX]检测服务器状态（可选渲染状态页截图）", usage=".maistatus"),
    ),
    aliases={"舞萌状态"},
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_netupdate = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "netupdate",
        Args["title_ver?", str],
        Subcommand("download", help_text=".netupdate download [版本] 下载全部机台更新包（管理员）"),
        meta=CommandMeta(
            "[舞萌DX]查询机台更新事件（ALL.Net 配信指示書）",
            usage=".netupdate [版本]",
        ),
    ),
    aliases={"机台更新", "更新包"},
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_rikka = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "rikka",
        meta=CommandMeta("输出 Rikka 插件信息"),
    ),
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_mai = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "mai",
        Subcommand("help", help_text="[舞萌DX] 生成 mai 子指令帮助列表"),
        Subcommand("b50", help_text="[舞萌DX] 生成玩家 Best 50"),
        Subcommand("r50", help_text="[舞萌DX] 生成玩家 Recent 50 (需绑定落雪查分器)"),
        Subcommand("n50", help_text="[舞萌DX] 生成玩家基于拟合系数的 Top-50"),
        Subcommand("ap50", help_text="[舞萌DX] 生成玩家 ALL PERFECT 50"),
        Subcommand("pc50", help_text="[舞萌DX] 生成玩家游玩次数 Top-50"),
        Subcommand(
            "chart",
            Args["music_id", str],
            help_text="[舞萌DX] 下载谱面并打包 /mai chart <乐曲ID>",
        ),
        Subcommand(
            "minfo",
            Args["name", AllParam(str)],
            help_text="[舞萌DX]获取乐曲信息 /mai minfo <id|别名>",
        ),
        Subcommand(
            "random",
            Args["filters", AllParam(str)],
            alias={"随机乐曲", "随"},
            help_text="[舞萌DX]随机抽取乐曲 /mai random [难度] [等级|定数]",
        ),
        Subcommand(
            "score",
            Args["name", AllParam(str)],
            help_text="[舞萌DX]获取单曲游玩情况 /mai score <id|别名>",
        ),
        Subcommand(
            "scorelist",
            Args["arg", AllParam(str)],
            help_text="[舞萌DX]获取指定条件的成绩列表 /mai scorelist <level|ach|diff> [page]",
        ),
        Subcommand(
            "runmap",
            Args["map_query", str],
            Args["qr_code", str],
            help_text="[舞萌DX]跑图 /mai runmap <map> <qr_code>",
        ),
        meta=CommandMeta(
            "[舞萌DX] 舞萌相关指令",
            usage="/mai help",
        ),
    ),
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_b50 = on_alconna(
    Alconna(COMMAND_PREFIXES, "b50", meta=CommandMeta("[舞萌DX] 生成玩家 Best 50")),
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_ap50 = on_alconna(
    Alconna(COMMAND_PREFIXES, "ap50", meta=CommandMeta("[舞萌DX] 生成玩家 ALL PERFECT 50")),
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_r50 = on_alconna(
    Alconna(COMMAND_PREFIXES, "r50", meta=CommandMeta("[舞萌DX] 生成玩家 Recent 50 (需绑定落雪查分器)")),
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_n50 = on_alconna(
    Alconna(COMMAND_PREFIXES, "n50", meta=CommandMeta("[舞萌DX] 生成玩家基于拟合系数的 Top-50")),
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_pc50 = on_alconna(
    Alconna(COMMAND_PREFIXES, "pc50", meta=CommandMeta("[舞萌DX] 生成玩家游玩次数 Top-50")),
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_minfo = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "minfo",
        Args["name", AllParam(str)],
        meta=CommandMeta("[舞萌DX]获取乐曲信息 /minfo <id|别名>"),
    ),
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_random = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "random",
        Args["filters", AllParam(str)],
        meta=CommandMeta("[舞萌DX]随机抽取乐曲 /random [难度] [等级|定数]"),
    ),
    aliases={"随机乐曲", "随"},
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_score = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "score",
        Args["name", AllParam(str)],
        meta=CommandMeta("[舞萌DX]获取单曲游玩情况 /score <id|别名>"),
    ),
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_scorelist = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "scorelist",
        Args["arg", AllParam(str)],
        meta=CommandMeta("[舞萌DX]获取指定条件的成绩列表 /scorelist <level|ach|diff> [page]"),
    ),
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_chu = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "chu",
        Subcommand("b30", help_text="[中二节奏]生成玩家 Best 30"),
        Subcommand("r50", help_text="[中二节奏]生成玩家 Recent 50"),
        Subcommand("ap50", help_text="[中二节奏]生成玩家 ALL PERFECT 30", alias={"ap30", "aj50", "aj30"}),
        Subcommand(
            "minfo",
            Args["name", AllParam(str)],
            help_text="[中二节奏]获取乐曲信息 /chu minfo <id|曲名>",
        ),
        Subcommand("random", help_text="[中二节奏]随机获取一首乐曲"),
        Subcommand(
            "score",
            Args["name", AllParam(str)],
            help_text="[中二节奏]获取单曲游玩情况 /chu score <id|曲名>",
        ),
        Subcommand(
            "scorelist",
            Args["arg", AllParam(str)],
            help_text="[中二节奏]获取指定条件的成绩列表 /chu scorelist [level] [page]",
        ),
        meta=CommandMeta(
            "[中二节奏]中二节奏统一命令头",
            usage="/chu <subcommand> [args]",
        ),
    ),
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_location_mai = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "location-mai",
        Subcommand(
            "list",
            Args["num?", int],
            help_text=".location-mai list [num = 5] 列出前 num 个舞萌店铺",
        ),
        Subcommand(
            "search",
            Args["name", AllParam(str)],
            help_text=".location-mai search <name> 搜索带 name 的舞萌店铺",
        ),
        Subcommand(
            "subscribe",
            Args["keyword", str],
            help_text=".location-mai subscribe <keyword> [group_id] 订阅舞萌店铺变动提醒",
        ),
        Subcommand(
            "unsubscribe",
            Args["keyword?", str],
            help_text=".location-mai unsubscribe [keyword] 取消订阅指定关键词的舞萌店铺变动提醒",
        ),
        Subcommand(
            "subs",
            help_text=".location-mai subs 查看当前已订阅的舞萌店铺关键词",
        ),
        Subcommand("sync", help_text=".location-mai sync [管理员]重新同步店铺列表", alias={"reload"}),
        meta=CommandMeta(
            "[舞萌DX]舞萌店铺分布",
            usage=".location-mai list [num] / .location-mai search <name> / .location-mai subscribe <keyword>",
        ),
    ),
    aliases={"舞萌店铺", "舞萌店铺分布"},
    priority=10,
    block=True,
    rule=to_me(),
)

alconna_location_chu = on_alconna(
    Alconna(
        COMMAND_PREFIXES,
        "location-chu",
        Subcommand(
            "list",
            Args["num?", int],
            help_text=".location-chu list [num = 5] 列出前 num 个中二店铺",
        ),
        Subcommand(
            "search",
            Args["name", AllParam(str)],
            help_text=".location-chu search <name> 搜索带 name 的中二店铺",
        ),
        Subcommand(
            "subscribe",
            Args["keyword", str],
            help_text=".location-chu subscribe <keyword> 订阅中二店铺变动提醒",
        ),
        Subcommand(
            "unsubscribe",
            Args["keyword?", str],
            help_text=".location-chu unsubscribe [keyword] 取消订阅指定关键词的中二店铺变动提醒",
        ),
        Subcommand(
            "subs",
            help_text=".location-chu subs 查看当前已订阅的中二店铺关键词",
        ),
        Subcommand("sync", help_text=".location-chu sync [管理员]重新同步店铺列表", alias={"reload"}),
        meta=CommandMeta(
            "[中二节奏]中二店铺分布",
            usage=".location-chu list [num] / .location-chu search <name> / .location-chu subscribe <keyword>",
        ),
    ),
    aliases={"中二店铺", "中二店铺分布"},
    priority=10,
    block=True,
    rule=to_me(),
)


@alconna_help.handle()
async def handle_help(event: Event):
    user_id = event.get_user_id()

    help_text = (
        "Rikka 查分器帮助:\n"
        "--- 查分器相关 ---\n"
        ".bind <查分器名称> <API密钥> 绑定查分器账号\n"
        ".unbind <查分器名称> 解绑游戏账号/查分器\n"
        ".source <查分器名称> 设置默认查分器\n"
        "--- 舞萌DX ---\n"
        ".mai help 获取舞萌指令列表\n"
        ".mai b50 获取玩家 Best 50\n"
        ".mai ap50 获取玩家 ALL PERFECT 50\n"
        ".mai r50 获取玩家 Recent 50 (需绑定落雪查分器)\n"
        ".mai n50 获取玩家拟合系数 Top-50\n"
        f".mai pc50 生成玩家游玩次数 Top50 （{'当前不可用' if not config.enable_arcade_provider else '需通过 `.import` 导入游戏成绩'})\n"
        ".mai chart <乐曲ID> 下载谱面并打包为 adx\n"
        ".mai minfo <乐曲ID/别名> 获取乐曲信息\n"
        ".mai score <乐曲ID/别名> 获取单曲游玩情况\n"
        ".mai scorelist <level|ach|diff> [页码] 获取指定条件的成绩列表\n"
        ".mai random 随机获取一首乐曲（可选难度、等级、定数）\n"
        ".alias 管理乐曲别名（添加、查询、更新）\n"
        ".update songs 更新乐曲信息数据库\n"
        ".update alias 更新乐曲别名列表\n"
        ".update chart 更新拟合定数文件\n"
        ".update tags 更新谱面标签文件\n"
        ".trend [时间范围] [simple|detailed] 获取玩家的 DX Rating 趋势（默认 simple；detailed 显示新旧版本分数）\n"
        f".成分分析 根据 B100 获取玩家成分分析 {'(当前不可用)' if not is_song_tags_available() else ''}\n"
        ".今日舞萌 获取今日出勤运势\n"
        ".舞萌状态 检测服务器状态\n"
        ".netupdate [版本] 查询机台更新事件（更新包清单）\n"
        ".netupdate download [版本] 下载全部机台更新包（管理员）\n"
        f".推分推荐 生成随机推分曲目 {'(当前不可用)' if not is_song_tags_available() else ''}\n"
        f".import [divingfish] <qr_code> 导入游玩次数或同步到水鱼 {'当前不可用' if not config.enable_arcade_provider else ''}\n"
        f"{'.ticket <qr_code> 发送六倍票\n' if config.enable_arcade_write else ''}"
        f"{'.logout <qr_code> 尝试强制登出\n' if config.enable_arcade_write else ''}"
        f"{'.unlock <qr_code> 解锁新框紫铺\n' if config.enable_arcade_write else ''}"
        f"{'.give <类型> <物品ID> <qr_code> 发放收藏品\n' if config.enable_arcade_write else ''}"
        f"{'.map <地图ID|名称> <qr_code> 跑图\n' if config.enable_arcade_write else ''}"
        "--- 中二节奏 ---\n"
        ".chu help 获取中二相关指令列表\n"
        ".chu b30 获取玩家 Best 30\n"
        ".chu r50 获取玩家 Recent 50\n"
        ".chu ap30 获取玩家 ALL PERFECT 30\n"
        ".chu minfo <乐曲ID> 获取乐曲信息\n"
        ".chu random 随机获取一首乐曲\n"
        ".chu score <乐曲ID|曲名> 获取单曲游玩情况\n"
        ".chu scorelist [等级] [页码] 获取成绩列表\n\n"
        "--- 排卡 ---\n"
        ".排卡 帮助 查看排卡店铺管理与趋势预测指令\n"
        "几卡 / <店铺别名>几卡 查询当前排卡\n"
        "<店铺别名><数量>卡 上报排卡，如 舞萌3卡\n\n"
        "--- 店铺查询 ---\n"
        ".location-mai list [num] 列出前 num 个舞萌店铺\n"
        ".location-mai search <name> 搜索舞萌店铺\n"
        ".location-mai subscribe <keyword> [group_id] 订阅舞萌店铺变动提醒\n"
        ".location-mai unsubscribe <keyword> 取消订阅舞萌店铺变动提醒\n"
        ".location-mai subs 查看当前已订阅的舞萌店铺关键词\n"
        ".location-mai sync [管理员]重新同步店铺列表\n"
        ".location-chu list [num] 列出前 num 个中二店铺\n"
        ".location-chu search <name> 搜索中二店铺\n"
        ".location-chu subscribe <keyword> [group_id] 订阅中二店铺变动提醒\n"
        ".location-chu unsubscribe <keyword> 取消订阅中二店铺变动提醒\n"
        ".location-chu subs 查看当前已订阅的中二店铺关键词\n"
        ".location-chu sync [管理员]重新同步店铺列表"
    )

    await _send_message(user_id, help_text, finish=True)


@alconna_bind.assign("lxns")
@catch_exception("尝试连接到落雪服务器时遇到错误")
async def handle_bind_lxns(
    event: Event,
    db_session: async_scoped_session,
    mai_score_provider: LXNSScoreProvider = Depends(get_lxns_provider),
    chu_score_provider: LXNSChuScoreProvider = Depends(get_lxns_chu_provider),
    token: Match[str] = AlconnaMatch("token"),
):
    user_id = event.get_user_id()

    if not token.available:
        await _send_message(user_id, "请输入有效的落雪咖啡屋 API 密钥", finish=True)
        return

    lxns_token = token.result
    player_info = None
    chu_info = None

    logger.debug("尝试验证玩家 API 密钥是否正确")
    try:
        player_info = await mai_score_provider.fetch_player_info_by_user_token(lxns_token)
        await UserBindInfoORM.set_user_mai_friend_code(db_session, user_id, player_info.friend_code)  # type: ignore
        await UserBindInfoORM.set_lxns_api_key(db_session, user_id, lxns_token)
    except (ClientResponseError, PermissionError, LookupError) as e:
        logger.warning(f"玩家提供的 API 可能有误: {e}")

    # 同时尝试获取中二节奏好友码
    try:
        chu_info = await chu_score_provider.fetch_player_info_by_user_token(lxns_token)
        await UserBindInfoORM.set_user_chu_friend_code(db_session, user_id, str(chu_info.friend_code))
        logger.debug(f"[{user_id}] 绑定时自动获取中二好友码: {chu_info.friend_code}")
    except Exception as e:
        logger.debug(f"[{user_id}] 获取中二好友码失败: {e}")

    if player_info or chu_info:
        await _send_message(user_id, "已成功绑定落雪查分器⭐", finish=True)

    await _send_message(user_id, "无法查询到有效的绑定信息，请检查 API Key 是否正确。", finish=True)
    return


@alconna_bind.assign("divingfish")
async def handle_bind_divingfish(
    db_session: async_scoped_session,
    event: Event,
    divingfish_provider: DivingFishScoreProvider = Depends(get_divingfish_provider),
):
    user_id = event.get_user_id()

    await divingfish_provider.start_binding(user_id)
    player_info = await divingfish_provider.fetch_player_info(DivingFishParams(user_id))

    await UserBindInfoORM.set_diving_fish_as_binded(db_session, user_id)

    await _send_message(user_id, f"已绑定至水鱼账号: {player_info.name}", finish=True)


@alconna_bind.assign("help")
async def handle_bind_help(event: Event):
    user_id = event.get_user_id()

    help_text = (
        "查分器绑定帮助:\n"
        ".bind 显示绑定信息和帮助文本\n"
        ".bind lxns <落雪咖啡屋的个人 API 密钥> 绑定落雪咖啡屋查分器\n"
        ".bind divingfish 绑定水鱼查分器\n"
    )

    await _send_message(user_id, help_text, finish=True)


@alconna_bind.assign("$main")
async def handle_bind_main(event: Event, db_session: async_scoped_session):
    user_id = event.get_user_id()
    user_bind_info = await UserBindInfoORM.get_user_bind_info(db_session, user_id)
    lxns_binded = False
    divingfish_binded = False
    default_source = "未设置"
    if user_bind_info:
        if user_bind_info.lxns_api_key and user_bind_info.mai_friend_code:
            lxns_binded = True
        if user_bind_info.diving_fish_oauth:
            divingfish_binded = True
        if user_bind_info.default_provider:
            default_source = "落雪" if user_bind_info.default_provider == "lxns" else "水鱼"

    lxns = "已绑定" if lxns_binded else "未绑定"
    divingfish = "已绑定" if divingfish_binded else "未绑定"
    chu_binded = bool(user_bind_info and user_bind_info.chu_friend_code)
    chu_status = f"已绑定 ({user_bind_info.chu_friend_code})" if user_bind_info and chu_binded else "未绑定"
    user_bind_detail = (
        f"查分器绑定情况:\n"
        f"- 落雪查分器: {lxns}\n"
        f" - 水鱼查分器: {divingfish}\n"
        f" - 中二节奏: {chu_status}\n\n"
        f"当前默认查分源: {default_source}"
    )

    await _send_message(user_id, user_bind_detail)

    return await handle_bind_help(event)


@alconna_import.assign("$main")
@catch_exception("导入游玩次数失败")
async def handle_import_play_count(
    event: Event,
    db_session: async_scoped_session,
    qr_code: Match[str] = AlconnaMatch("qr_code"),
):
    user_id = event.get_user_id()

    if not config.enable_arcade_provider:
        await _send_message(user_id, "机台源不可用，无法执行该操作", finish=True)
        return

    if not qr_code.available or not qr_code.result:
        await _send_message(user_id, "请提供二维码内容: .import <qr_code>", finish=True)
        return

    workflow_result = await run_extend_score_workflow(qr_code.result)

    records: list[tuple[int, int, int]] = []
    for item in workflow_result:
        if not isinstance(item, dict):
            continue
        try:
            song_id = int(item["musicId"])
            difficulty = int(item["level"])
            play_count = int(item["playCount"])
        except (KeyError, TypeError, ValueError):
            continue
        records.append((song_id, difficulty, play_count))

    if not records:
        await _send_message(user_id, "未获取到可用的游玩次数数据", finish=True)
        return

    imported = await MaiPlayCountORM.upsert_user_play_counts(db_session, user_id, records)

    await _send_message(user_id, f"已导入 {imported} 条游玩次数记录", finish=True)


@alconna_import.assign("divingfish")
@catch_exception("更新水鱼查分器失败")
async def handle_import_divingfish(
    event: Event,
    db_session: async_scoped_session,
    qr_code: Match[str] = AlconnaMatch("qr_code"),
    divingfish_provider: DivingFishScoreProvider = Depends(get_divingfish_provider),
):
    user_id = event.get_user_id()

    if not config.enable_arcade_provider:
        await _send_message(user_id, "机台源不可用，无法执行该操作", finish=True)
        return

    if not qr_code.available or not qr_code.result:
        await _send_message(user_id, "请提供二维码内容: .import <qr_code>", finish=True)
        return

    # 检查是否绑定了水鱼
    bind_info = await UserBindInfoORM.get_user_bind_info(db_session, user_id)
    if not bind_info or not bind_info.diving_fish_oauth:
        await _send_message(user_id, "未绑定水鱼查分器，请使用 `.bind divingfish` 进行绑定", finish=True)
        return

    identifier = DivingFishParams(user_id=event.get_user_id())

    workflow_result = await run_extend_score_workflow(qr_code.result)
    if not workflow_result:
        await _send_message(user_id, "未获取到可用的游玩次数数据", finish=True)
        return

    divingfish_scores = await divingfish_provider.convert_to_diving_fish_format(workflow_result)
    await divingfish_provider.upload_to_diving_fish(identifier, divingfish_scores)

    # 同时更新本地游玩次数数据库
    records: list[tuple[int, int, int]] = []
    for item in workflow_result:
        if not isinstance(item, dict):
            continue
        try:
            song_id = int(item["musicId"])
            difficulty = int(item["level"])
            play_count = int(item["playCount"])
        except (KeyError, TypeError, ValueError):
            continue
        records.append((song_id, difficulty, play_count))
    imported = await MaiPlayCountORM.upsert_user_play_counts(db_session, user_id, records)

    await _send_message(user_id, f"水鱼查分器更新成功！共更新了 {imported} 条记录", finish=True)


@alconna_import.assign("lxns")
@catch_exception()
async def handle_import_lxns(
    event: Event, db_session: async_scoped_session, qr_code: Match[str] = AlconnaMatch("qr_code")
):
    user_id = event.get_user_id()

    if not config.enable_arcade_provider:
        await _send_message(user_id, "机台源不可用，无法执行该操作", finish=True)
        return

    if not qr_code.available or not qr_code.result:
        await _send_message(user_id, "请提供二维码内容: .import <qr_code>", finish=True)
        return

    # 检查是否绑定了落雪查分器
    bind_info = await UserBindInfoORM.get_user_bind_info(db_session, user_id)
    if not bind_info or not bind_info.lxns_api_key:
        await _send_message(user_id, "未绑定落雪查分器，请使用 .bind lxns <API密钥> 命令绑定", finish=True)
        return
    user_token = bind_info.lxns_api_key

    try:
        all_scores = await run_extend_score_workflow(qr_code.result)
    except RuntimeError as e:
        logger.error(f"登录失败: {e}")
        await _send_message(user_id, f"登录失败: {e}", finish=True)
        return

    if not all_scores:
        await _send_message(user_id, "未获取到可用的游玩次数数据", finish=True)
        return
    logger.debug(f"获取到的成绩数量: {len(all_scores)}")

    updated_scores = await get_updated_score(all_scores, user_token)  # type: ignore
    logger.debug(f"需要更新的成绩数量: {len(updated_scores)}")
    if not updated_scores:
        await _send_message(user_id, "没有需要更新的成绩", finish=True)
        return

    logger.debug("尝试上传至落雪服务器...")
    upload_scores = convert_to_lxns_maimai_format(updated_scores)
    await upload_to_lxns_maimai(user_token, upload_scores)
    get_lxns_provider().invalidate_scores_cache(user_token)

    # 同时更新本地游玩次数数据库
    records: list[tuple[int, int, int]] = []
    for item in all_scores:
        if not isinstance(item, dict):
            continue
        try:
            song_id = int(item["musicId"])
            difficulty = int(item["level"])
            play_count = int(item["playCount"])
        except (KeyError, TypeError, ValueError):
            continue
        records.append((song_id, difficulty, play_count))
    await MaiPlayCountORM.upsert_user_play_counts(db_session, user_id, records)

    await _send_message(user_id, f"落雪查分器更新成功！共更新了 {len(updated_scores)} 条记录", finish=True)


@alconna_import.assign("all")
@catch_exception()
async def handle_import_all(
    event: Event,
    db_session: async_scoped_session,
    qr_code: Match[str] = AlconnaMatch("qr_code"),
    divingfish_provider: DivingFishScoreProvider = Depends(get_divingfish_provider),
):
    user_id = event.get_user_id()

    if not config.enable_arcade_provider:
        await _send_message(user_id, "机台源不可用，无法执行该操作", finish=True)
        return

    if not qr_code.available or not qr_code.result:
        await _send_message(user_id, "请提供二维码内容: .import <qr_code>", finish=True)
        return

    # 检查是否绑定了落雪查分器和水鱼查分器
    bind_info = await UserBindInfoORM.get_user_bind_info(db_session, user_id)
    if not bind_info or not bind_info.lxns_api_key or not bind_info.diving_fish_oauth:
        await _send_message(user_id, "未同时绑定落雪查分器，请使用 .bind 命令绑定", finish=True)
        return
    lxns_user_token = bind_info.lxns_api_key
    divingfish_param = DivingFishParams(user_id=user_id)

    all_scores = await run_extend_score_workflow(qr_code.result)
    if not all_scores:
        await _send_message(user_id, "未获取到可用的游玩次数数据", finish=True)
        return
    logger.debug(f"获取到的成绩数量: {len(all_scores)}")

    # divingfish
    logger.debug("更新水鱼查分器...")
    divingfish_scores = await divingfish_provider.convert_to_diving_fish_format(all_scores)
    await divingfish_provider.upload_to_diving_fish(divingfish_param, divingfish_scores)

    # lxns
    logger.debug("更新落雪查分器...")
    updated_scores = await get_updated_score(all_scores, lxns_user_token)  # type: ignore
    logger.debug(f"更新的成绩数量: {len(all_scores) - len(updated_scores)}")
    lxns_scores = convert_to_lxns_maimai_format(updated_scores)
    await upload_to_lxns_maimai(lxns_user_token, lxns_scores)
    get_lxns_provider().invalidate_scores_cache(lxns_user_token)

    # 同时更新本地游玩次数数据库
    records: list[tuple[int, int, int]] = []
    for item in all_scores:
        if not isinstance(item, dict):
            continue
        try:
            song_id = int(item["musicId"])
            difficulty = int(item["level"])
            play_count = int(item["playCount"])
        except (KeyError, TypeError, ValueError):
            continue
        records.append((song_id, difficulty, play_count))
    imported = await MaiPlayCountORM.upsert_user_play_counts(db_session, user_id, records)

    await _send_message(user_id, f"查分器更新成功！共更新了 {imported} 条记录", finish=True)


qr_import_trigger = on_message(priority=10, block=False)


@qr_import_trigger.handle()
async def handle_qr_code_import(
    event: Event,
    bot: Bot,
    db_session: async_scoped_session,
):
    if not config.enable_arcade_provider:
        return

    try:
        message = UniMessage.of(event.get_message(), bot=bot)
    except Exception as exc:
        logger.debug(f"解析消息中的图片失败: {exc}")
        return

    qr_code = await extract_qr_code(event, bot, message)
    if not qr_code:
        return

    user_id = event.get_user_id()
    bind_info = await UserBindInfoORM.get_user_bind_info(db_session, user_id)
    lxns_binded = bool(bind_info and bind_info.lxns_api_key)
    divingfish_binded = bool(bind_info and bind_info.diving_fish_oauth)
    qr_code_match = Match(qr_code, True)

    logger.info(f"[{user_id}] 从图片中识别到二维码，自动执行导入")

    if lxns_binded and divingfish_binded:
        await handle_import_all(event, db_session, qr_code_match, get_divingfish_provider())
        return
    if lxns_binded:
        await handle_import_lxns(event, db_session, qr_code_match)
        return
    if divingfish_binded:
        await handle_import_divingfish(event, db_session, qr_code_match, get_divingfish_provider())
        return

    await _send_message(user_id, "未绑定任何查分器，本次仅导入本地游玩次数")
    await handle_import_play_count(event, db_session, qr_code_match)


_QUEUE_HELP_TEXT = (
    "排卡帮助:\n"
    ".排卡 列表 查看本群排卡店铺\n"
    ".排卡 添加 <店铺名> 添加店铺（默认营业时间 10:00-23:00）\n"
    ".排卡 改名 <店铺名> <新名称> 修改店铺名称\n"
    ".排卡 删除 <店铺名> 删除店铺及其报卡记录\n"
    ".排卡 使用 <店铺名> 设为默认店铺\n"
    ".排卡 别名 <店铺名> <别名> 添加店铺别名\n"
    ".排卡 营业时间 <店铺名> <开始> <结束> 设置营业时间，如 10:00 23:00\n"
    ".排卡 机台 <店铺名> <类型> <数量> 设置机台类型与数量，数量为 0 时移除\n"
    ".排卡 信息 <店铺名> 查看店铺配置与当前排卡\n"
    ".排卡 报卡 <店铺名> <数量> 上报排卡数量，也可直接发送 <店铺别名><数量>卡\n"
    ".排卡 查卡 [店铺名] 查询排卡，也可直接发送 几卡 或 <店铺别名>几卡\n"
    ".排卡 预测 [店铺名] 查看基于历史报卡的排卡趋势预测\n"
    "快捷报卡示例：舞萌3卡、舞萌+1卡、舞萌-1卡；快捷查卡示例：几卡、舞萌几卡"
)

_QUEUE_FORECAST_DISCLAIMER = "⚠️ 预测仅供参考；店铺活动、机台更新等特殊情况可能导致偏差，实际以现场为准。"


def _get_queue_group_scope(bot: Bot, event: Event) -> Optional[str]:
    """获取排卡数据所属群聊作用域，非群聊返回 None。"""
    session = extract_session(bot, event)
    if session.level not in (SessionLevel.LEVEL2, SessionLevel.LEVEL3):
        return None
    return session.get_id(SessionIdType.GROUP)


def _format_queue_report_time(timestamp: int, now: datetime) -> str:
    """将报卡时间格式化为本地绝对时间和相对时间。"""
    report_time = datetime.fromtimestamp(timestamp, now.tzinfo)
    elapsed = max(0, int(now.timestamp()) - timestamp)
    if elapsed < 60:
        relative = "刚刚"
    elif elapsed < 3600:
        relative = f"{elapsed // 60} 分钟前"
    elif elapsed < 86400:
        relative = f"{elapsed // 3600} 小时前"
    else:
        relative = f"{elapsed // 86400} 天前"
    return f"{report_time:%m-%d %H:%M}（{relative}）"


def _format_queue_machines(store: QueueStore) -> str:
    """格式化店铺机台配置。"""
    machines = parse_machines(store.machines)
    if not machines:
        return "未设置"
    total = sum(machine.count for machine in machines)
    return "、".join(f"{machine.type}×{machine.count}" for machine in machines) + f"（共 {total} 台）"


def _predict_queue_for_store(store: QueueStore, reports: list[QueueReportPoint], now: datetime) -> QueuePrediction:
    """根据店铺配置与历史报卡构建排卡预测。"""
    machine_count = sum(machine.count for machine in parse_machines(store.machines))
    return build_queue_prediction(
        reports,
        open_time=store.open_time,
        close_time=store.close_time,
        machine_count=machine_count,
        now=now,
    )


async def _get_queue_report_points(
    db_session: async_scoped_session, store: QueueStore, now: datetime
) -> list[QueueReportPoint]:
    """获取预测所需的近期限报卡样本。"""
    since_timestamp = int(now.timestamp()) - QUEUE_HISTORY_WINDOW_DAYS * 24 * 60 * 60
    reports = await QueueReportORM.get_reports(db_session, store.id, since_timestamp=since_timestamp)
    return [QueueReportPoint(timestamp=report.timestamp, count=report.count) for report in reports]


async def _build_queue_query_message(db_session: async_scoped_session, store: QueueStore, now: datetime) -> str:
    """构造关键词查卡回复。"""
    latest = await QueueReportORM.get_latest_report(db_session, store.id)
    if latest is None:
        return (
            f"「{store.name}」暂无报卡记录。\n"
            "可以直接发送 `<店铺别名><数量>卡` 报卡，例如：舞萌3卡；"
            "也可以使用 `.排卡 报卡 <店铺名> <数量>`。"
        )

    reports = await _get_queue_report_points(db_session, store, now)
    prediction = _predict_queue_for_store(store, reports, now)
    is_open = is_queue_open(now, store.open_time, store.close_time)
    lines = [
        f"「{store.name}」排卡情况",
        f"最近报卡：{latest.count} 卡（{_format_queue_report_time(latest.timestamp, now)}，来自 {latest.reporter_id}）",
    ]
    if not is_open:
        lines.append(f"当前不在营业时间（{store.open_time} - {store.close_time}）")
    elif prediction.current_count is not None:
        lines.append(f"当前估算：约 {prediction.current_count} 卡")
    open_forecast = [
        point
        for point in prediction.forecast
        if is_queue_open(
            datetime.fromtimestamp(point.timestamp, now.tzinfo),
            store.open_time,
            store.close_time,
        )
    ]
    if is_open and open_forecast:
        next_point = open_forecast[0]
        next_time = datetime.fromtimestamp(next_point.timestamp, now.tzinfo)
        lines.append(f"趋势预测：{next_time:%H:%M} 约 {next_point.count} 卡")
    if is_open and prediction.best_timestamp is not None:
        best_time = datetime.fromtimestamp(prediction.best_timestamp, now.tzinfo)
        lines.append(f"较低峰时段：{best_time:%H:%M} 前后")
    lines.append(
        f"样本 {prediction.sample_count} 条，置信度 {prediction.confidence}%；" f"完整趋势：.排卡 预测 {store.name}"
    )
    return "\n".join(lines)


async def _build_queue_info_message(db_session: async_scoped_session, store: QueueStore, now: datetime) -> str:
    """构造店铺信息回复。"""
    latest = await QueueReportORM.get_latest_report(db_session, store.id)
    reports = await _get_queue_report_points(db_session, store, now)
    prediction = _predict_queue_for_store(store, reports, now)
    is_open = is_queue_open(now, store.open_time, store.close_time)
    aliases = " / ".join(parse_aliases(store.aliases)) or "无"
    lines = [
        f"「{store.name}」店铺信息",
        f"默认店铺：{'是' if store.is_default else '否'}",
        f"别名：{aliases}",
        f"营业时间：{store.open_time} - {store.close_time}",
        f"机台：{_format_queue_machines(store)}",
    ]
    if latest is None:
        lines.append("最近报卡：暂无")
    else:
        lines.append(
            f"最近报卡：{latest.count} 卡（{_format_queue_report_time(latest.timestamp, now)}，来自 {latest.reporter_id}）"
        )
        if is_open and prediction.current_count is not None:
            lines.append(f"当前估算：约 {prediction.current_count} 卡")
        if not is_open:
            lines.append(f"当前不在营业时间（{store.open_time} - {store.close_time}）")
    lines.append(f"历史样本：{prediction.sample_count} 条，预测置信度：{prediction.confidence}%")
    return "\n".join(lines)


def _build_queue_predict_message(store: QueueStore, reports: list[QueueReportPoint], now: datetime) -> str:
    """构造完整排卡趋势预测回复。"""
    prediction = _predict_queue_for_store(store, reports, now)
    is_open = is_queue_open(now, store.open_time, store.close_time)
    open_forecast = [
        point
        for point in prediction.forecast
        if is_queue_open(
            datetime.fromtimestamp(point.timestamp, now.tzinfo),
            store.open_time,
            store.close_time,
        )
    ]
    lines = [f"「{store.name}」排卡趋势预测（置信度 {prediction.confidence}%，样本 {prediction.sample_count} 条）"]
    if is_open and prediction.current_count is not None:
        lines.append(f"当前估算：约 {prediction.current_count} 卡")
    if not is_open:
        lines.append(f"当前不在营业时间（{store.open_time} - {store.close_time}）")

    if open_forecast:
        lines.append("未来时段预测：")
        for point in open_forecast:
            point_time = datetime.fromtimestamp(point.timestamp, now.tzinfo)
            day_type = "周末" if point_time.weekday() >= 5 else "周中"
            mark = " ★" if point.timestamp == prediction.best_timestamp else ""
            lines.append(f"· {point_time:%m-%d %H:%M}（{day_type}） 约 {point.count} 卡{mark}")
        if prediction.best_timestamp is not None:
            best_point = next(
                (point for point in open_forecast if point.timestamp == prediction.best_timestamp),
                None,
            )
            if best_point is not None:
                best_time = datetime.fromtimestamp(best_point.timestamp, now.tzinfo)
                lines.append(f"建议在 {best_time:%H:%M} 前后出勤（预计约 {best_point.count} 卡）")
    else:
        lines.append("预测时段内没有营业时间或数据不足，暂时无法生成趋势预测。")

    lines.append(_QUEUE_FORECAST_DISCLAIMER)
    return "\n".join(lines)


async def _apply_queue_report(
    db_session: async_scoped_session,
    store: QueueStore,
    operation: Literal["set", "add", "subtract"],
    value: int,
    reporter_id: str,
    now: datetime,
) -> tuple[int, int]:
    """按操作写入报卡记录，返回更新后的卡数与变化量。"""
    latest = await QueueReportORM.get_latest_report(db_session, store.id)
    previous_count = latest.count if latest else 0
    if operation == "set":
        new_count = value
    elif operation == "add":
        new_count = max(0, previous_count + value)
    else:
        new_count = max(0, previous_count - value)

    diff = new_count - previous_count
    await QueueReportORM.add_report(
        db_session,
        store,
        new_count,
        reporter_id,
        int(now.timestamp()),
    )
    return new_count, diff


async def _send_queue_store_not_found(user_id: str, reference: str) -> None:
    """回复未找到指定店铺的提示。"""
    await _send_message(user_id, f"本群没有名为「{reference}」的排卡店铺，请使用 `.排卡 列表` 查看", finish=True)


async def _resolve_queue_store_or_reply(
    db_session: async_scoped_session,
    group_scope: str,
    reference: Optional[str],
    user_id: str,
) -> Optional[QueueStore]:
    """解析店铺；无法解析时回复提示并返回 None。"""
    store = await QueueStoreORM.resolve_store(db_session, group_scope, reference)
    if store is not None:
        return store

    stores = await QueueStoreORM.get_stores_by_scope(db_session, group_scope)
    if not stores:
        message = "本群还没有排卡店铺，请使用 `.排卡 添加 <店铺名>` 添加"
    elif reference is None:
        message = "本群有多个排卡店铺，请指定店铺名，或先使用 `.排卡 使用 <店铺名>` 设置默认店铺"
    else:
        message = f"本群没有名为「{reference}」的排卡店铺，请使用 `.排卡 列表` 查看"
    await _send_message(user_id, message, finish=True)
    return None


@alconna_queue.handle()
@catch_exception("排卡操作失败")
async def handle_queue_command(
    event: Event,
    bot: Bot,
    db_session: async_scoped_session,
    args: Match[UniMessage] = AlconnaMatch("args"),
):
    user_id = event.get_user_id()
    group_scope = _get_queue_group_scope(bot, event)
    if group_scope is None:
        await _send_message(user_id, "排卡功能仅支持在群聊中使用", finish=True)
        return

    raw_args = args.result.extract_plain_text().strip() if args.available else ""
    tokens = [token for token in raw_args.split() if token]
    if not tokens:
        await _send_message(user_id, _QUEUE_HELP_TEXT, finish=True)
        return

    action = tokens[0].casefold()
    rest = tokens[1:]
    now = datetime.now().astimezone()
    reference: Optional[str]
    store: Optional[QueueStore]

    if action in {"help", "帮助", "?"}:
        await _send_message(user_id, _QUEUE_HELP_TEXT, finish=True)
        return

    if action in {"list", "列表", "ls"}:
        stores = await QueueStoreORM.get_stores_by_scope(db_session, group_scope)
        if not stores:
            await _send_message(
                user_id,
                "本群还没有排卡店铺，请使用 `.排卡 添加 <店铺名>` 添加",
                finish=True,
            )
            return
        lines = [f"本群排卡店铺（共 {len(stores)} 家）:"]
        latest_reports = await QueueReportORM.get_latest_reports(db_session, [store_item.id for store_item in stores])
        for store_item in stores:
            latest = latest_reports.get(store_item.id)
            aliases = parse_aliases(store_item.aliases)
            alias_text = f"（{'/'.join(aliases)}）" if aliases else ""
            machine_total = sum(machine.count for machine in parse_machines(store_item.machines))
            if latest is None:
                latest_text = "暂无报卡"
            else:
                latest_text = f"{latest.count} 卡（{_format_queue_report_time(latest.timestamp, now)}）"
            marker = "★" if store_item.is_default else "·"
            lines.append(
                f"{marker} {store_item.name}{alias_text}｜营业 {store_item.open_time}-{store_item.close_time}"
                f"｜机台 {machine_total} 台｜{latest_text}"
            )
        await _send_message(user_id, "\n".join(lines), finish=True)
        return

    if action in {"add", "添加", "新增"}:
        name = " ".join(rest).strip()
        if not name:
            await _send_message(user_id, "用法：.排卡 添加 <店铺名>", finish=True)
            return
        try:
            store = await QueueStoreORM.create_store(db_session, group_scope, name)
        except ValueError as exc:
            await _send_message(user_id, str(exc), finish=True)
            return
        default_note = "，并设为默认店铺" if store.is_default else ""
        await _send_message(
            user_id,
            f"已添加排卡店铺「{store.name}」{default_note}。\n"
            f"可继续使用 `.排卡 别名 {store.name} <别名>`、`.排卡 营业时间 {store.name} 10:00 23:00`、"
            f"`.排卡 机台 {store.name} 舞萌DX 4` 进行配置。",
            finish=True,
        )
        return

    if action in {"remove", "delete", "del", "删除"}:
        reference = " ".join(rest).strip()
        if not reference:
            await _send_message(user_id, "用法：.排卡 删除 <店铺名>", finish=True)
            return
        store = await QueueStoreORM.get_store_by_reference(db_session, group_scope, reference)
        if store is None:
            await _send_queue_store_not_found(user_id, reference)
            return
        store_name = store.name
        await QueueStoreORM.delete_store(db_session, store)
        await _send_message(user_id, f"已删除排卡店铺「{store_name}」及其报卡记录", finish=True)
        return

    if action in {"rename", "改名", "重命名"}:
        if len(rest) < 2:
            await _send_message(user_id, "用法：.排卡 改名 <店铺名> <新名称>", finish=True)
            return
        reference = rest[0]
        new_name = " ".join(rest[1:])
        store = await QueueStoreORM.get_store_by_reference(db_session, group_scope, reference)
        if store is None:
            await _send_queue_store_not_found(user_id, reference)
            return
        old_name = store.name
        try:
            await QueueStoreORM.rename_store(db_session, store, new_name)
        except ValueError as exc:
            await _send_message(user_id, str(exc), finish=True)
            return
        await _send_message(user_id, f"已将排卡店铺「{old_name}」改名为「{new_name.strip()}」", finish=True)
        return

    if action in {"use", "使用", "默认"}:
        reference = " ".join(rest).strip()
        if not reference:
            await _send_message(user_id, "用法：.排卡 使用 <店铺名>", finish=True)
            return
        store = await QueueStoreORM.get_store_by_reference(db_session, group_scope, reference)
        if store is None:
            await _send_queue_store_not_found(user_id, reference)
            return
        store_name = store.name
        await QueueStoreORM.set_default_store(db_session, store)
        await _send_message(user_id, f"已将「{store_name}」设为默认排卡店铺", finish=True)
        return

    if action in {"alias", "别名"}:
        if len(rest) < 2:
            await _send_message(user_id, "用法：.排卡 别名 <店铺名> <别名>", finish=True)
            return
        reference = rest[0]
        alias = " ".join(rest[1:])
        store = await QueueStoreORM.get_store_by_reference(db_session, group_scope, reference)
        if store is None:
            await _send_queue_store_not_found(user_id, reference)
            return
        store_name = store.name
        try:
            await QueueStoreORM.add_alias(db_session, store, alias)
        except ValueError as exc:
            await _send_message(user_id, str(exc), finish=True)
            return
        await _send_message(user_id, f"已为「{store_name}」添加别名「{alias.strip()}」", finish=True)
        return

    if action in {"hours", "营业时间", "时间"}:
        if len(rest) < 3:
            await _send_message(user_id, "用法：.排卡 营业时间 <店铺名> <开始> <结束>", finish=True)
            return
        reference = " ".join(rest[:-2]).strip()
        open_time = rest[-2]
        close_time = rest[-1]
        if parse_clock_minutes(open_time) is None or parse_clock_minutes(close_time) is None:
            await _send_message(user_id, "营业时间格式应为 HH:MM，例如 10:00 23:00", finish=True)
            return
        store = await QueueStoreORM.get_store_by_reference(db_session, group_scope, reference)
        if store is None:
            await _send_queue_store_not_found(user_id, reference)
            return
        store_name = store.name
        await QueueStoreORM.set_business_hours(db_session, store, open_time, close_time)
        await _send_message(user_id, f"已将「{store_name}」营业时间设置为 {open_time} - {close_time}", finish=True)
        return

    if action in {"machine", "machines", "机台"}:
        if len(rest) < 3:
            await _send_message(user_id, "用法：.排卡 机台 <店铺名> <类型> <数量>", finish=True)
            return
        reference = " ".join(rest[:-2]).strip()
        machine_type = rest[-2]
        try:
            count = int(rest[-1])
        except ValueError:
            await _send_message(user_id, "机台数量必须是非负整数", finish=True)
            return
        if count < 0:
            await _send_message(user_id, "机台数量必须是非负整数", finish=True)
            return
        store = await QueueStoreORM.get_store_by_reference(db_session, group_scope, reference)
        if store is None:
            await _send_queue_store_not_found(user_id, reference)
            return
        store_name = store.name
        updated = await QueueStoreORM.set_machine_count(db_session, store, machine_type, count)
        updated_text = "、".join(f"{machine.type}×{machine.count}" for machine in updated) if updated else "未设置"
        await _send_message(user_id, f"已更新「{store_name}」机台配置：{updated_text}", finish=True)
        return

    if action in {"info", "信息", "详情"}:
        reference = " ".join(rest).strip()
        if not reference:
            await _send_message(user_id, "用法：.排卡 信息 <店铺名>", finish=True)
            return
        store = await QueueStoreORM.get_store_by_reference(db_session, group_scope, reference)
        if store is None:
            await _send_queue_store_not_found(user_id, reference)
            return
        await _send_message(user_id, await _build_queue_info_message(db_session, store, now), finish=True)
        return

    if action in {"report", "报卡"}:
        if not rest:
            await _send_message(user_id, "用法：.排卡 报卡 <店铺名> <数量>", finish=True)
            return
        try:
            count = int(rest[-1])
        except ValueError:
            await _send_message(user_id, "报卡数量必须是非负整数", finish=True)
            return
        if count < 0:
            await _send_message(user_id, "报卡数量必须是非负整数", finish=True)
            return
        reference = " ".join(rest[:-1]).strip() or None
        store = await QueueStoreORM.resolve_store(db_session, group_scope, reference)
        if store is None:
            stores = await QueueStoreORM.get_stores_by_scope(db_session, group_scope)
            if reference is None:
                if not stores:
                    message = "本群还没有排卡店铺，请使用 `.排卡 添加 <店铺名>` 添加"
                else:
                    message = "本群有多个排卡店铺，请指定店铺名，或先使用 `.排卡 使用 <店铺名>` 设置默认店铺"
            else:
                message = f"本群没有名为「{reference}」的排卡店铺，请使用 `.排卡 列表` 查看"
            await _send_message(user_id, message, finish=True)
            return
        store_name = store.name
        new_count, diff = await _apply_queue_report(db_session, store, "set", count, user_id, now)
        logger.info(f"[{user_id}] 排卡报卡: {store_name} {new_count} 卡（{diff:+d}）")
        await _send_message(
            user_id, f"已更新「{store_name}」排卡：{new_count} 卡（{diff:+d}，来自 {user_id}）", finish=True
        )
        return

    if action in {"query", "查卡", "几卡"}:
        reference = " ".join(rest).strip() or None
        store = await _resolve_queue_store_or_reply(db_session, group_scope, reference, user_id)
        if store is None:
            return
        await _send_message(user_id, await _build_queue_query_message(db_session, store, now), finish=True)
        return

    if action in {"predict", "预测", "趋势"}:
        reference = " ".join(rest).strip() or None
        store = await _resolve_queue_store_or_reply(db_session, group_scope, reference, user_id)
        if store is None:
            return
        reports = await _get_queue_report_points(db_session, store, now)
        await _send_message(user_id, _build_queue_predict_message(store, reports, now), finish=True)
        return

    await _send_message(user_id, f"未知排卡操作「{tokens[0]}」。\n{_QUEUE_HELP_TEXT}", finish=True)


queue_keyword_trigger = on_message(priority=10, block=False)


@queue_keyword_trigger.handle()
async def handle_queue_keyword(
    event: Event,
    bot: Bot,
    db_session: async_scoped_session,
):
    request = parse_queue_keyword(event.get_plaintext())
    if request is None:
        return

    user_id = event.get_user_id()
    group_scope = _get_queue_group_scope(bot, event)
    if group_scope is None:
        await _send_message(user_id, "排卡功能仅支持在群聊中使用", finish=True)
        return

    now = datetime.now().astimezone()
    if isinstance(request, QueueQueryRequest):
        store = await QueueStoreORM.resolve_store(db_session, group_scope, request.reference)
        if store is None:
            if request.reference is None:
                stores = await QueueStoreORM.get_stores_by_scope(db_session, group_scope)
                if not stores:
                    await _send_message(
                        user_id,
                        "本群还没有排卡店铺，请使用 `.排卡 添加 <店铺名>` 添加",
                        finish=True,
                    )
                else:
                    await _send_message(
                        user_id,
                        "本群有多个排卡店铺，请发送 `<店铺别名>几卡`，" "或先使用 `.排卡 使用 <店铺名>` 设置默认店铺",
                        finish=True,
                    )
            return
        await _send_message(user_id, await _build_queue_query_message(db_session, store, now), finish=True)
        return

    if not isinstance(request, QueueReportRequest):
        return
    store = await QueueStoreORM.resolve_store(db_session, group_scope, request.reference)
    if store is None:
        return

    store_name = store.name
    new_count, diff = await _apply_queue_report(db_session, store, request.operation, request.count, user_id, now)
    logger.info(f"[{user_id}] 排卡报卡: {store_name} {new_count} 卡（{diff:+d}）")
    await _send_message(
        user_id, f"已更新「{store_name}」排卡：{new_count} 卡（{diff:+d}，来自 {user_id}）", finish=True
    )


@alconna_ticket.handle()
@catch_exception("发送倍票失败")
async def handle_ticket(
    event: Event,
    qr_code: Match[str] = AlconnaMatch("qr_code"),
):
    user_id = event.get_user_id()

    if not config.enable_arcade_provider:
        await _send_message(user_id, "机台源不可用，无法执行该操作", finish=True)
        return

    if not qr_code.available or not qr_code.result:
        await _send_message(user_id, "请提供二维码内容: .ticket <qr_code>", finish=True)
        return

    await run_extend_ticket_workflow(qr_code.result, user_id=user_id)

    await _send_message(user_id, "已成功发送了 6 倍票", finish=True)


@alconna_logout.handle()
@catch_exception(reply_prefix="强制登出失败")
async def handle_logout(
    event: Event,
    qr_code: Match[str] = AlconnaMatch("qr_code"),
):
    user_id = event.get_user_id()

    if not config.enable_arcade_provider:
        await _send_message(user_id, "机台源不可用，无法执行该操作", finish=True)
        return

    if not qr_code.available or not qr_code.result:
        await _send_message(user_id, "请提供二维码内容: .logout <qr_code>", finish=True)
        return

    await run_extent_force_logout(qr_code.result, user_id=user_id)
    await _send_message(user_id, "已尝试强制登出，请尝试重新登录", finish=True)


@alconna_unlock.handle()
@catch_exception()
async def handle_unlock(
    event: Event,
    qr_code: Match[str] = AlconnaMatch("qr_code"),
):
    user_id = event.get_user_id()

    if not config.enable_arcade_provider:
        await _send_message(user_id, "机台源不可用，无法执行该操作", finish=True)
        return

    if not qr_code.available or not qr_code.result:
        await _send_message(user_id, "请提供二维码内容: .unlock <qr_code>", finish=True)
        return

    await run_unlock_workflow(qr_code.result, user_id=user_id)
    await _send_message(user_id, "解锁成功！", finish=True)


_COLLECTIBLE_KIND_ZH = {
    "姓名框": 1,
    "称号": 2,
    "头像": 3,
    "歌": 5,
    "紫谱": 6,
    "白谱": 7,
    "搭档": 10,
    "背景板": 11,
    "功能票": 12,
}
_COLLECTIBLE_KIND_EN = {
    "PLATE": 1,
    "TITLE": 2,
    "ICON": 3,
    "MUSIC": 5,
    "MUSIC_MASTER": 6,
    "MUSIC_RE_MASTER": 7,
    "PARTNER": 10,
    "FRAME": 11,
    "TICKET": 12,
}


def _parse_collectible_kind(raw: str) -> int | None:
    text = raw.strip()
    if text.isdigit():
        kind = int(text)
        return kind if kind in set(_COLLECTIBLE_KIND_ZH.values()) else None
    if text in _COLLECTIBLE_KIND_ZH:
        return _COLLECTIBLE_KIND_ZH[text]
    return _COLLECTIBLE_KIND_EN.get(text.upper())


@alconna_give.handle()
@catch_exception()
async def handle_give(
    event: Event,
    kind: Match[str] = AlconnaMatch("kind"),
    item_id: Match[int] = AlconnaMatch("item_id"),
    qr_code: Match[str] = AlconnaMatch("qr_code"),
):
    user_id = event.get_user_id()

    if not config.enable_arcade_provider:
        await _send_message(user_id, "机台源不可用，无法执行该操作", finish=True)
        return

    if not qr_code.available or not qr_code.result:
        await _send_message(user_id, "请提供二维码内容: .give <类型> <物品ID> <qr_code>", finish=True)
        return

    kind_id = _parse_collectible_kind(kind.result) if kind.available else None
    if kind_id is None:
        available = "、".join(_COLLECTIBLE_KIND_ZH)
        await _send_message(user_id, f"不支持的类型，可用：{available}", finish=True)
        return

    if not item_id.available:
        await _send_message(user_id, "请提供物品 ID: .give <类型> <物品ID> <qr_code>", finish=True)
        return

    result = await run_give_collectible_workflow(qr_code.result, kind_id, item_id.result, user_id=user_id)
    message = str(result.get("message", "已处理"))
    await _send_message(user_id, f"{message}（itemKind {kind_id} / {item_id.result}）", finish=True)


@alconna_unbind.handle()
async def handle_unbind(
    event: Event,
    db_session: async_scoped_session,
    provider: Match[Literal["all", "lxns", "divingfish", "maimai"]] = AlconnaMatch("provider"),
):
    user_id = event.get_user_id()

    if not provider.available or provider.result not in ["all", "lxns", "divingfish", "maimai"]:
        await _send_message(user_id, "请输入有效的查分器名称: all, lxns, divingfish 或 maimai", finish=True)
        return

    provider_name = provider.result if provider.result != "all" else None

    try:
        await UserBindInfoORM.unset_user_bind_info(db_session, user_id, provider_name)
    except ValueError as e:
        await _send_message(user_id, str(e), finish=True)
        return

    await _send_message(user_id, f"已解绑查分器: {provider.result}", finish=True)


@alconna_source.handle()
async def handle_source(
    event: Event,
    db_session: async_scoped_session,
    provider: Match[str] = AlconnaMatch("provider"),
):
    user_id = event.get_user_id()

    if not provider.available or provider.result not in ["lxns", "divingfish"]:
        await _send_message(user_id, "请输入有效的查分器名称: lxns 或 divingfish", finish=True)
        return

    try:
        await UserBindInfoORM.set_default_provider(db_session, user_id, provider.result)  # type: ignore
    except ValueError as e:
        await _send_message(user_id, str(e), finish=True)
        return

    await _send_message(user_id, f"已将默认查分器设置为: {provider.result} ⭐", finish=True)


@alconna_mai.assign("runmap")
@catch_exception()
async def handle_mai_runmap(
    event: Event,
    map_query: Match[str] = AlconnaMatch("map_query"),
    qr_code: Match[str] = AlconnaMatch("qr_code"),
):
    user_id = event.get_user_id()

    if not config.enable_arcade_write:
        await _send_message(user_id, "机台写操作未开启", finish=True)
        return
    if not config.enable_arcade_provider:
        await _send_message(user_id, "机台源不可用，无法执行该操作", finish=True)
        return
    if not map_query.available or not map_query.result:
        await _send_message(user_id, "请提供地图: .mai runmap <地图ID|名称> <qr_code>", finish=True)
        return
    if not qr_code.available or not qr_code.result:
        await _send_message(user_id, "请提供二维码: .mai runmap <地图ID|名称> <qr_code>", finish=True)
        return

    await _send_message(user_id, "正在跑图，请稍候...")
    result = await run_map_workflow(qr_code.result, map_query.result, user_id=user_id)
    # action = "新增" if result.get("is_new") else "更新"
    distance = int(result["distance"] or 0) // 1000
    await _send_message(
        user_id,
        f"{result['map_name']} 跑图完成（里程 {distance:3,}、物品 {result['added_items']} 项、角色 {result['added_characters']} 个）\n",
        finish=True,
    )


@alconna_mai.assign("chart")
@catch_exception()
async def handle_mai_chart(
    event: Event,
    bot: Bot,
    music_id: Match[str] = AlconnaMatch("music_id"),
):
    user_id = event.get_user_id()
    if not music_id.available or not music_id.result:
        await _send_message(user_id, "请提供乐曲 ID: .mai chart <乐曲ID>", finish=True)
        return

    await _send_message(user_id, "正在获取谱面，请稍候...")
    archive, title, source = await build_chart_archive(music_id.result.strip())

    group_id = getattr(event, "group_id", None)
    if group_id is not None:
        await bot.call_api(
            "upload_group_file",
            group_id=group_id,
            file=str(archive),
            name=archive.name,
        )
        target = "群文件"
    else:
        await bot.call_api(
            "upload_private_file",
            user_id=user_id,
            file=str(archive),
            name=archive.name,
        )
        target = "私聊"
    await _send_message(
        user_id,
        f"✅ 谱面 {title} 已发送到{target}\n来源：{source}",
        finish=True,
    )


@alconna_b50.handle()
@alconna_mai.assign("b50")
@catch_exception()
async def handle_mai_b50(
    event: Event,
    db_session: async_scoped_session,
):
    user_id = event.get_user_id()
    provider = await auto_get_score_provider(user_id, db_session)
    await ensure_songs_cache(db_session)

    logger.info(f"[{user_id}] 获取玩家 Best50, 查分器名称: {provider.provider}")
    logger.debug(f"[{user_id}] 1/4 获得用户鉴权凭证...")
    params = await provider.resolve_params(db_session, user_id)

    logger.debug(f"[{user_id}] 2/4 发起 API 请求玩家信息...")
    query_start = perf_counter()
    player_info = await provider.fetch_player_info(params)

    logger.debug(f"[{user_id}] 3/4 发起 API 请求玩家 Best50...")
    player_b50 = await provider.fetch_player_b50(params)
    query_elapsed = perf_counter() - query_start
    player_b50 = await attach_play_counts(player_b50, db_session, user_id)

    logger.debug(f"[{user_id}] 4/4 渲染玩家数据...")
    draw_start = perf_counter()
    # 成分分析直接用这 50 张谱统计，不额外请求全量成绩；需要 B100 口径时用 .analysis
    analysis = get_player_strength(player_b50.standard + player_b50.dx) if is_song_tags_available() else None
    pic = await renderer.render_mai_player_best50(
        player_b50, player_info, provider=provider.provider, analysis=analysis
    )
    draw_elapsed = perf_counter() - draw_start

    await _send_message(
        user_id,
        _build_render_stats_text(provider.provider, query_elapsed, draw_elapsed),
        images=[pic],
        finish=True,
    )


@alconna_ap50.handle()
@alconna_mai.assign("ap50")
@catch_exception()
async def handle_mai_ap50(
    event: Event,
    db_session: async_scoped_session,
):
    user_id = event.get_user_id()
    provider = await auto_get_score_provider(user_id, db_session)
    songs_map = await ensure_songs_cache(db_session)

    logger.info(f"[{user_id}] 获取玩家 AP50, 查分器名称: {provider.provider}")
    logger.debug(f"[{user_id}] 1/4 获得用户鉴权凭证...")
    params = await provider.resolve_params(db_session, user_id, require_full_scores=True)

    logger.debug(f"[{user_id}] 2/4 发起 API 请求玩家信息...")
    query_start = perf_counter()
    player_info = await provider.fetch_player_info(params)

    logger.debug(f"[{user_id}] 3/4 发起 API 请求玩家 AP 50...")
    player_scores = await provider.fetch_player_scores(params)
    query_elapsed = perf_counter() - query_start
    player_ap50 = compute_ap50_from_scores(player_scores, songs_map)
    player_ap50 = await attach_play_counts(player_ap50, db_session, user_id)

    logger.debug(f"[{user_id}] 4/4 渲染玩家数据...")
    draw_start = perf_counter()
    pic = await renderer.render_mai_player_best50(player_ap50, player_info, provider=provider.provider)
    draw_elapsed = perf_counter() - draw_start

    await _send_message(
        user_id,
        _build_render_stats_text(provider.provider, query_elapsed, draw_elapsed),
        images=[pic],
        finish=True,
    )


@alconna_r50.handle()
@alconna_mai.assign("r50")
@catch_exception()
async def handle_mai_r50(
    event: Event, db_session: async_scoped_session, score_provider: LXNSScoreProvider = Depends(get_lxns_provider)
):
    user_id = event.get_user_id()

    logger.info(f"[{user_id}] 获取玩家 Recent 50, 查分器名称: {score_provider.provider}")
    logger.debug(f"[{user_id}] 1/4 尝试从数据库中获取玩家绑定信息...")

    user_bind_info = await UserBindInfoORM.get_user_bind_info(db_session, user_id)

    new_player_friend_code = None
    if user_bind_info is None and user_id.isdigit():
        logger.warning(f"[{user_id}] 未能获取玩家码，数据库中不存在绑定的玩家数据")
        logger.debug(f"[{user_id}] 1/4 尝试通过 QQ 请求玩家数据")
        try:
            player_info = await score_provider.fetch_player_info_by_qq(user_id)
            new_player_friend_code = player_info.friend_code
        except (ClientResponseError, PermissionError, LookupError) as e:
            logger.warning(f"[{user_id}] 无法通过 QQ 号请求玩家数据: {e}")

            await _send_message(
                user_id, "查询 Recent 50 的操作需要绑定落雪查分器喵，还请使用 /bind 指令进行绑定喵呜", finish=True
            )

            return

    friend_code = new_player_friend_code or user_bind_info.mai_friend_code  # type: ignore
    if not friend_code:
        logger.warning(f"[{user_id}] 无法获取好友码，无法继续查询。")
        await _send_message(user_id, "无法获取好友码，请确认已绑定或查分器可用。", finish=True)
        return
    logger.debug(f"[{user_id}] 2/4 发起 API 请求玩家信息...")
    params = score_provider.ParamsType(friend_code=friend_code)
    query_start = perf_counter()
    player_info = await score_provider.fetch_player_info(params)

    logger.debug(f"[{user_id}] 3/4 发起 API 请求玩家 Recent 50...")
    player_r50 = await score_provider.fetch_player_r50(friend_code)
    query_elapsed = perf_counter() - query_start
    player_r50 = await attach_play_counts(player_r50, db_session, user_id)

    logger.debug(f"[{user_id}] 4/4 渲染玩家数据...")
    draw_start = perf_counter()
    pic = await renderer.render_mai_player_scores(
        player_r50, player_info, title="RECENT 50", provider=score_provider.provider
    )
    draw_elapsed = perf_counter() - draw_start

    await _send_message(
        user_id,
        _build_render_stats_text(score_provider.provider, query_elapsed, draw_elapsed),
        images=[pic],
        finish=True,
    )


@alconna_pc50.handle()
@alconna_mai.assign("pc50")
@catch_exception()
async def handle_pc50(
    event: Event,
    db_session: async_scoped_session,
):
    user_id = event.get_user_id()

    if not config.enable_arcade_provider:
        await _send_message(user_id, "管理员未启用pc数查询喵呜", finish=True)

    provider = await auto_get_score_provider(user_id, db_session)
    songs_map = await ensure_songs_cache(db_session)

    logger.info(f"[{user_id}] 获取玩家 PC50, 查分器名称: {provider.provider}")
    logger.debug(f"[{user_id}] 1/4 获得用户鉴权凭证...")
    params = await provider.resolve_params(db_session, user_id, require_full_scores=True)

    logger.debug(f"[{user_id}] 2/4 发起 API 请求玩家信息...")
    query_start = perf_counter()
    player_info = await provider.fetch_player_info(params)

    logger.debug(f"[{user_id}] 3/4 发起 API 请求玩家所有成绩...")
    player_scores = await provider.fetch_player_scores(params)
    query_elapsed = perf_counter() - query_start
    player_scores = await attach_play_counts(player_scores, db_session, user_id)
    player_pc50 = compute_pc50_from_scores(player_scores, songs_map)

    logger.debug(f"[{user_id}] 4/4 渲染玩家数据...")
    draw_start = perf_counter()
    pic = await renderer.render_mai_player_best50(player_pc50, player_info, provider=provider.provider)
    draw_elapsed = perf_counter() - draw_start

    await _send_message(
        user_id,
        _build_render_stats_text(provider.provider, query_elapsed, draw_elapsed),
        images=[pic],
        finish=True,
    )


@alconna_n50.handle()
@alconna_mai.assign("n50")
@catch_exception()
async def handle_n50(
    event: Event,
    db_session: async_scoped_session,
):
    user_id = event.get_user_id()
    provider = await auto_get_score_provider(user_id, db_session)
    await ensure_songs_cache(db_session)

    logger.info(f"[{user_id}] 获取玩家 N50, 查分器名称: {provider.provider}")
    logger.debug(f"[{user_id}] 1/5 获得用户鉴权凭证...")
    params = await provider.resolve_params(db_session, user_id, require_full_scores=True)

    logger.debug(f"[{user_id}] 2/5 发起 API 请求玩家信息...")
    query_start = perf_counter()
    player_info = await provider.fetch_player_info(params)

    logger.debug(f"[{user_id}] 3/5 发起 API 请求玩家所有成绩")
    player_scores = await provider.fetch_player_scores(params)
    query_elapsed = perf_counter() - query_start
    player_scores = await attach_play_counts(player_scores, db_session, user_id)

    logger.debug(f"[{user_id}] 4/5 计算 N50...")
    player_n50 = get_players_n50(player_scores)
    player_info.rating = player_n50.rating

    logger.debug(f"[{user_id}] 5/5 渲染玩家数据...")
    draw_start = perf_counter()
    pic = await renderer.render_mai_player_best50(
        player_n50, player_info, calc_song_level_value=False, provider=provider.provider
    )
    draw_elapsed = perf_counter() - draw_start

    await _send_message(
        user_id,
        _build_render_stats_text(provider.provider, query_elapsed, draw_elapsed),
        images=[pic],
        finish=True,
    )


def _infer_mai_song_type(song: MaiSong, raw_query: str) -> SongType:
    if (raw_query.isdigit() and int(raw_query) >= 100000) or (
        song.difficulties.utage and not song.difficulties.dx and not song.difficulties.standard
    ):
        return SongType.UTAGE
    if raw_query.isdigit():
        return SongType.DX if (int(raw_query) > 10000 or not song.difficulties.standard) else SongType.STANDARD
    return SongType.DX if song.difficulties.dx else SongType.STANDARD


@alconna_minfo.handle()
@alconna_mai.assign("minfo")
@catch_exception()
async def handle_minfo(
    event: Event,
    db_session: async_scoped_session,
    name: Match[UniMessage] = AlconnaMatch("name"),
):
    user_id = event.get_user_id()

    if not name.available:
        await _send_message(user_id, "请输入有效的乐曲ID/名称/别名！", finish=True)

    raw_query = name.result.extract_plain_text().strip()
    logger.info(f"[{user_id}] 查询乐曲信息, 查询内容: {raw_query}")

    query_start = perf_counter()
    try:
        song = await get_maisong_by_id_or_alias(db_session, raw_query)
    except ValueError as e:
        await _send_message(user_id, str(e), finish=True)
        return

    aliases = await MaiSongAliasORM.get_aliases(db_session, song.id)
    song_type = _infer_mai_song_type(song, raw_query)
    scores: Optional[list] = None
    source_name = "本地曲库"
    provider_key: Optional[str] = None

    try:
        provider = await auto_get_score_provider(user_id, db_session)
        params = await provider.resolve_params(db_session, user_id)
        fetched = await provider.fetch_player_song_scores(params, song.id, song_type)
        if not fetched and not raw_query.isdigit() and song_type == SongType.DX and song.difficulties.standard:
            std_fetched = await provider.fetch_player_song_scores(params, song.id, SongType.STANDARD)
            if std_fetched:
                song_type = SongType.STANDARD
                fetched = std_fetched
        if fetched:
            scores = await attach_play_counts(fetched, db_session, user_id)
            provider_key = provider.provider
            source_name = provider.provider
    except PlayerNotBoundError:
        pass
    except Exception as exc:
        logger.debug(f"[{user_id}] minfo 附带单曲成绩查询跳过: {exc}")

    query_elapsed = perf_counter() - query_start

    draw_start = perf_counter()
    pic = await renderer.render_mai_player_song_info(
        song,
        scores,
        song_type=song_type.value,  # type: ignore[arg-type]
        aliases=aliases,
        provider=provider_key,
    )
    draw_elapsed = perf_counter() - draw_start

    await _send_message(
        user_id,
        _build_render_stats_text(source_name, query_elapsed, draw_elapsed),
        images=[pic],
        finish=True,
    )


@alconna_random.handle()
@alconna_mai.assign("random")
@catch_exception()
async def handle_random(
    event: Event,
    db_session: async_scoped_session,
    filters: Match[UniMessage] = AlconnaMatch("filters"),
):
    user_id = event.get_user_id()

    raw_filters = filters.result.extract_plain_text().strip() if filters.available else ""
    tokens = [tok for tok in raw_filters.split() if tok]

    if len(tokens) > 2:
        await _send_message(user_id, "参数过多，最多填写难度与等级/定数两个条件哦~", finish=True)
        return

    diff_value = None
    diff_name = None
    level_value = None
    level_const = None
    invalid_tokens: list[str] = []

    for tok in tokens:
        up_tok = tok.upper()
        up_tok = "REMASTER" if up_tok == "RE:MASTER" else up_tok
        if up_tok in _DIFFICULTY_VALUE_MAP:
            if diff_value is not None:
                invalid_tokens.append(tok)
                continue
            diff_value = _DIFFICULTY_VALUE_MAP[up_tok]
            diff_name = up_tok
            continue

        if re.fullmatch(r"\d+\+?", tok):
            if level_value is not None:
                invalid_tokens.append(tok)
                continue
            level_value = tok
            continue

        if "." in tok and re.fullmatch(r"\d+(?:\.\d+)?", tok):
            if level_const is not None:
                invalid_tokens.append(tok)
                continue
            try:
                level_const = float(tok)
            except ValueError:
                invalid_tokens.append(tok)
            continue

        invalid_tokens.append(tok)

    if invalid_tokens:
        await _send_message(
            user_id,
            f"以下参数无法识别: {' '.join(invalid_tokens)}，请使用难度(BASIC~RE:MASTER)、等级(如12+)或定数(如12.7)重试~",
            finish=True,
        )
        return

    logger.info(f"[{user_id}] 随机抽取乐曲, 条件 diff={diff_name}, level={level_value}, const={level_const}")

    song_ids = await MaiSongORM.get_all_song_ids(db_session)
    songs = await MaiSongORM.get_songs_info_by_ids(db_session, list(song_ids))

    def match_song(song: MaiSong) -> bool:
        candidates = list(song.difficulties.standard) + list(song.difficulties.dx)
        for d in candidates:
            if diff_value is not None and d.difficulty != diff_value:
                continue
            if level_value and d.level != level_value:
                continue
            if level_const is not None and abs(d.level_value - level_const) > 1e-6:
                continue
            return True
        return False

    filtered_songs = [s for s in songs if match_song(s)]

    if not filtered_songs:
        await _send_message(user_id, "未找到符合条件的乐曲喵，试试放宽条件再来一次吧~", finish=True)
        return

    song = random.choice(filtered_songs)
    await renderer._ensure_cover(song.id)
    message, images = _build_maisong_info_message(song)

    await _send_message(user_id, message, images, finish=True)


@alconna_alias.assign("update")
async def handle_alias_update(
    event: Event,
    db_session: async_scoped_session,
):
    user_id = event.get_user_id()
    nb_config = get_driver().config

    if user_id not in nb_config.superusers:
        await _send_message(event.get_user_id(), "更新乐曲别名需要管理员权限哦", finish=True)

    logger.info(f"[{user_id}] 更新乐曲别名列表")

    await update_song_alias_list(db_session)

    logger.info(f"[{user_id}] 乐曲别名列表更新完成")

    await _send_message(user_id, "乐曲别名列表已更新完成 ⭐", finish=True)


@alconna_alias.assign("add")
async def handle_alias_add(
    event: Event,
    db_session: async_scoped_session,
    name: Match[str] = AlconnaMatch("alias"),
    song_id: Match[int] = AlconnaMatch("song_id"),
):
    user_id = event.get_user_id()

    if config.add_alias_need_admin:
        nb_config = get_driver().config

        if user_id not in nb_config.superusers:
            await _send_message(event.get_user_id(), "更新乐曲别名需要管理员权限哦", finish=True)

    logger.info(f"[{user_id}] 添加乐曲别名, 乐曲ID: {song_id.result}, 别名: {name.result}")

    await MaiSongAliasORM.add_custom_alias(db_session, song_id.result, name.result)

    await _send_message(user_id, f"已为乐曲 ID {song_id.result} 添加别名: {name.result} ⭐", finish=True)


@alconna_alias.assign("query")
async def handle_alias_query(
    event: Event,
    db_session: async_scoped_session,
    name: Match[UniMessage] = AlconnaMatch("name"),
):
    user_id = event.get_user_id()

    if not name.available:
        await _send_message(user_id, "请输入有效的乐曲ID/名称/别名！", finish=True)

    raw_query = name.result.extract_plain_text()

    logger.info(f"[{user_id}] 查询乐曲别名, 查询内容: {raw_query}")

    logger.debug(f"[{user_id}] 1/4 通过乐曲ID/别名查询乐曲信息...")
    try:
        song = await get_maisong_by_id_or_alias(db_session, raw_query)
    except ValueError as e:
        await _send_message(user_id, str(e), finish=True)
        return

    logger.debug(f"[{user_id}] 2/4 获取乐曲别名列表...")
    aliases = await MaiSongAliasORM.get_aliases(db_session, song.id)

    logger.debug(f"[{user_id}] 3/4 构建乐曲别名模板...")

    if not aliases:
        await _send_message(user_id, f"乐曲 ID {song.id} ('{song.title}') 暂无别名记录！", finish=True)
        return

    alias_list_content = ", ".join(aliases)
    await _send_message(
        user_id, f"乐曲 ID {song.id} ('{song.title}') 的别名列表如下：\n{alias_list_content}", finish=True
    )


@alconna_alias.assign("help")
async def handle_alias_help(event: Event):
    user_id = event.get_user_id()

    help_text = (
        "乐曲别名管理帮助:\n"
        ".alias add <乐曲ID> <别名> 添加乐曲别名\n"
        ".alias update 更新本地乐曲别名列表\n"
        ".alias query <id|别名> 查询该歌曲有什么别名\n"
    )

    await _send_message(user_id, help_text, finish=True)


@alconna_alias.assign("$main")
async def handle_alias_main(event: Event):
    return await handle_alias_help(event)


@alconna_score.handle()
@alconna_mai.assign("score")
@catch_exception()
async def handle_score(
    event: Event,
    db_session: async_scoped_session,
    name: Match[UniMessage] = AlconnaMatch("name"),
):
    user_id = event.get_user_id()

    if not name.available:
        await _send_message(user_id, "请输入有效的乐曲ID/名称/别名！", finish=True)

    raw_query = name.result.extract_plain_text().strip()
    logger.info(f"[{user_id}] 查询单曲游玩情况, 查询内容: {raw_query}")

    query_start = perf_counter()
    logger.debug(f"[{user_id}] 1/5 通过乐曲ID/别名查询乐曲信息...")
    try:
        song = await get_maisong_by_id_or_alias(db_session, raw_query)
    except ValueError as e:
        await _send_message(user_id, str(e), finish=True)
        return

    aliases = await MaiSongAliasORM.get_aliases(db_session, song.id)
    song_type = _infer_mai_song_type(song, raw_query)
    logger.debug(f"[{user_id}] 2/5 推断为 {song_type.value} 铺面")

    logger.debug(f"[{user_id}] 3/5 获得用户鉴权凭证...")
    provider = await auto_get_score_provider(user_id, db_session)
    params = await provider.resolve_params(db_session, user_id)

    logger.debug(f"[{user_id}] 4/5 发起 API 请求玩家信息...")
    scores = await provider.fetch_player_song_scores(params, song.id, song_type)
    if not scores and not raw_query.isdigit() and song_type == SongType.DX and song.difficulties.standard:
        std_scores = await provider.fetch_player_song_scores(params, song.id, SongType.STANDARD)
        if std_scores:
            song_type = SongType.STANDARD
            scores = std_scores
    scores = await attach_play_counts(scores, db_session, user_id)
    query_elapsed = perf_counter() - query_start

    logger.debug(f"[{user_id}] 5/5 渲染玩家数据...")
    draw_start = perf_counter()
    pic = await renderer.render_mai_player_song_info(
        song,
        scores,
        song_type=song_type.value,  # type: ignore[arg-type]
        aliases=aliases,
        provider=provider.provider,
    )
    draw_elapsed = perf_counter() - draw_start

    await _send_message(
        user_id,
        _build_render_stats_text(provider.provider, query_elapsed, draw_elapsed),
        images=[pic],
        finish=True,
    )


@alconna_scorelist.handle()
@alconna_mai.assign("scorelist")
@catch_exception()
async def handle_scorelist(
    event: Event,
    db_session: async_scoped_session,
    arg: Match[UniMessage] = AlconnaMatch("arg"),
):
    user_id = event.get_user_id()

    if not arg.available or not arg.result:
        await _send_message(
            user_id,
            ".scorelist 使用帮助\n"
            ".scorelist <level> 获取指定等级的成绩列表\n"
            ".scorelist <level_value> 获取指定等级（定数）的成绩列表\n"
            ".scorelist ach<float> 获取指定达成率的成绩列表\n"
            ".scorelist <diff> 获取指定铺面难度的成绩列表\n"
            ".scorelist <条件> [page] 获取指定页（每页 50 条）\n"
            "eg.\n"
            ".scorelist 12+\n"
            ".scorelist 12.7\n"
            ".scorelist ach100.8\n"
            ".scorelist expert\n"
            ".scorelist ach100.8 2",
            finish=True,
        )

    raw_input = arg.result.extract_plain_text().strip()
    query_parts = raw_input.split()

    if not query_parts:
        await _send_message(user_id, "命令格式错误，请检查后重新输入！", finish=True)
        return

    raw_query = query_parts[0]
    page = 1
    if len(query_parts) >= 2:
        if not query_parts[1].isdigit() or int(query_parts[1]) <= 0:
            await _send_message(user_id, "页码必须是大于 0 的整数", finish=True)
            return
        page = int(query_parts[1])

    if len(query_parts) > 2:
        await _send_message(user_id, "命令格式错误，请检查后重新输入！", finish=True)
        return

    logger.info(f"[{user_id}] 查询指定条件的成绩列表, 查询内容: {raw_query}")
    level: Optional[str] = None
    level_value: Optional[float] = None
    ach: Optional[float] = None
    diff: Optional[str] = None
    if raw_query.isdigit() or (raw_query.endswith("+") and raw_query[:-1].isdigit()):
        level = raw_query
        title = f"{level} 成绩列表"
    elif is_float(raw_query):
        level_value = float(raw_query)
        title = f"{level_value} 成绩列表"
    elif raw_query.startswith("ach") and is_float(raw_query[3:]):
        ach = float(raw_query[3:])
        title = f"达成率 {ach} 成绩列表"
    elif raw_query.upper() in ["BASIC", "ADVANCED", "EXPERT", "MASTER", "REMASTER", "RE:MASTER"]:
        diff = raw_query.upper()
        diff = "REMASTER" if diff == "RE:MASTER" else diff
        title = f"铺面等级 {diff} 成绩列表"
    else:
        await _send_message(user_id, "命令格式错误，请检查后重新输入！", finish=True)
        return

    logger.debug(f"[{user_id}] 1/4 获得用户鉴权凭证...")
    provider = await auto_get_score_provider(user_id, db_session)
    songs_map = await ensure_songs_cache(db_session)
    params = await provider.resolve_params(db_session, user_id, require_full_scores=True)

    logger.debug(f"[{user_id}] 2/4 发起 API 请求玩家信息...")
    query_start = perf_counter()
    player_info = await provider.fetch_player_info(params)

    logger.debug(f"[{user_id}] 3/4 发起 API 请求玩家全部成绩...")
    all_scores = await provider.fetch_player_scores(params)
    query_elapsed = perf_counter() - query_start
    scores = filter_scores(
        all_scores,
        songs_map,
        level=level,
        level_value=level_value,
        ach=ach,
        diff=diff,  # type: ignore
    )
    scores = await attach_play_counts(scores, db_session, user_id)

    if not scores:
        await _send_message(user_id, "呜呜，未找到符合条件的游玩记录喵", finish=True)
        return

    page_size = 50
    total_pages = (len(scores) + page_size - 1) // page_size
    start = (page - 1) * page_size
    end = start + page_size
    page_scores = scores[start:end]

    if not page_scores:
        await _send_message(
            user_id, f"页码超出范围，当前共 {total_pages} 页，请输入 1~{total_pages} 之间的页码", finish=True
        )
        return

    title = f"{title} - 第 {page}/{total_pages} 页"

    logger.debug(f"[{user_id}] 4/4 渲染玩家数据...")
    draw_start = perf_counter()
    pic = await renderer.render_mai_player_scores(page_scores, player_info, title, provider=provider.provider)
    draw_elapsed = perf_counter() - draw_start

    await _send_message(
        user_id,
        _build_render_stats_text(provider.provider, query_elapsed, draw_elapsed),
        images=[pic],
        finish=True,
    )


@alconna_mai.assign("help")
async def handle_mai_help(event: Event):
    user_id = event.get_user_id()

    msg = (
        "--- 舞萌 DX 子指令菜单 ---\n"
        ".mai help 获取舞萌指令列表"
        ".mai b50 获取玩家 Best 50\n"
        ".mai ap50 获取玩家 ALL PERFECT 50\n"
        ".mai r50 获取玩家 Recent 50 (需绑定落雪查分器)\n"
        ".mai n50 获取玩家拟合系数 Top-50\n"
        f".mai pc50 生成玩家游玩次数 Top50 （{'当前不可用' if not config.enable_arcade_provider else '需通过 `.import` 导入游戏成绩'})\n"
        ".mai chart <乐曲ID> 下载谱面并打包为 adx\n"
        ".mai minfo <乐曲ID/别名> 获取乐曲信息\n"
        ".mai score <乐曲ID/别名> 获取单曲游玩情况\n"
        ".mai scorelist <level|ach|diff> [页码] 获取指定条件的成绩列表\n"
        ".mai random 随机获取一首乐曲（可选难度、等级、定数）\n"
    )

    await _send_message(user_id, msg, finish=True)


@alconna_mai.assign("$main")
async def handle_unified_mai_main(event: Event):
    await handle_mai_help(event)


@alconna_plate_process.handle()
@catch_exception()
async def handle_plate_process(
    event: Event,
    db_session: async_scoped_session,
):
    user_id = event.get_user_id()

    raw_text = event.get_plaintext().strip()
    for p in COMMAND_PREFIXES:
        if raw_text.startswith(p):
            raw_text = raw_text[len(p) :]
            break

    m = re.match(r"^(.+)进度\s?(.+)?$", raw_text)
    if not m or len(m.group(1)) < 2:
        await _send_message(user_id, "命令解析失败，请检查输入格式", finish=True)
        return

    plate_name = m.group(1)
    extra_text = m.group(2) or ""
    use_difficult = "难" in extra_text

    if plate_name == "真将":
        await _send_message(user_id, "真系没有真将哦", finish=True)
        return

    logger.info(f"[{user_id}] 查询牌子进度: {plate_name} {'难' if use_difficult else ''}")

    logger.debug(f"[{user_id}] 1/2 获得用户鉴权凭证...")
    provider = await auto_get_score_provider(user_id, db_session)
    songs_map = await ensure_songs_cache(db_session)
    params = await provider.resolve_params(db_session, user_id, require_full_scores=True)

    logger.debug(f"[{user_id}] 2/2 查询牌子进度...")
    scores = await provider.fetch_player_scores(params)
    try:
        plate_data = get_plate_process_data(list(songs_map.values()), scores, plate_name)
    except InvalidPlateError as exc:
        await _send_message(user_id, str(exc), finish=True)
        return

    diff_names = ["Basic", "Advanced", "Expert", "Master", "Re:MASTER"]
    counts_by_diff = plate_data.counts_by_diff
    unfinished_items = [
        (
            item.song_title,
            item.difficulty,
            item.level_value,
            "DX" if item.song_type == SongType.DX else "SD",
        )
        for item in plate_data.remained
    ]

    if use_difficult:
        unfinished_items = [item for item in unfinished_items if item[2] > 13.6]

    unfinished_items.sort(key=lambda x: x[2], reverse=True)

    total_count = plate_data.total_count
    cleared_count = plate_data.cleared_count
    total_left = len(unfinished_items) if use_difficult else (total_count - cleared_count)
    if total_count == 0:
        percentage = "0.00%"
    elif total_left > 0:
        percentage = f"{cleared_count / total_count * 100:.2f}%"
    else:
        percentage = "已完成"

    text = (
        f"{plate_name}进度 - {percentage}\n"
        f"铺面总数: {total_count}\n"
        f"剩余进度: 绿铺：{counts_by_diff[0]}首; 黄铺: {counts_by_diff[1]}首; "
        f"红铺: {counts_by_diff[2]}首; 紫铺: {counts_by_diff[3]}首; 白铺: {counts_by_diff[4]}首\n"
        f"预计剩余时间: {total_left * 2 / 60:.1f} 小时（单刷预计 {(total_left + 2) // 3}pc; 拼机预计 {(total_left + 3) // 4}pc）\n"
        f"未完成铺面列表：\n"
    )

    for title, diff_idx, level_value, song_type in unfinished_items[:10]:
        text += f"[{diff_names[diff_idx]} {level_value}] {title}[{song_type}]\n"

    await _send_message(user_id, text.strip(), finish=True)


@alconna_level_process.handle()
@catch_exception()
async def handle_level_process(
    event: Event,
    db_session: async_scoped_session,
):
    user_id = event.get_user_id()

    raw_text = event.get_plaintext().strip()
    for p in COMMAND_PREFIXES:
        if raw_text.startswith(p):
            raw_text = raw_text[len(p) :]
            break

    m = re.match(
        r"^([0-9]+\+?)\s?([abcdsfxp\+A-Za-z]+|[\u4e00-\u9fa5]+)\s?([\u4e00-\u9fa5]+)?进度\s?([0-9]+)?\s?(.+)?$",
        raw_text,
    )
    if not m:
        await _send_message(user_id, "命令解析失败，请检查输入格式", finish=True)
        return

    raw_level = m.group(1)
    raw_plan = m.group(2)

    plan_map = {"极": "FC", "極": "FC", "神": "AP", "将": "SSS"}
    raw_plan = plan_map.get(raw_plan, raw_plan)

    logger.info(f"[{user_id}] 查询等级进度: {raw_level} {raw_plan}")

    logger.debug(f"[{user_id}] 1/3 获得用户鉴权凭证...")
    provider = await auto_get_score_provider(user_id, db_session)
    songs_map = await ensure_songs_cache(db_session)
    params = await provider.resolve_params(db_session, user_id, require_full_scores=True)
    songs = list(songs_map.values())

    logger.debug(f"[{user_id}] 2/3 发起 API 请求玩家所有成绩")
    scores = await provider.fetch_player_scores(params)
    try:
        data = get_level_process_data(songs, scores, raw_level, raw_plan)
    except ProcessDataError as e:
        await _send_message(user_id, str(e), finish=True)
        return

    diff_names = ["Basic", "Advanced", "Expert", "Master", "Re:MASTER"]

    total_left = data.counts["unfinished"] + data.counts["not_played"]
    total_count = data.counts["total"]
    percentage = f"{data.counts['completed'] / total_count * 100:.2f}%" if total_left > 0 else "已完成"

    unfinished_items = []
    counts_by_diff = [0, 0, 0, 0, 0]

    for song, _, diff_idx in data.unfinished:
        counts_by_diff[diff_idx] += 1
        level_val = 0.0
        is_dx = False
        for d in song.difficulties.standard:
            if d.difficulty == diff_idx and d.level == raw_level:
                level_val = d.level_value
        for d in song.difficulties.dx:
            if d.difficulty == diff_idx and d.level == raw_level:
                level_val = d.level_value
                is_dx = True
        unfinished_items.append((song, diff_idx, level_val, is_dx))

    for song, diff_idx in data.not_played:
        counts_by_diff[diff_idx] += 1
        level_val = 0.0
        is_dx = False
        for d in song.difficulties.standard:
            if d.difficulty == diff_idx and d.level == raw_level:
                level_val = d.level_value
        for d in song.difficulties.dx:
            if d.difficulty == diff_idx and d.level == raw_level:
                level_val = d.level_value
                is_dx = True
        unfinished_items.append((song, diff_idx, level_val, is_dx))

    unfinished_items.sort(key=lambda x: x[2], reverse=True)

    text = (
        f"{raw_level}{raw_plan}进度 - {percentage}\n"
        f"铺面总数: {total_count}\n"
        f"剩余进度: 绿铺: {counts_by_diff[0]}首; 黄铺: {counts_by_diff[1]}首; "
        f"红铺: {counts_by_diff[2]}首; 紫铺: {counts_by_diff[3]}首; 白铺: {counts_by_diff[4]}首\n"
        f"预计剩余时间: {total_left * 2 / 60:.1f} 小时（单刷预计 {(total_left + 2) // 3}pc; 拼机预计 {(total_left + 3) // 4}pc）\n"
        f"未完成铺面列表: \n"
    )

    for song, diff_idx, level_val, is_dx in unfinished_items[:10]:
        song_type = "DX" if is_dx else "SD"
        text += f"[{diff_names[diff_idx]} {level_val}] {song.title}[{song_type}]\n"

    await _send_message(user_id, text.strip(), finish=True)


@alconna_update.assign("songs")
@catch_exception()
async def handle_update_songs(
    event: Event,
    db_session: async_scoped_session,
):
    user_id = event.get_user_id()
    nb_config = get_driver().config

    if user_id not in nb_config.superusers:
        await _send_message(event.get_user_id(), "更新乐曲信息需要管理员权限哦", finish=True)

    logger.info(f"[{user_id}] 更新乐曲信息数据库")

    mai_updated_count = await update_maimai_song_database(db_session)
    chu_updated_count = await update_chu_song_database(db_session)
    updated_count = mai_updated_count + chu_updated_count

    msg = f"乐曲信息数据库已更新完成，共更新 {updated_count}(Maimai: {mai_updated_count}, Chunithm: {chu_updated_count}) 首乐曲 ⭐"

    logger.info(f"[{user_id}] {msg}")

    await _send_message(user_id, msg, finish=True)


@alconna_update.assign("alias")
async def handle_update_aliases(
    event: Event,
    db_session: async_scoped_session,
):
    await handle_alias_update(event, db_session)


@alconna_update.assign("chart")
@catch_exception()
async def handle_update_chart(event: Event):
    if event.get_user_id() not in get_driver().config.superusers:
        await _send_message(event.get_user_id(), "更新拟合定数需要管理员权限哦", finish=True)

    await update_local_chart_file()

    await _send_message(event.get_user_id(), "music_chart.json 文件已更新完成⭐", finish=True)


@alconna_update.assign("tags")
@catch_exception()
async def handle_update_tags(event: Event):
    if event.get_user_id() not in get_driver().config.superusers:
        await _send_message(event.get_user_id(), "更新谱面标签需要管理员权限哦", finish=True)

    count = await update_local_tags_file()

    await _send_message(
        event.get_user_id(), f"combined_tags.json 文件已更新完成（共 {count} 条谱面标签关联）⭐", finish=True
    )


@alconna_update.assign("$main")
@catch_exception()
async def handle_update_main(event: Event, db_session: async_scoped_session):
    user_id = event.get_user_id()
    nb_config = get_driver().config

    if user_id not in nb_config.superusers:
        await _send_message(event.get_user_id(), "更新乐曲信息需要管理员权限哦", finish=True)

    logger.info(f"[{event.get_user_id()}] 未提供 update 参数，默认执行全量更新")

    logger.debug(f"[{event.get_user_id()}] 1/4 更新 music_chart.json 文件")
    await update_local_chart_file()
    logger.debug(f"[{event.get_user_id()}] 2/4 更新乐曲数据库")
    mai_updated_count = await update_maimai_song_database(db_session)
    chu_updated_count = await update_chu_song_database(db_session)
    updated_count = mai_updated_count + chu_updated_count
    logger.debug(f"[{event.get_user_id()}] 3/4 更新数据库中的乐曲别名列表")
    await update_song_alias_list(db_session)
    logger.debug(f"[{event.get_user_id()}] 4/4 更新谱面标签 combined_tags.json 文件")
    tags_note = ""
    try:
        tags_count = await update_local_tags_file()
        tags_note = f"，谱面标签 {tags_count} 条"
    except Exception as exc:
        logger.warning(f"[{event.get_user_id()}] 更新谱面标签失败，跳过: {exc}")

    logger.info(f"[{event.get_user_id()}] 全量更新完成，共更新 {updated_count} 首乐曲{tags_note}")

    await _send_message(
        event.get_user_id(), f"全量更新已完成，共更新 {updated_count} 首乐曲{tags_note} ⭐", finish=True
    )


@alconna_fortune.handle()
async def handle_fortune(
    event: Event,
):
    user_id = event.get_user_id()

    logger.info(f"[{user_id}] 获取今日舞萌运势")

    fortune_message = await generate_today_fortune(user_id)

    await _send_message(
        user_id,
        fortune_message.extract_plain_text(),
        images=[Path(image.path).read_bytes() for image in fortune_message[UniImage] if image.path],
        finish=True,
    )


@alconna_analysis.handle()
@catch_exception()
async def handle_analysis(
    db_session: async_scoped_session,
    event: Event,
):
    user_id = event.get_user_id()

    if not is_song_tags_available():
        await _send_message(user_id, "管理员未配置乐曲标签，可使用 `.update tags` 拉取喵", finish=True)
        return

    provider = await auto_get_score_provider(user_id, db_session)
    await ensure_songs_cache(db_session)

    logger.info(f"[{user_id}] 获取玩家底力表, 查分器名称: {provider.provider}")
    logger.debug(f"[{user_id}] 1/4 获得用户鉴权凭证...")
    params = await provider.resolve_params(db_session, user_id, require_full_scores=True)

    logger.debug(f"[{user_id}] 2/4 发起 API 请求玩家信息与所有成绩")
    query_start = perf_counter()
    player_info = await provider.fetch_player_info(params)
    player_scores = await provider.fetch_player_scores(params)
    query_elapsed = perf_counter() - query_start

    logger.debug(f"[{user_id}] 3/4 计算玩家成分")
    player_scores.sort(key=lambda x: x.dx_rating, reverse=True)
    top_scores = player_scores[:100]
    player_strength = get_player_strength(top_scores)

    logger.debug(f"[{user_id}] 4/4 渲染玩家数据...")
    draw_start = perf_counter()
    pic = await renderer.render_mai_analysis(player_info, player_strength, top_scores, provider=provider.provider)
    draw_elapsed = perf_counter() - draw_start

    await _send_message(
        user_id,
        _build_render_stats_text(provider.provider, query_elapsed, draw_elapsed),
        images=[pic],
        finish=True,
    )


@alconna_trend.handle()
@catch_exception()
async def handle_trend(
    db_session: async_scoped_session,
    event: Event,
    score_provider: LXNSScoreProvider = Depends(get_lxns_provider),
    time_range: Match[str] = AlconnaMatch("time_range"),
    raw_render_mode: Match[str] = AlconnaMatch("render_mode"),
):
    user_id = event.get_user_id()
    raw_time_range = time_range.result.strip() if time_range.available else ""
    render_mode = raw_render_mode.result.strip() if raw_render_mode.available else "simple"

    range_days: int | None = None
    range_desc: str | None = None

    if raw_time_range:
        parsed_days, parsed_range_desc = _parse_trend_time_window(raw_time_range)
        if parsed_days is not None:
            range_days = parsed_days
            range_desc = parsed_range_desc
        else:
            await _send_message(
                user_id,
                "时间范围参数格式错误，请使用如 `.trend 7天` 或 `.trend 1个月`（不支持 `1 个月` 这种带空格写法）",
                finish=True,
            )
            return

    if render_mode not in ["simple", "detailed"]:
        await _send_message(user_id, "渲染模式参数格式错误，请使用 `simple` 或 `detailed`", finish=True)
        return

    logger.info(
        f"[{user_id}] 获取玩家 Rating 趋势, 查分器类型: {type(score_provider)}, 时间范围={range_desc}, 渲染模式={render_mode}"
    )
    logger.debug(f"[{user_id}] 1/4 获得用户鉴权凭证...")

    user_bind_info = await UserBindInfoORM.get_user_bind_info(db_session, user_id)

    new_player_friend_code = None
    if user_bind_info is None and user_id.isdigit():
        logger.warning(f"[{user_id}] 未能获取玩家码，数据库中不存在绑定的玩家数据")
        logger.debug(f"[{user_id}] 1/4 尝试通过 QQ 请求玩家数据")
        try:
            player_info = await score_provider.fetch_player_info_by_qq(user_id)
            new_player_friend_code = player_info.friend_code
        except (ClientResponseError, PermissionError, LookupError) as e:
            logger.warning(f"[{user_id}] 无法通过 QQ 号请求玩家数据: {e}")

            await _send_message(
                user_id, "查询 Rating 趋势的操作需要绑定落雪查分器喵，还请使用 /bind 指令进行绑定喵呜", finish=True
            )

            return

    friend_code = new_player_friend_code or user_bind_info.mai_friend_code  # type: ignore
    if not friend_code:
        logger.warning(f"[{user_id}] 无法获取好友码，无法继续查询。")
        await _send_message(user_id, "无法获取好友码，请确认已绑定或查分器可用。", finish=True)
        return

    logger.debug(f"[{user_id}] 2/4 发起 API 请求玩家信息与全部版本的 Rating 趋势")
    query_start = perf_counter()
    player_info = await score_provider.fetch_player_info(score_provider.ParamsType(friend_code=friend_code))
    trends = await score_provider.fetch_player_trend(friend_code)
    query_elapsed = perf_counter() - query_start

    logger.debug(f"[{user_id}] 3/4 合并趋势数据")
    points = parse_rating_trend(trends)
    if range_days is not None:
        logger.debug(f"[{user_id}] 3/4 按时间窗口过滤 Trend 数据: {range_desc}")
        if not points:
            await _send_message(user_id, "趋势数据时间格式异常，暂时无法按时间范围筛选", finish=True)
            return

        start_date = points[-1].day - timedelta(days=range_days - 1)
        points = [point for point in points if point.day >= start_date]

    if len(points) < 5:
        await _send_message(
            user_id,
            (
                f"{range_desc}内的玩家 Rating 记录数据太少，无法进行渲染"
                if range_desc
                else "玩家 Rating 记录数据太少，无法进行渲染"
            ),
            finish=True,
        )
        return

    logger.debug(f"[{user_id}] 4/4 渲染玩家数据...")
    draw_start = perf_counter()
    pic = await renderer.render_mai_rating_trend(
        points, player_info, detailed=(render_mode == "detailed"), provider=score_provider.provider
    )
    draw_elapsed = perf_counter() - draw_start

    await _send_message(
        user_id,
        _build_render_stats_text(score_provider.provider, query_elapsed, draw_elapsed),
        images=[pic],
        finish=True,
    )


@alconna_recommend.handle()
@catch_exception()
async def handle_recommend(
    db_session: async_scoped_session,
    event: Event,
):
    user_id = event.get_user_id()
    provider = await auto_get_score_provider(user_id, db_session)
    await ensure_songs_cache(db_session)

    logger.info(f"[{user_id}] 获取玩家推分推荐, 查分器名称: {provider.provider}")
    logger.debug(f"[{user_id}] 1/4 获得用户鉴权凭证...")
    params = await provider.resolve_params(db_session, user_id, require_full_scores=True)

    logger.debug(f"[{user_id}] 2/4 发起 API 请求玩家信息与所有成绩")
    query_start = perf_counter()
    player_info = await provider.fetch_player_info(params)
    player_scores = await provider.fetch_player_scores(params)
    query_elapsed = perf_counter() - query_start

    logger.debug(f"[{user_id}] 3/4 计算推分推荐...")
    st = perf_counter()
    player_scores.sort(key=lambda x: x.dx_rating, reverse=True)
    min_dx_score = round(player_scores[:50][-1].dx_rating)
    recommend_songs = get_player_raise_score_songs(player_scores, min_dx_score)
    et = perf_counter()
    logger.debug(f"[{user_id}] 3/4 计算推分推荐用时 {(et - st):.3f}s")

    logger.debug(f"[{user_id}] 4/4 渲染玩家数据...")
    draw_start = perf_counter()
    pic = await renderer.render_mai_recommend(
        recommend_songs, player_info, min_dx_rating=min_dx_score, provider=provider.provider
    )
    draw_elapsed = perf_counter() - draw_start

    await _send_message(
        user_id,
        _build_render_stats_text(provider.provider, query_elapsed, draw_elapsed),
        images=[pic],
        finish=True,
    )


@alconna_maistatus.handle()
@catch_exception(reply_prefix="获取舞萌状态失败")
async def handle_maistatus(event: Event):
    user_id = event.get_user_id()

    logger.debug("正在获取舞萌服务器状态...")
    try:
        status_text = await get_maistatus()
    except Exception as e:
        status_text = f"服务器状态检测失败：{e}"

    await _send_message(user_id, status_text)

    if not config.maistatus_url:
        return

    logger.debug("正在尝试获取舞萌状态截图...")
    try:
        st = perf_counter()
        png = await capture_maimai_status_png(config.maistatus_url)
        et = perf_counter()
        render_time_message = f"渲染用时 {et - st:.2f} 秒"
    except Exception as e:
        await _send_message(user_id, f"状态页截图渲染失败：{e}", finish=True)
        return

    await _send_message(user_id, render_time_message, images=[png], finish=True)


@alconna_netupdate.assign("$main")
@catch_exception(reply_prefix="查询机台更新事件失败")
async def handle_netupdate(
    event: Event,
    title_ver: Match[str] = AlconnaMatch("title_ver"),
):
    user_id = event.get_user_id()
    version = title_ver.result.strip() if title_ver.available else None

    logger.debug(f"[{user_id}] 正在查询机台更新事件（title_ver={version or '默认'}）")
    await _send_message(user_id, "正在查询机台更新事件，请稍候...")

    update_text = await get_update_event(title_ver=version)

    logger.debug(f"[{user_id}] 机台更新事件查询完成")
    await _send_message(user_id, update_text, finish=True)


@alconna_netupdate.assign("download")
@catch_exception(reply_prefix="下载机台更新包失败")
async def handle_netupdate_download(
    event: Event,
    title_ver: Match[str] = AlconnaMatch("title_ver"),
):
    user_id = event.get_user_id()

    if user_id not in get_driver().config.superusers:
        await _send_message(user_id, "下载机台更新包需要管理员权限哦", finish=True)

    version = title_ver.result.strip() if title_ver.available else None

    logger.info(f"[{user_id}] 开始下载机台更新包（title_ver={version or '默认'}）")
    await _send_message(user_id, "正在查询并下载机台更新包，耗时较长，请耐心等待...")

    download_text = await download_update_packages(title_ver=version)

    logger.info(f"[{user_id}] 机台更新包下载结束")
    await _send_message(user_id, download_text, finish=True)


@alconna_rikka.handle()
async def handle_rikka(db_session: async_scoped_session, event: Event):
    from .utils import get_version

    version = get_version()
    total_songs_count = len(await MaiSongORM.get_all_song_ids(db_session))

    message = (
        "Rikka 插件信息\n"
        f"插件版本: {version}\n"
        f"Bot 乐曲数量: {total_songs_count}\n"
        f"机台源支持: {'已启用' if config.enable_arcade_provider else '未启用'}\n"
        f"机台写入支持: {'已启用' if config.enable_arcade_write else '未启用'}\n"
        f"标签数据: {'已启用' if is_song_tags_available() else '未启用'}\n"
        f"状态页支持: {'已启用' if config.maistatus_url else '未启用'}\n"
        f"插件地址: https://github.com/Moemu/Nonebot-Plugin-Rikka"
    )

    await _send_message(event.get_user_id(), message)

    await handle_help(event)


# --- 中二节奏 (CHUNITHM) handlers ---
async def _get_chu_params(
    db_session: async_scoped_session, user_id: str, lxns_bind_required: bool = False
) -> LXNSChuParams:
    """
    根据用户绑定信息自动获取中二节奏查分参数

    一般看作只要存在 friend_code 就算绑定了落雪查分器,
    但存在一个显著的问题，开发者 API 无法获取完整的 scorelist,
    所以当部分需要使用个人 API 查询的功能时需要要求绑定落雪查分器

    :param lxns_bind_required: 使用个人 API 时强制要求绑定落雪查分器
    """
    bind_info = await UserBindInfoORM.get_user_bind_info(db_session, user_id)

    if lxns_bind_required:
        if (not bind_info) or (not bind_info.lxns_api_key):
            await _send_message(
                user_id,
                "成绩的查询需要绑定落雪查分器哦, 请使用 /bind lxns <落雪查分器的成绩查询 API Key> 绑定喵~",
                finish=True,
            )

    if (not bind_info) or (not bind_info.chu_friend_code):
        if user_id.isdigit():
            logger.warning("未能获取到玩家绑定信息，尝试使用 QQ 号查询...")
            try:
                provider = get_lxns_chu_provider()
                info = await provider.fetch_player_info_by_qq(user_id)
                return LXNSChuParams(friend_code=info.friend_code)
            except Exception as e:
                logger.warning(f"[{user_id}] 中二好友码获取失败: {e}")

        await _send_message(
            user_id,
            "成绩的查询需要绑定落雪查分器哦, 请使用 /bind lxns <落雪查分器的成绩查询 API Key> 绑定喵~",
            finish=True,
        )

    assert bind_info and bind_info.chu_friend_code
    return LXNSChuParams(friend_code=int(bind_info.chu_friend_code), qq=user_id, user_key=bind_info.lxns_api_key)


@alconna_chu.assign("b30")
@catch_exception("获取中二节奏 Best 30 失败")
async def handle_chu_b30(
    event: Event,
    db_session: async_scoped_session,
    score_provider: LXNSChuScoreProvider = Depends(get_lxns_chu_provider),
):
    user_id = event.get_user_id()

    logger.info(f"[{user_id}] [中二节奏] 获取玩家 Best 30")
    logger.debug(f"[{user_id}] 1/3 获得用户鉴权凭证...")
    params = await _get_chu_params(db_session, user_id)

    logger.debug(f"[{user_id}] 2/3 发起 API 请求玩家 Best 30...")
    query_start = perf_counter()
    player_info = await score_provider.fetch_player_info(params)
    bests = await score_provider.fetch_player_bests(params)
    query_elapsed = perf_counter() - query_start

    logger.debug(f"[{user_id}] 3/3 渲染玩家数据...")
    draw_start = perf_counter()
    pic = await chu_renderer.render_chu_bests(player_info, bests)
    draw_elapsed = perf_counter() - draw_start

    await _send_message(
        user_id,
        _build_render_stats_text("lxns", query_elapsed, draw_elapsed),
        images=[pic],
        finish=True,
    )


@alconna_chu.assign("r50")
@catch_exception("获取中二节奏 Recent 50 失败")
async def handle_chu_r50(
    event: Event,
    db_session: async_scoped_session,
    score_provider: LXNSChuScoreProvider = Depends(get_lxns_chu_provider),
):
    user_id = event.get_user_id()

    logger.info(f"[{user_id}] [中二节奏] 获取玩家 Recent 50")
    params = await _get_chu_params(db_session, user_id)

    query_start = perf_counter()
    player_info = await score_provider.fetch_player_info(params)
    recents = await score_provider.fetch_player_recents(params)
    query_elapsed = perf_counter() - query_start

    if not recents:
        await _send_message(user_id, "暂无最近游玩记录", finish=True)
        return

    logger.debug(f"[{user_id}] 渲染玩家数据...")
    draw_start = perf_counter()
    pic = await chu_renderer.render_chu_player_scores(recents, player_info, title="RECENT 50")
    draw_elapsed = perf_counter() - draw_start

    await _send_message(
        user_id,
        _build_render_stats_text("lxns", query_elapsed, draw_elapsed),
        images=[pic],
        finish=True,
    )


@alconna_chu.assign("ap50")
@catch_exception("获取中二节奏 AP 50 失败")
async def handle_chu_ap30(
    event: Event,
    db_session: async_scoped_session,
    score_provider: LXNSChuScoreProvider = Depends(get_lxns_chu_provider),
):
    user_id = event.get_user_id()

    logger.info(f"[{user_id}] [中二节奏] 获取玩家 AP 50")
    params = await _get_chu_params(db_session, user_id)

    query_start = perf_counter()
    player_info = await score_provider.fetch_player_info(params)
    bests = await score_provider.fetch_player_bests(params)
    query_elapsed = perf_counter() - query_start

    from .score.chunithm._schema import ChuFullComboType

    ap_scores: list[PlayerChuScore] = []
    for s in bests.bests + bests.selections + bests.new_bests:
        if s.full_combo in (ChuFullComboType.AJ, ChuFullComboType.AJC):
            ap_scores.append(s)

    ap_scores.sort(key=lambda x: x.rating, reverse=True)

    logger.debug(f"[{user_id}] 渲染玩家数据...")
    draw_start = perf_counter()
    pic = await chu_renderer.render_chu_player_scores(ap_scores, player_info, title="AP 50 列表")
    draw_elapsed = perf_counter() - draw_start

    await _send_message(
        user_id,
        _build_render_stats_text("lxns", query_elapsed, draw_elapsed),
        images=[pic],
        finish=True,
    )


@alconna_chu.assign("minfo")
@catch_exception("获取中二节奏乐曲信息失败")
async def handle_chu_minfo(
    event: Event,
    db_session: async_scoped_session,
    name: Match[UniMessage] = AlconnaMatch("name"),
    score_provider: LXNSChuScoreProvider = Depends(get_lxns_chu_provider),
):
    user_id = event.get_user_id()

    if not name.available:
        await _send_message(user_id, "请输入有效的乐曲ID/名称/别名！", finish=True)

    raw_query = name.result.extract_plain_text().strip()
    logger.info(f"[{user_id}] [中二节奏] 查询乐曲信息, 查询内容: {raw_query}")

    query_start = perf_counter()
    try:
        song = await get_chusong_by_id_or_alias(db_session, raw_query)
    except ValueError as e:
        await _send_message(user_id, str(e), finish=True)
        return

    aliases = await ChuSongAliasORM.get_aliases(db_session, song.id)
    scores: Optional[list[PlayerChuScore]] = None
    source_name = "本地曲库"
    provider_key: Optional[str] = None

    try:
        bind_info = await UserBindInfoORM.get_user_bind_info(db_session, user_id)
        if bind_info and bind_info.lxns_api_key:
            params = await _get_chu_params(db_session, user_id, lxns_bind_required=True)
            all_scores = await score_provider.fetch_player_scores(params)
            matched = [s for s in all_scores if s.song_id == song.id]
            if matched:
                scores = matched
                provider_key = "lxns"
                source_name = "lxns"
    except Exception as exc:
        logger.debug(f"[{user_id}] chu minfo 附带单曲成绩查询跳过: {exc}")

    query_elapsed = perf_counter() - query_start

    draw_start = perf_counter()
    pic = await chu_renderer.render_chu_player_song_info(
        song,
        scores,
        aliases=aliases,
        provider=provider_key,
    )
    draw_elapsed = perf_counter() - draw_start

    await _send_message(
        user_id,
        _build_render_stats_text(source_name, query_elapsed, draw_elapsed),
        images=[pic],
        finish=True,
    )


@alconna_chu.assign("random")
@catch_exception("获取中二节奏随机乐曲失败")
async def handle_chu_random(
    event: Event,
    db_session: async_scoped_session,
):
    user_id = event.get_user_id()

    logger.info(f"[{user_id}] [中二节奏] 随机抽取乐曲")

    song_ids = await ChuSongORM.get_all_song_ids(db_session)
    if not song_ids:
        await _send_message(user_id, "乐曲数据库为空，请先执行 .update songs", finish=True)
        return

    songs = await ChuSongORM.get_songs_info_by_ids(db_session, list(song_ids))
    if not songs:
        await _send_message(user_id, "获取乐曲列表失败", finish=True)
        return

    song = random.choice(songs)
    await chu_renderer._ensure_cover(song.id)
    message, images = _build_chusong_info_message(song)
    await _send_message(user_id, message, images, finish=True)


@alconna_chu.assign("score")
@catch_exception()
async def handle_chu_score(
    event: Event,
    db_session: async_scoped_session,
    name: Match[UniMessage] = AlconnaMatch("name"),
    score_provider: LXNSChuScoreProvider = Depends(get_lxns_chu_provider),
):
    user_id = event.get_user_id()

    if not name.available:
        await _send_message(user_id, "请输入有效的乐曲ID/名称/别名！", finish=True)

    raw_query = name.result.extract_plain_text().strip()
    logger.info(f"[{user_id}] 查询单曲游玩情况, 查询内容: {raw_query}")

    query_start = perf_counter()
    logger.debug(f"[{user_id}] 1/4 通过乐曲ID/别名查询乐曲信息...")
    try:
        song = await get_chusong_by_id_or_alias(db_session, raw_query)
    except ValueError as e:
        await _send_message(user_id, str(e), finish=True)
        return

    aliases = await ChuSongAliasORM.get_aliases(db_session, song.id)

    logger.debug(f"[{user_id}] 2/4 获得用户鉴权凭证...")
    params = await _get_chu_params(db_session, user_id, lxns_bind_required=True)
    logger.debug(f"[{user_id}] 1/4 鉴权参数: {params}")

    logger.debug(f"[{user_id}] 3/4 发起 API 请求玩家信息...")
    scores = await score_provider.fetch_player_scores(params)
    scores = [s for s in scores if s.song_id == song.id]
    query_elapsed = perf_counter() - query_start

    logger.debug(f"[{user_id}] 4/4 渲染玩家数据...")
    draw_start = perf_counter()
    pic = await chu_renderer.render_chu_player_song_info(
        song,
        scores,
        aliases=aliases,
        provider="lxns",
    )
    draw_elapsed = perf_counter() - draw_start

    await _send_message(
        user_id,
        _build_render_stats_text("lxns", query_elapsed, draw_elapsed),
        images=[pic],
        finish=True,
    )


@alconna_chu.assign("scorelist")
@catch_exception()
async def handle_chu_scorelist(
    event: Event,
    db_session: async_scoped_session,
    arg: Match[UniMessage] = AlconnaMatch("arg"),
    score_provider: LXNSChuScoreProvider = Depends(get_lxns_chu_provider),
):
    user_id = event.get_user_id()

    if not arg.available or not arg.result:
        await _send_message(
            user_id,
            ".scorelist 使用帮助\n"
            ".scorelist <level> 获取指定等级的成绩列表\n"
            ".scorelist <level_value> 获取指定等级（定数）的成绩列表\n"
            ".scorelist ach<float> 获取指定分数的成绩列表\n"
            ".scorelist <diff> 获取指定铺面难度的成绩列表\n"
            ".scorelist <条件> [page] 获取指定页（每页 50 条）\n"
            "eg.\n"
            ".scorelist 12+\n"
            ".scorelist 12.7\n"
            ".scorelist ach1008000\n"
            ".scorelist ach1008"
            ".scorelist expert\n"
            ".scorelist 12+ 2",
            finish=True,
        )

    raw_input = arg.result.extract_plain_text().strip()
    query_parts = raw_input.split()

    if not query_parts:
        await _send_message(user_id, "命令格式错误，请检查后重新输入！", finish=True)
        return

    raw_query = query_parts[0]
    page = 1
    if len(query_parts) >= 2:
        if not query_parts[1].isdigit() or int(query_parts[1]) <= 0:
            await _send_message(user_id, "页码必须是大于 0 的整数", finish=True)
            return
        page = int(query_parts[1])

    if len(query_parts) > 2:
        await _send_message(user_id, "命令格式错误，请检查后重新输入！", finish=True)
        return

    logger.info(f"[{user_id}] 查询指定条件的成绩列表, 查询内容: {raw_query}")
    level: Optional[str] = None
    level_value: Optional[float] = None
    ach: Optional[int] = None
    diff: Optional[str] = None
    if raw_query.isdigit() or (raw_query.endswith("+") and raw_query[:-1].isdigit()):
        level = raw_query
        title = f"等级 {level} 成绩列表"
    elif is_float(raw_query):
        level_value = float(raw_query)
        title = f"定数 {level_value} 成绩列表"
    elif raw_query.startswith("ach") and raw_query[3:].isnumeric():
        ach_s = raw_query[3:]
        while len(ach_s) < 4:
            ach_s += "0"
        ach_s = ach_s[:4]
        ach = int(ach_s) * 1000
        title = f"达成率 {ach} 成绩列表"
    elif raw_query.upper() in ["BASIC", "ADVANCED", "EXPERT", "MASTER", "ULTIMA", "WORLDS_END", "WORLDSEND"]:
        diff = raw_query.upper()
        diff = "WORLDS_END" if diff == "WORLDSEND" else diff
        title = f"铺面等级 {diff} 成绩列表"
    else:
        await _send_message(user_id, "命令格式错误，请检查后重新输入！", finish=True)
        return

    logger.debug(f"[{user_id}] 1/4 获得用户鉴权凭证...")
    params = await _get_chu_params(db_session, user_id, lxns_bind_required=True)
    logger.debug(f"[{user_id}] 1/4 鉴权参数: {params}")

    logger.debug(f"[{user_id}] 2/4 发起 API 请求玩家信息...")
    query_start = perf_counter()
    player_info = await score_provider.fetch_player_info(params)

    logger.debug(f"[{user_id}] 3/4 发起 API 请求玩家全部成绩...")
    scores = await score_provider.fetch_player_scores(params, use_user_api=True)
    query_elapsed = perf_counter() - query_start

    filtered_scores: list[PlayerChuScore] = []

    for score in scores:
        if (
            (level and score.song_level == level)
            or (ach and score.score // 1000 == ach)
            or (diff and score.song_difficulty.name == diff)
        ):
            filtered_scores.append(score)
        if level_value:
            song_id = score.song_id
            song = ChuSongORM.get_song_sync(song_id)
            assert song, f"数据库中不存在乐曲 {song_id} 的数据，请联系管理员处理"
            song_level_value = song.difficulties.difficulties[score.song_difficulty.value].level_value
            if round(level_value, 1) == round(song_level_value, 1):
                filtered_scores.append(score)

    if not filtered_scores:
        await _send_message(user_id, "呜呜，未找到符合条件的游玩记录喵", finish=True)
        return

    page_size = 50
    total_pages = (len(filtered_scores) + page_size - 1) // page_size
    start = (page - 1) * page_size
    end = start + page_size
    page_scores = filtered_scores[start:end]

    if not page_scores:
        await _send_message(
            user_id, f"页码超出范围，当前共 {total_pages} 页，请输入 1~{total_pages} 之间的页码", finish=True
        )
        return

    title = f"{title} - 第 {page}/{total_pages} 页"

    logger.debug(f"[{user_id}] 4/4 渲染玩家数据...")
    draw_start = perf_counter()
    pic = await chu_renderer.render_chu_player_scores(page_scores, player_info, title)
    draw_elapsed = perf_counter() - draw_start

    await _send_message(
        user_id,
        _build_render_stats_text("lxns", query_elapsed, draw_elapsed),
        images=[pic],
        finish=True,
    )


# --- 店铺分布查询 handlers ---


@alconna_location_mai.assign("list")
@catch_exception("获取舞萌店铺列表失败")
async def handle_location_mai_list(
    event: Event,
    num: Match[int] = AlconnaMatch("num"),
):
    user_id = event.get_user_id()

    count = num.result if num.available and num.result > 0 else 5
    logger.info(f"[{user_id}] 查询舞萌店铺列表, 数量: {count}")

    locations = await get_mai_locations()
    result = "舞萌店铺一览:\n" + list_locations(locations, num=count)

    await _send_message(user_id, result, finish=True)


@alconna_location_mai.assign("search")
@catch_exception("搜索舞萌店铺失败")
async def handle_location_mai_search(
    event: Event,
    name: Match[UniMessage] = AlconnaMatch("name"),
):
    user_id = event.get_user_id()

    if not name.available:
        await _send_message(user_id, "请输入搜索关键词", finish=True)

    keyword = name.result.extract_plain_text().strip()
    logger.info(f"[{user_id}] 搜索舞萌店铺, 关键词: {keyword}")

    locations = await get_mai_locations()
    result = search_locations(locations, keyword=keyword)

    await _send_message(user_id, result, finish=True)


@alconna_location_mai.assign("sync")
async def handle_location_mai_reload(event: Event):
    user_id = event.get_user_id()
    if user_id not in get_driver().config.superusers:
        await _send_message(event.get_user_id(), "此命令仅限管理员使用！", finish=True)

    diff = await location_sync("mai")
    if not diff or not diff.has_changes:
        await _send_message(event.get_user_id(), "更新完成，未检查到店铺更新", finish=True)
        return

    await _send_message(
        event.get_user_id(),
        f"更新成功，新增店铺 {len(diff.added)} 家，移除店铺 {len(diff.removed)} 家",
        finish=True,
    )


@alconna_location_mai.assign("$main")
async def handle_location_mai_main(event: Event):
    user_id = event.get_user_id()

    help_text = (
        "舞萌店铺分布帮助:\n"
        ".location-mai list [num = 5] 列出前 num 个舞萌店铺\n"
        ".location-mai search <name> 搜索带 name 的舞萌店铺\n"
        ".location-mai subscribe <keyword> 订阅舞萌店铺变动提醒\n"
        ".location-mai unsubscribe 取消订阅所有舞萌店铺变动提醒\n"
        ".location-mai subs 查看当前已订阅的舞萌店铺关键词\n"
        ".location-mai sync [管理员]重新同步店铺列表\n"
    )

    await _send_message(user_id, help_text, finish=True)


# --- 店铺分布订阅 handlers ---


@alconna_location_mai.assign("subscribe")
@catch_exception("订阅舞萌店铺变动失败")
async def handle_location_mai_subscribe(
    event: Event,
    db_session: async_scoped_session,
    event_session: EventSession,
    keyword: Match[str] = AlconnaMatch("keyword"),
):
    if event_session.bot_type == "QQ":
        await _send_message(event.get_user_id(), "官Bot环境下不支持主动发送消息，因此无法使用订阅功能", finish=True)
    elif not config.enable_subscribe_function:
        await _send_message(event.get_user_id(), "管理员关闭了该功能", finish=True)

    user_id = event.get_user_id()
    group_id = event_session.get_id(SessionIdType.GROUP) if event_session.level != SessionLevel.LEVEL1 else None

    if not keyword.available:
        await _send_message(user_id, "请输入订阅关键词", finish=True)

    kw = keyword.result.strip()
    if not kw:
        await _send_message(user_id, "关键词不能为空", finish=True)

    logger.info(f"[{user_id}] 订阅舞萌店铺变动, 关键词: {kw}, 群组: {group_id}")

    await LocationSubscriptionORM.add_subscription(db_session, user_id, "mai", kw, group_id)
    await _send_message(
        user_id, f"✅ 已订阅舞萌店铺变动提醒，关键词: {kw}（每次数据更新时检测新增/移除店铺）", finish=True
    )


@alconna_location_mai.assign("unsubscribe")
@catch_exception("取消订阅舞萌店铺变动失败")
async def handle_location_mai_unsubscribe(
    event: Event,
    db_session: async_scoped_session,
    keyword: Match[str] = AlconnaMatch("keyword"),
):
    user_id = event.get_user_id()

    kw = keyword.result.strip() if keyword.available else None
    success = await LocationSubscriptionORM.remove_subscription(db_session, user_id, "mai", kw)
    if success:
        msg = "已取消所有舞萌店铺变动订阅" if not kw else f'已取消关键词 "{kw}" 的舞萌店铺变动订阅'
        await _send_message(user_id, msg, finish=True)
    else:
        await _send_message(user_id, f'未找到关键词 "{kw}" 的舞萌店铺变动订阅', finish=True)


@alconna_location_mai.assign("subs")
@catch_exception("获取舞萌店铺订阅列表失败")
async def handle_location_mai_subs(
    event: Event,
    db_session: async_scoped_session,
):
    user_id = event.get_user_id()

    subs = await LocationSubscriptionORM.get_subscriptions_by_user(db_session, user_id, "mai")
    if not subs:
        await _send_message(user_id, "当前没有订阅舞萌店铺变动提醒", finish=True)

    lines = [f"舞萌店铺变动订阅列表（共 {len(subs)} 条）:"]
    for i, sub in enumerate(subs, 1):
        gid = f" (群组: {sub.group_id})" if sub.group_id else ""
        lines.append(f"  {i}. 关键词: {sub.keyword}{gid}")

    await _send_message(user_id, "\n".join(lines), finish=True)


@alconna_location_chu.assign("list")
@catch_exception("获取中二店铺列表失败")
async def handle_location_chu_list(
    event: Event,
    num: Match[int] = AlconnaMatch("num"),
):
    user_id = event.get_user_id()

    count = num.result if num.available and num.result > 0 else 5
    logger.info(f"[{user_id}] 查询中二店铺列表, 数量: {count}")

    locations = await get_chu_locations()
    result = "中二店铺一览:\n" + list_locations(locations, num=count)

    await _send_message(user_id, result, finish=True)


@alconna_location_chu.assign("search")
@catch_exception("搜索中二店铺失败")
async def handle_location_chu_search(
    event: Event,
    name: Match[UniMessage] = AlconnaMatch("name"),
):
    user_id = event.get_user_id()

    if not name.available:
        await _send_message(user_id, "请输入搜索关键词", finish=True)

    keyword = name.result.extract_plain_text().strip()
    logger.info(f"[{user_id}] 搜索中二店铺, 关键词: {keyword}")

    locations = await get_chu_locations()
    result = search_locations(locations, keyword=keyword)

    await _send_message(user_id, result, finish=True)


@alconna_location_chu.assign("subscribe")
@catch_exception("订阅中二店铺变动失败")
async def handle_location_chu_subscribe(
    event: Event,
    db_session: async_scoped_session,
    event_session: EventSession,
    keyword: Match[str] = AlconnaMatch("keyword"),
):
    if event_session.bot_type == "QQ":
        await _send_message(event.get_user_id(), "官Bot环境下不支持主动发送消息，因此无法使用订阅功能", finish=True)
    elif not config.enable_subscribe_function:
        await _send_message(event.get_user_id(), "管理员关闭了该功能", finish=True)

    user_id = event.get_user_id()
    group_id = event_session.get_id(SessionIdType.GROUP) if event_session.level != SessionLevel.LEVEL1 else None

    if not keyword.available:
        await _send_message(user_id, "请输入订阅关键词", finish=True)

    kw = keyword.result.strip()
    if not kw:
        await _send_message(user_id, "关键词不能为空", finish=True)

    logger.info(f"[{user_id}] 订阅中二店铺变动, 关键词: {kw}, 群组: {group_id}")

    await LocationSubscriptionORM.add_subscription(db_session, user_id, "chu", kw, group_id)
    await _send_message(user_id, "已订阅中二店铺变动提醒", finish=True)


@alconna_location_chu.assign("unsubscribe")
@catch_exception("取消订阅中二店铺变动失败")
async def handle_location_chu_unsubscribe(
    event: Event, db_session: async_scoped_session, keyword: Match[str] = AlconnaMatch("keyword")
):
    user_id = event.get_user_id()

    kw = keyword.result.strip() if keyword.available else None

    success = await LocationSubscriptionORM.remove_subscription(db_session, user_id, "chu", kw)
    if success:
        msg = "已取消所有中二店铺变动订阅" if not kw else f'已取消关键词 "{kw}" 的中二店铺变动订阅'
        await _send_message(user_id, msg, finish=True)
    else:
        await _send_message(user_id, f'未找到关键词 "{kw}" 的中二店铺变动订阅', finish=True)


@alconna_location_chu.assign("subs")
@catch_exception("获取中二店铺订阅列表失败")
async def handle_location_chu_subs(
    event: Event,
    db_session: async_scoped_session,
):
    user_id = event.get_user_id()

    subs = await LocationSubscriptionORM.get_subscriptions_by_user(db_session, user_id, "chu")
    if not subs:
        await _send_message(user_id, "当前没有订阅中二店铺变动提醒", finish=True)

    lines = [f"中二店铺变动订阅列表（共 {len(subs)} 条）:"]
    for i, sub in enumerate(subs, 1):
        gid = f" (群组: {sub.group_id})" if sub.group_id else ""
        lines.append(f"  {i}. 关键词: {sub.keyword}{gid}")

    await _send_message(user_id, "\n".join(lines), finish=True)


@alconna_location_chu.assign("sync")
async def handle_location_chu_reload(event: Event):
    user_id = event.get_user_id()
    if user_id not in get_driver().config.superusers:
        await _send_message(event.get_user_id(), "此命令仅限管理员使用！", finish=True)

    diff = await location_sync("chu")
    if not diff or not diff.has_changes:
        await _send_message(event.get_user_id(), "更新完成，未检查到店铺更新", finish=True)
        return

    await _send_message(
        event.get_user_id(),
        f"更新成功，新增店铺 {len(diff.added)} 家，移除店铺 {len(diff.removed)} 家",
        finish=True,
    )


@alconna_location_chu.assign("$main")
async def handle_location_chu_main(event: Event):
    user_id = event.get_user_id()

    help_text = (
        "中二店铺分布帮助:\n"
        ".location-chu list [num = 5] 列出前 num 个中二店铺\n"
        ".location-chu search <name> 搜索带 name 的中二店铺\n"
        ".location-chu subscribe <keyword> 订阅中二店铺变动提醒\n"
        ".location-chu unsubscribe [keyword] 取消订阅指定关键词的中二店铺变动提醒\n"
        ".location-chu subs 查看当前已订阅的中二店铺关键词\n"
        ".location-chu sync [管理员]重新同步店铺列表\n"
    )

    await _send_message(user_id, help_text, finish=True)
