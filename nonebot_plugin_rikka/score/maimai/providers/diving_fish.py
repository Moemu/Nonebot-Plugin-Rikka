from __future__ import annotations

import asyncio
import hashlib
import time
from dataclasses import dataclass, replace
from typing import Any, Literal, Optional, TypedDict

from aiohttp import ClientError, ClientResponseError
from async_lru import alru_cache
from nonebot import logger
from nonebot_plugin_alconna import UniMessage
from nonebot_plugin_orm import async_scoped_session, get_scoped_session

from ....config import config
from ....database import MaiSongORM, UserBindInfoORM
from ....updater.songs import update_maimai_song_database
from .._base import BaseScoreProvider, PlayerNotBoundError
from .._schema import (
    PlayerMaiB50,
    PlayerMaiInfo,
    PlayerMaiScore,
    ScoreFCType,
    ScoreFSType,
    ScoreRateType,
    SongDifficulty,
    SongType,
)
from .._service import compute_b50_from_scores, enrich_scores_metadata

# 水鱼查分器的成绩状态转换
COMBO_ID_TO_NAME = ["", "fc", "fcp", "ap", "app"]
SYNC_ID_TO_NAME = ["", "fs", "fsp", "fsd", "fsdp", "sync"]

DIVINGFISH_SCOPE = "prober.profile.read prober.records.read prober.records.write"


class DivingFishCharts(TypedDict):
    sd: list[dict[str, Any]]
    dx: list[dict[str, Any]]


class DivingFishBest50Response(TypedDict):
    additional_rating: int
    """段位信息"""
    charts: DivingFishCharts
    nickname: str
    """用户的昵称"""
    plate: str
    """用户的牌子信息"""
    rating: int
    user_general_data: None
    """占位符"""
    username: str
    """水鱼用户名"""


class DivingFishPlayerRecordsResponse(TypedDict):
    additional_rating: int
    """段位信息"""
    records: list[dict[str, Any]]
    nickname: str
    """用户的昵称"""
    plate: str
    """用户的牌子信息"""
    rating: int
    username: str
    """水鱼用户名"""


class DivingFishRecord(TypedDict):
    achievements: float
    title: str
    type: str  # "SD" or "DX"
    level_index: int
    fc: str  # "" | "fc" | "fcp" | "ap" | "app"
    fs: str  # "" | "fs" | "fsp" | "fsd" | "fsdp" | "sync"
    dxScore: int


@dataclass(frozen=True)
class DivingFishParams:
    user_id: str


class DivingFishScoreProvider(BaseScoreProvider[DivingFishParams]):
    provider = "diving-fish"
    auth_url = "https://auth.diving-fish.com"
    base_url = "https://www.diving-fish.com/api/maimaidxprober/"
    ParamsType = DivingFishParams

    def __init__(self) -> None:
        super().__init__()
        # subject_ref -> (access_token, monotonic_expire_at)
        self._token_cache: dict[str, tuple[str, float]] = {}

    def _build_headers(self, auth_token: Optional[str]) -> dict[str, str]:
        """构造请求头，使用 OAuth Bearer Token。"""
        return {"Authorization": f"Bearer {auth_token}"} if auth_token else {}

    @staticmethod
    def is_configured() -> bool:
        return bool(config.divingfish_client_id and config.divingfish_client_secret)

    @classmethod
    def check_divingfish_configure(cls) -> None:
        if cls.is_configured():
            return
        raise ValueError("Bot 未配置水鱼 OAuth，请联系管理员")

    @staticmethod
    def subject_ref(user_id: str) -> str:
        return hashlib.sha256(f"{config.divingfish_client_id}:{user_id}".encode()).hexdigest()

    @staticmethod
    def mask_user(user_id: str) -> str:
        return f"User {user_id[:2]}****{user_id[-2:]}" if len(user_id) > 4 else "User ****"

    def _get_cached_token(self, subject: str) -> Optional[str]:
        cached = self._token_cache.get(subject)
        if cached is None:
            return None
        token, expire_at = cached
        if time.monotonic() >= expire_at:
            self._token_cache.pop(subject, None)
            return None
        return token

    def _set_cached_token(self, subject: str, token: str, expires_in: int) -> None:
        ttl = max(int(expires_in) - 30, 0)
        if ttl > 0:
            self._token_cache[subject] = (token, time.monotonic() + ttl)

    def _invalidate_token(self, user_id: str) -> None:
        self._token_cache.pop(self.subject_ref(user_id), None)

    async def poll(self, device_code: str, interval: int = 5, timeout: int = 600) -> dict[str, Any]:
        session = await self._get_session()
        deadline = time.monotonic() + timeout

        while time.monotonic() < deadline:
            await asyncio.sleep(interval)
            async with session.post(
                f"{self.auth_url}/oauth/token",
                data={
                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                    "device_code": device_code,
                    "client_id": config.divingfish_client_id,
                    "client_secret": config.divingfish_client_secret,
                },
            ) as response:
                data: dict[str, Any] = await response.json()
                if response.status == 200:
                    return data

                error = data.get("error")
                if error == "authorization_pending":
                    continue
                if error == "slow_down":
                    interval += 5
                    continue
                raise RuntimeError(f"绑定失败: {error}")  # access_denied / expired_token
        raise TimeoutError("用户未在有效期内完成绑定")

    async def start_binding(self, user_id: str) -> None:
        """向用户发起一次水鱼 OAuth 绑定。"""
        self.check_divingfish_configure()
        session = await self._get_session()

        async with session.post(
            f"{self.auth_url}/oauth/device_authorization",
            data={
                "client_id": config.divingfish_client_id,
                "client_secret": config.divingfish_client_secret,
                "scope": DIVINGFISH_SCOPE,
                "subject_ref": self.subject_ref(user_id),
                "binding_label": self.mask_user(user_id),
            },
        ) as response:
            response.raise_for_status()
            data: dict[str, Any] = await response.json()

        await UniMessage(f"请进入以下链接完成绑定: {data['verification_uri_complete']} (10 分钟内有效)").send()

        await self.poll(data["device_code"])
        self._invalidate_token(user_id)
        self.invalidate_records_cache(user_id)

    async def access_token(self, user_id: str, *, allow_interactive_bind: bool = True) -> str:
        self.check_divingfish_configure()

        subject = self.subject_ref(user_id)
        cached = self._get_cached_token(subject)
        if cached:
            return cached

        session = await self._get_session()
        async with session.post(
            f"{self.auth_url}/oauth/token",
            data={
                "grant_type": "urn:diving-fish:params:oauth:grant-type:on-behalf-of",
                "client_id": config.divingfish_client_id,
                "client_secret": config.divingfish_client_secret,
                "subject": f"ref:{subject}",
                "scope": DIVINGFISH_SCOPE,
            },
        ) as response:
            data: dict[str, Any] = await response.json()

            if response.status == 400 and data.get("error") == "consent_required":
                if allow_interactive_bind:
                    await self.start_binding(user_id)
                    return await self.access_token(user_id, allow_interactive_bind=False)
                raise PermissionError("水鱼 OAuth 授权已失效或未授权，请重新使用 .bind divingfish 绑定")

            if response.status == 429:
                raise RuntimeError("水鱼 OAuth 请求过于频繁(429): 请稍后重试")

            if response.status != 200:
                error_desc = data.get("error_description") or data.get("error") or f"HTTP {response.status}"
                raise PermissionError(f"获取水鱼 OAuth 令牌失败: {error_desc}")

        token = str(data["access_token"])
        expires_in = int(data.get("expires_in", 300))
        self._set_cached_token(subject, token, expires_in)
        return token

    async def _request_bearer(
        self,
        user_id: str,
        method: Literal["GET", "POST"],
        endpoint: str,
        *,
        json_body: Optional[Any] = None,
    ) -> Any:
        """携带 OAuth Bearer Token 请求水鱼接口，遇到 401 时刷新令牌并重试一次。"""
        session = await self._get_session()
        url = f"{self.base_url.rstrip('/')}/{endpoint.lstrip('/')}"

        for attempt in range(2):
            token = await self.access_token(user_id)
            headers = self._build_headers(token)
            try:
                async with session.request(method, url, headers=headers, json=json_body) as resp:
                    if resp.status == 401 and attempt == 0:
                        self._invalidate_token(user_id)
                        continue
                    resp.raise_for_status()
                    return await resp.json()
            except ClientResponseError as e:
                mapped = self._map_http_error(e, url)
                if mapped is e:
                    raise
                raise mapped from e

        raise PermissionError(f"水鱼查分器鉴权失败: {url}")

    @staticmethod
    def _score_unpack(raw_score: dict[str, Any]) -> PlayerMaiScore:
        raw_id = int(raw_score["song_id"])
        raw_type = str(raw_score.get("type") or "").upper()
        if raw_id >= 100000:
            song_type = SongType.UTAGE
            song_id = raw_id
        elif raw_type == "DX" or raw_id >= 10000:
            song_type = SongType.DX
            song_id = raw_id % 10000
        else:
            song_type = SongType.STANDARD
            song_id = raw_id % 10000

        fc_raw = raw_score.get("fc")
        fs_raw = raw_score.get("fs")

        return PlayerMaiScore(
            song_id=song_id,
            song_name=str(raw_score.get("title") or ""),
            song_type=song_type,
            song_level=str(raw_score.get("level") or ""),
            song_difficulty=SongDifficulty(int(raw_score["level_index"])),
            achievements=float(raw_score.get("achievements") or 0.0),
            dx_score=int(raw_score.get("dxScore") or 0),
            dx_star=0,  # 由本地曲库物量补充计算
            dx_rating=float(raw_score.get("ra") or 0.0),
            rate=ScoreRateType(str(raw_score["rate"]).lower()),
            fc=ScoreFCType(str(fc_raw).lower()) if fc_raw else None,
            fs=ScoreFSType(str(fs_raw).lower()) if fs_raw else None,
        )

    async def resolve_params(
        self,
        session: async_scoped_session,
        user_id: str,
        *,
        require_full_scores: bool = False,
    ) -> DivingFishParams:
        del require_full_scores  # 水鱼 OAuth 统一可访问全量记录
        self.check_divingfish_configure()
        bind_info = await UserBindInfoORM.get_user_bind_info(session, user_id)
        if not bind_info or not bind_info.diving_fish_oauth:
            raise PlayerNotBoundError("你还未绑定水鱼查分器，请使用 .bind divingfish 进行绑定！")
        return DivingFishParams(user_id=user_id)

    @alru_cache(maxsize=128, ttl=10 * 60)
    async def _fetch_player_records_cached(self, user_id: str) -> DivingFishPlayerRecordsResponse:
        return await self._request_bearer(user_id, "GET", "player/records")

    def invalidate_records_cache(self, user_id: str) -> None:
        """上传或重新绑定后清除指定用户的水鱼记录缓存。"""
        self._fetch_player_records_cached.cache_invalidate(user_id)

    async def fetch_player_records(self, params: DivingFishParams) -> DivingFishPlayerRecordsResponse:
        """获取玩家完整游玩记录（带 10 分钟内存缓存）。"""
        return await self._fetch_player_records_cached(params.user_id)

    async def fetch_player_info(self, params: DivingFishParams) -> PlayerMaiInfo:
        """获取玩家信息（水鱼不支持收藏品信息）。"""
        data = await self.fetch_player_records(params)
        return PlayerMaiInfo(name=str(data["nickname"]), rating=int(data["rating"]))

    async def fetch_player_scores(self, params: DivingFishParams) -> list[PlayerMaiScore]:
        """获取玩家完整成绩，并用本地曲库补全 DX 星级与定数。"""
        data = await self.fetch_player_records(params)
        unpacked = [self._score_unpack(raw) for raw in data.get("records", [])]
        enriched = enrich_scores_metadata(unpacked, MaiSongORM._cache)
        return [replace(score) for score in enriched]

    async def fetch_player_b50(self, params: DivingFishParams) -> PlayerMaiB50:
        """基于 OAuth 全量游玩记录本地计算 Best 50（旧版本 B35 + 现版本 B15）。"""
        scores = await self.fetch_player_scores(params)
        return compute_b50_from_scores(scores, MaiSongORM._cache)

    async def fetch_player_song_scores(
        self,
        params: DivingFishParams,
        song_id: int,
        song_type: SongType,
    ) -> list[PlayerMaiScore]:
        """通过水鱼单曲接口获取玩家在指定乐曲与谱面类型下的各难度成绩。"""
        base_id = song_id % 10000 if song_type != SongType.UTAGE else song_id
        df_music_id = base_id + 10000 if song_type == SongType.DX else base_id
        data: dict[str, list[dict[str, Any]]] = await self._request_bearer(
            params.user_id,
            "POST",
            "player/record",
            json_body={"music_id": [df_music_id]},
        )
        raw_scores = [record for records in data.values() for record in records]
        unpacked = [self._score_unpack(raw) for raw in raw_scores]
        filtered = [score for score in unpacked if score.song_type == song_type]
        return enrich_scores_metadata(filtered, MaiSongORM._cache)

    @staticmethod
    def _get_song_title(music_id: int) -> Optional[str]:
        """根据 musicId 获取曲名。"""
        base_id = music_id - 10000 if music_id >= 10000 else music_id
        song = MaiSongORM.get_song_sync(base_id)
        return song.title if song else None

    async def convert_to_diving_fish_format(
        self,
        scores: list[dict[str, Any]],
    ) -> list[DivingFishRecord]:
        """将 UserMusicDetail 列表转换为水鱼查分器格式。"""
        df_list: list[DivingFishRecord] = []
        send_warning_message = False
        updated = False
        for score in scores:
            music_id = score["musicId"]

            # 跳过很多万以上的 ID (通常是宴谱或其他特殊谱面)
            if music_id >= 100000 or music_id == 11407:
                continue

            title = self._get_song_title(music_id)

            if not title and not updated:
                db_session = get_scoped_session()
                logger.debug("发现未跟踪的曲目，自动进行同步中...")
                count = await update_maimai_song_database(db_session)
                logger.info(f"自动更新了 {count} 条曲目")
                updated = True
                title = self._get_song_title(music_id)

            if not title:
                logger.warning(f"未知曲目 ID: {music_id}, 已跳过")
                if not send_warning_message:
                    await UniMessage(
                        f"导入过程中发现了未知曲目: {music_id} 等，部分成绩可能丢失请联系管理员更新数据库"
                    ).send()
                    send_warning_message = True
                continue

            notes_type = "DX" if music_id >= 10000 else "SD"

            try:
                combo_status = score["comboStatus"]
                sync_status = score["syncStatus"]

                fc_str = COMBO_ID_TO_NAME[combo_status] if 0 <= combo_status < len(COMBO_ID_TO_NAME) else ""
                fs_str = SYNC_ID_TO_NAME[sync_status] if 0 <= sync_status < len(SYNC_ID_TO_NAME) else ""

                entry: DivingFishRecord = {
                    "achievements": score["achievement"] / 10000.0,
                    "title": title,
                    "type": notes_type,
                    "level_index": score["level"],
                    "fc": fc_str,
                    "fs": fs_str,
                    "dxScore": score["deluxscoreMax"],
                }
                df_list.append(entry)
            except Exception as e:
                logger.error(f"转换成绩出错 (MusicId: {music_id}): {e}")
                continue

        return df_list

    async def upload_to_diving_fish(self, params: DivingFishParams, payload: list[DivingFishRecord]) -> None:
        """上传成绩到水鱼查分器，成功后失效该用户本地成绩缓存。"""
        logger.info(f"准备上传 {len(payload)} 条记录到水鱼查分器...")
        try:
            await self._request_bearer(
                params.user_id,
                "POST",
                "player/update_records",
                json_body=payload,
            )
            self.invalidate_records_cache(params.user_id)
            logger.info("水鱼查分器上传成功！")
        except ClientError as e:
            logger.error(f"水鱼查分器连接失败: {e}")
            raise
