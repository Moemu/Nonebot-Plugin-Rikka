from __future__ import annotations

import asyncio
from collections.abc import Coroutine, Iterable, Sequence
from pathlib import Path
from typing import Any, Literal, Optional

from nonebot import logger
from nonebot_plugin_orm import get_scoped_session

from .config import config
from .database.crud import MaiSongORM
from .functions.analysis import PlayerStrength
from .functions.recommend_songs import RecommendSongs
from .models.chu_song import ChuSong
from .models.song import MaiSong
from .painters.chunithm import render_chu_bests as render_chu_bests_png
from .painters.chunithm import render_chu_scorelist, render_chu_song
from .painters.chunithm._config import COVER_DIR as CHU_COVER_DIR
from .painters.chunithm._config import DEFAULT_CHARACTER_ID as CHU_DEFAULT_CHARACTER_ID
from .painters.chunithm._config import ICON_DIR as CHU_ICON_DIR
from .painters.chunithm._config import PLATE_DIR as CHU_PLATE_DIR
from .painters.maimai import (
    render_analysis,
    render_best50,
    render_mai_song,
    render_rating_trend,
    render_recommend,
    render_scorelist,
)
from .painters.maimai._config import DEFAULT_ICON_ID as MAI_DEFAULT_ICON_ID
from .painters.maimai._config import DEFAULT_PLATE_ID as MAI_DEFAULT_PLATE_ID
from .painters.maimai._config import PIC_DIR as MAI_PIC_DIR
from .score.chunithm import PlayerChuBests, PlayerChuInfo, PlayerChuScore
from .score.maimai import PlayerMaiB50, PlayerMaiInfo, PlayerMaiScore, RatingTrendPoint
from .updater.resources import (
    download_chu_icon,
    download_chu_jacket,
    download_chu_plate,
    download_mai_icon,
    download_mai_jacket,
    download_mai_plate,
    ensure_main_font,
    prefetch_resources,
)


def _file_ready(path: Path) -> bool:
    return path.exists() and path.stat().st_size > 0


async def _safe_download(coro: Coroutine[Any, Any, Any], desc: str) -> bool:
    try:
        await coro
        return True
    except Exception as exc:
        logger.error(f"下载{desc}失败: {exc}")
        return False


class MaiPicRenderer:
    def __init__(
        self,
        template_dir: Path = Path(__file__).parent / "templates",
        static_dir: Optional[str] = None,
        default_width: int = 1400,
        default_height: int = 1600,
    ) -> None:
        """
        :param template_dir: 模板路径
        :param static_dir: Mai 静态文件路径
        """
        # 使用绝对路径，避免 Playwright 访问 file:// 相对目录时报错（ERR_FILE_NOT_FOUND）
        self.template_dir = str(template_dir.resolve())
        self.static_dir = Path(static_dir or config.static_resource_path)
        self.default_viewport = {"width": default_width, "height": default_height}

    @staticmethod
    def _normalize_song_id(song_id: int) -> int:
        if 10000 < song_id < 100000:
            return song_id - 10000
        if song_id > 100000:
            return song_id - 100000
        return song_id

    def _find_existing_cover(self, base_id: int) -> Optional[str]:
        cover = self.static_dir / "mai" / "cover" / f"{base_id}.png"
        if _file_ready(cover):
            return str(base_id)
        dx_song_id = base_id + 10000
        dx_cover = self.static_dir / "mai" / "cover" / f"{dx_song_id}.png"
        if _file_ready(dx_cover):
            return str(dx_song_id)
        return None

    async def _ensure_cover(self, song_id: int) -> str:
        """
        确保封面资源存在

        :param song_id: 乐曲 id
        """
        base_id = self._normalize_song_id(song_id)
        if existing := self._find_existing_cover(base_id):
            return existing

        logger.debug(f"乐曲 {base_id} 的封面不存在，尝试从服务器下载...")
        if await _safe_download(
            download_mai_jacket(str(base_id), save_dir=str(self.static_dir / "mai" / "cover")),
            f"乐曲 {base_id} 封面",
        ):
            return str(base_id)

        return "0"  # 返回默认封面

    def _build_profile_coros(self, player_info: Optional[PlayerMaiInfo]) -> list[Coroutine[Any, Any, Any]]:
        coros: list[Coroutine[Any, Any, Any]] = [ensure_main_font()]
        if player_info is None:
            return coros

        icon_id = player_info.icon.id if player_info.icon else MAI_DEFAULT_ICON_ID
        icon_path = self.static_dir / "mai" / "icon" / f"{icon_id}.png"
        has_legacy_icon = icon_id == MAI_DEFAULT_ICON_ID and _file_ready(MAI_PIC_DIR / "UI_Icon_309503.png")
        if not _file_ready(icon_path) and not has_legacy_icon:
            logger.debug(f"头像资源 {icon_id} 不存在，加入预取队列...")
            coros.append(
                _safe_download(
                    download_mai_icon(str(icon_id), save_dir=str(self.static_dir / "mai" / "icon")),
                    f"头像资源 {icon_id}",
                )
            )

        plate_id = player_info.name_plate.id if player_info.name_plate else MAI_DEFAULT_PLATE_ID
        plate_path = self.static_dir / "mai" / "plate" / f"{plate_id}.png"
        has_legacy_plate = plate_id == MAI_DEFAULT_PLATE_ID and _file_ready(MAI_PIC_DIR / "UI_Plate_300501.png")
        if not _file_ready(plate_path) and not has_legacy_plate:
            logger.debug(f"姓名框资源 {plate_id} 不存在，加入预取队列...")
            coros.append(
                _safe_download(
                    download_mai_plate(str(plate_id), save_dir=str(self.static_dir / "mai" / "plate")),
                    f"姓名框资源 {plate_id}",
                )
            )

        return coros

    def _build_cover_coros(self, song_ids: Iterable[int]) -> list[Coroutine[Any, Any, Any]]:
        unique_ids = dict.fromkeys(self._normalize_song_id(sid) for sid in song_ids)
        cover_dir = str(self.static_dir / "mai" / "cover")
        coros: list[Coroutine[Any, Any, Any]] = []
        for base_id in unique_ids:
            if self._find_existing_cover(base_id) is None:
                coros.append(
                    _safe_download(
                        download_mai_jacket(str(base_id), save_dir=cover_dir),
                        f"乐曲 {base_id} 封面",
                    )
                )
        return coros

    async def _prefetch_assets(
        self,
        player_info: Optional[PlayerMaiInfo],
        song_ids: Iterable[int] = (),
        *,
        label: str,
    ) -> None:
        # 头像与姓名框排在封面之前优先获取
        coros = self._build_profile_coros(player_info) + self._build_cover_coros(song_ids)
        await prefetch_resources(coros, label=label)

    async def _validate_profile_resources(self, player_info: PlayerMaiInfo) -> bool:
        """确保主字体及玩家相关资源存在（头像/姓名框，未配置时拉取默认回退 ID）。"""
        results = await asyncio.gather(*self._build_profile_coros(player_info))
        return all(r is not False for r in results[1:])

    async def _get_song_level_value(
        self, song_id: int, song_type: Literal["standard", "dx", "utage"], difficulty: int
    ) -> float:
        """
        获取乐曲定数

        :param song_id: 乐曲 ID
        :param song_type: 铺面类型
        :param difficulty: 铺面难度
        """
        session = get_scoped_session()

        # DX 铺面
        if 10000 < song_id < 100000:
            song_id -= 10000

        song_info = await MaiSongORM.get_song_info(session, song_id)

        if song_type == "dx" and len(song_info.difficulties.dx) > difficulty:
            return song_info.difficulties.dx[difficulty].level_value
        elif song_type == "standard" and len(song_info.difficulties.standard) > difficulty:
            return song_info.difficulties.standard[difficulty].level_value
        elif song_type == "utage":
            return 0

        raise ValueError(f"请求的乐曲 {song_id}({song_type}) 中的难度 {difficulty} 不存在")

    async def _fill_song_level_values(self, scores: Sequence[PlayerMaiScore], *, ignore_errors: bool = False) -> None:
        for score in scores:
            if ignore_errors and score.song_level_value:
                continue
            try:
                score.song_level_value = await self._get_song_level_value(
                    score.song_id, score.song_type.value, score.song_difficulty.value  # type: ignore
                )
            except Exception as exc:
                if not ignore_errors:
                    raise
                logger.debug(f"跳过乐曲 {score.song_id} 定数补全: {exc}")

    async def render_mai_player_best50(
        self,
        player_best50: PlayerMaiB50,
        player_info: PlayerMaiInfo,
        calc_song_level_value: bool = True,
        provider: Optional[str] = None,
        analysis: Optional[PlayerStrength] = None,
    ) -> bytes:
        """
        渲染玩家 Best50 信息；传入 ``analysis`` 时在页面底部追加成分分析
        """
        all_scores = player_best50.standard + player_best50.dx
        prefetch_task = self._prefetch_assets(
            player_info,
            (score.song_id for score in all_scores),
            label="舞萌 B50 资源预取",
        )
        if calc_song_level_value:
            await asyncio.gather(prefetch_task, self._fill_song_level_values(all_scores))
        else:
            await prefetch_task

        return await render_best50(player_info, player_best50, provider=provider, analysis=analysis)

    async def render_mai_player_scores(
        self,
        scores: list[PlayerMaiScore],
        player_info: PlayerMaiInfo,
        title: Optional[str] = None,
        provider: Optional[str] = None,
    ) -> bytes:
        """
        渲染玩家具体成绩图
        """
        visible = scores[:50]
        await asyncio.gather(
            self._prefetch_assets(
                player_info,
                (score.song_id for score in visible),
                label="舞萌成绩列表资源预取",
            ),
            self._fill_song_level_values(visible, ignore_errors=True),
        )

        return await render_scorelist(player_info, scores, title or "PLAYER SCORES", provider=provider)

    async def render_mai_player_song_info(
        self,
        song: MaiSong,
        scores: Optional[Sequence[PlayerMaiScore]] = None,
        *,
        song_type: Optional[Literal["dx", "standard", "utage"]] = None,
        aliases: Sequence[str] = (),
        provider: Optional[str] = None,
        sync_date: Optional[str] = None,
    ) -> bytes:
        """
        渲染单曲详情与游玩成绩合并卡
        """
        await self._prefetch_assets(None, (song.id,), label="舞萌单曲资源预取")
        return await render_mai_song(
            song,
            scores,
            song_type=song_type,
            aliases=aliases,
            provider=provider,
            sync_date=sync_date,
        )

    async def render_mai_recommend(
        self,
        songs: RecommendSongs,
        player_info: PlayerMaiInfo,
        *,
        min_dx_rating: int,
        provider: Optional[str] = None,
    ) -> bytes:
        """
        渲染玩家推分推荐
        """
        await self._prefetch_assets(
            player_info,
            (song.song_id for song in songs.old_version + songs.new_version),
            label="舞萌推分推荐资源预取",
        )

        return await render_recommend(player_info, songs, min_dx_rating=min_dx_rating, provider=provider)

    async def render_mai_rating_trend(
        self,
        points: Sequence[RatingTrendPoint],
        player_info: PlayerMaiInfo,
        *,
        detailed: bool = False,
        provider: Optional[str] = None,
    ) -> bytes:
        """
        渲染玩家 DX Rating 趋势
        """
        await self._validate_profile_resources(player_info)

        return await render_rating_trend(player_info, points, detailed=detailed, provider=provider)

    async def render_mai_analysis(
        self,
        player_info: PlayerMaiInfo,
        strength: PlayerStrength,
        scores: Sequence[PlayerMaiScore] = (),
        *,
        provider: Optional[str] = None,
    ) -> bytes:
        """
        渲染舞萌 DX 独立成分分析卡（B100）
        """
        await self._validate_profile_resources(player_info)
        return await render_analysis(player_info, strength, scores, provider=provider)


class ChuPicRenderer:
    def __init__(self, static_dir: Optional[str] = None) -> None:
        self.static_dir = Path(static_dir or config.static_resource_path)

    async def _ensure_cover(self, song_id: int) -> None:
        """确保中二节奏封面资源存在，不存在则从 LXNS 下载。"""
        cover = CHU_COVER_DIR / f"{song_id}.png"
        if _file_ready(cover):
            return
        logger.debug(f"中二乐曲 {song_id} 封面不存在，尝试下载...")
        await _safe_download(download_chu_jacket(str(song_id)), f"中二乐曲 {song_id} 封面")

    def _build_player_coros(self, player_info: Optional[PlayerChuInfo]) -> list[Coroutine[Any, Any, Any]]:
        coros: list[Coroutine[Any, Any, Any]] = [ensure_main_font()]
        if player_info is None:
            return coros

        character_id = player_info.character_id if player_info.character_id is not None else CHU_DEFAULT_CHARACTER_ID
        icon = CHU_ICON_DIR / f"{character_id}.png"
        has_legacy_char = character_id == CHU_DEFAULT_CHARACTER_ID and _file_ready(
            CHU_ICON_DIR / "CHU_UI_Character_0000_00_02.png"
        )
        if not _file_ready(icon) and not has_legacy_char:
            logger.debug(f"角色图标 {character_id} 不存在，加入预取队列...")
            coros.append(_safe_download(download_chu_icon(str(character_id)), f"角色图标 {character_id}"))

        if player_info.name_plate_id:
            plate_id = player_info.name_plate_id
            plate = CHU_PLATE_DIR / f"{plate_id}.png"
            if not _file_ready(plate):
                logger.debug(f"名牌版 {plate_id} 不存在，加入预取队列...")
                coros.append(_safe_download(download_chu_plate(str(plate_id)), f"名牌版 {plate_id}"))

        return coros

    def _build_cover_coros(self, song_ids: Iterable[int]) -> list[Coroutine[Any, Any, Any]]:
        unique_ids = dict.fromkeys(song_ids)
        coros: list[Coroutine[Any, Any, Any]] = []
        for song_id in unique_ids:
            if not _file_ready(CHU_COVER_DIR / f"{song_id}.png"):
                coros.append(_safe_download(download_chu_jacket(str(song_id)), f"中二乐曲 {song_id} 封面"))
        return coros

    async def _prefetch_assets(
        self,
        player_info: Optional[PlayerChuInfo],
        song_ids: Iterable[int] = (),
        *,
        label: str,
    ) -> None:
        coros = self._build_player_coros(player_info) + self._build_cover_coros(song_ids)
        await prefetch_resources(coros, label=label)

    async def _validate_player_resources(self, player_info: PlayerChuInfo) -> None:
        """确保主字体及玩家相关资源存在（角色图标/名牌版，未配置时拉取默认角色 ID 0）。"""
        await asyncio.gather(*self._build_player_coros(player_info))

    async def render_chu_bests(self, player_info: PlayerChuInfo, bests: PlayerChuBests) -> bytes:
        """
        渲染中二节奏 Best 30 + Selection 10 + New 20

        :param player_info: 玩家信息
        :param bests: Best 30 + Selection 10 + New 20 数据
        :return: PNG 图片字节流
        """
        all_scores = bests.bests + bests.selections + bests.new_bests
        await self._prefetch_assets(
            player_info,
            (score.song_id for score in all_scores),
            label="中二 B30 资源预取",
        )

        return await render_chu_bests_png(player_info, bests)

    async def render_chu_player_scores(
        self,
        scores: list[PlayerChuScore],
        player_info: PlayerChuInfo,
        title: Optional[str] = None,
        provider: str = "lxns",
    ) -> bytes:
        """
        渲染玩家具体成绩图
        """
        await self._prefetch_assets(
            player_info,
            (score.song_id for score in scores[:50]),
            label="中二成绩列表资源预取",
        )

        return await render_chu_scorelist(player_info, scores, title or "PLAYER SCORES", provider=provider)

    async def render_chu_player_song_info(
        self,
        song: ChuSong,
        scores: Optional[Sequence[PlayerChuScore]] = None,
        *,
        aliases: Sequence[str] = (),
        provider: Optional[str] = None,
        sync_date: Optional[str] = None,
    ) -> bytes:
        """
        渲染中二节奏单曲详情与游玩成绩合并卡
        """
        await self._prefetch_assets(None, (song.id,), label="中二单曲资源预取")
        return await render_chu_song(
            song,
            scores,
            aliases=aliases,
            provider=provider,
            sync_date=sync_date,
        )
