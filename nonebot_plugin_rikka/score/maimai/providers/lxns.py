from __future__ import annotations

import asyncio
from dataclasses import dataclass, fields, replace
from typing import Any, Optional, TypedDict, cast

from aiohttp import ClientResponseError
from async_lru import alru_cache
from nonebot import logger
from nonebot_plugin_orm import async_scoped_session

from ....config import config
from ....constants import MAI_VERSION_MAP
from ....database import MaiSongORM, UserBindInfoORM
from .._base import BaseScoreProvider, PlayerNotBoundError
from .._schema import (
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
from .._service import enrich_scores_metadata


class LXNSBest50Response(TypedDict):
    standard_total: int
    dx_total: int
    standard: list[dict[str, Any]]
    dx: list[dict[str, Any]]


class LXNSRatingTrend(TypedDict):
    total: int
    standard_total: int
    dx_total: int
    date: str
    version: int
    """这条记录所属的游戏版本号，由 ``fetch_player_trend`` 合并各版本结果时补上。"""


@dataclass(frozen=True)
class LXNSParams:
    friend_code: Optional[str] = None
    qq: Optional[str] = None
    user_token: Optional[str] = None


_TROPHY_COLOR_MAP: dict[str, TrophyColor] = {c.value.lower(): c for c in TrophyColor}


class LXNSScoreProvider(BaseScoreProvider[LXNSParams]):
    provider = "lxns"
    base_url = "https://maimai.lxns.net/api/v0/maimai/player"
    user_base_url = "https://maimai.lxns.net/api/v0/user/maimai/player"
    _developer_api_key = config.lxns_developer_api_key

    ParamsType = LXNSParams

    async def _get_resp_by_user_token(
        self,
        endpoint: str,
        user_token: str,
        query_params: Optional[dict[str, Any]] = None,
    ) -> Any:
        """通过个人 API Key 发起 GET 请求。"""
        session = await self._get_session()
        headers = {"X-User-Token": user_token} if user_token else {}
        url = f"{self.user_base_url.rstrip('/')}/{endpoint.lstrip('/')}" if endpoint else self.user_base_url.rstrip("/")
        try:
            async with session.get(url, headers=headers, params=query_params) as resp:
                resp.raise_for_status()
                return await resp.json()
        except ClientResponseError as e:
            mapped = self._map_http_error(e, url)
            if mapped is e:
                raise
            raise mapped from e

    @staticmethod
    def _score_unpack(raw_score: dict[str, Any]) -> PlayerMaiScore:
        raw_id = int(raw_score["id"])
        song_type = SongType(str(raw_score["type"]).lower())
        song_id = raw_id if song_type == SongType.UTAGE else raw_id % 10000

        return PlayerMaiScore(
            song_id=song_id,
            song_name=str(raw_score.get("song_name") or raw_score.get("title") or ""),
            song_type=song_type,
            song_level=str(raw_score.get("level") or ""),
            song_difficulty=SongDifficulty(int(raw_score["level_index"])),
            achievements=float(raw_score.get("achievements") or 0.0),
            dx_score=int(raw_score.get("dx_score") or 0),
            dx_star=int(raw_score.get("dx_star") or 0),
            dx_rating=float(raw_score.get("dx_rating") or 0.0),
            rate=ScoreRateType(str(raw_score["rate"]).lower()),
            fc=ScoreFCType(str(raw_score["fc"]).lower()) if raw_score.get("fc") else None,
            fs=ScoreFSType(str(raw_score["fs"]).lower()) if raw_score.get("fs") else None,
            play_count=raw_score.get("play_count"),
        )

    @staticmethod
    def _unpack_collection(raw_item: dict[str, Any]) -> PlayerMaiCollection:
        valid_keys = {f.name for f in fields(PlayerMaiCollection)}
        return PlayerMaiCollection(**{k: v for k, v in raw_item.items() if k in valid_keys})

    @staticmethod
    def _unpack_trophy(raw_item: dict[str, Any]) -> PlayerMaiTrophy:
        raw_color = str(raw_item.get("color") or "Normal").lower()
        color = _TROPHY_COLOR_MAP.get(raw_color, TrophyColor.NORMAL)
        return PlayerMaiTrophy(
            id=int(raw_item["id"]),
            name=str(raw_item.get("name") or ""),
            color=color,
            description=raw_item.get("description"),
            genre=raw_item.get("genre"),
        )

    @classmethod
    def _info_unpack(cls, raw_info: dict[str, Any]) -> PlayerMaiInfo:
        trophy_raw = raw_info.get("trophy")
        icon_raw = raw_info.get("icon")
        plate_raw = raw_info.get("name_plate")
        frame_raw = raw_info.get("frame")
        friend_code = raw_info.get("friend_code")

        return PlayerMaiInfo(
            name=str(raw_info["name"]),
            rating=int(raw_info.get("rating") or 0),
            course_rank=int(raw_info.get("course_rank") or 0),
            class_rank=int(raw_info.get("class_rank") or 0),
            friend_code=str(friend_code) if friend_code is not None else None,
            trophy=cls._unpack_trophy(trophy_raw) if trophy_raw else None,
            icon=cls._unpack_collection(icon_raw) if icon_raw else None,
            name_plate=cls._unpack_collection(plate_raw) if plate_raw else None,
            frame=cls._unpack_collection(frame_raw) if frame_raw else None,
            upload_time=raw_info.get("upload_time"),
        )

    async def _get_friend_code(self, params: LXNSParams) -> str:
        """自动推断好友码。"""
        if params.friend_code:
            return params.friend_code
        if params.qq:
            info = await self.fetch_player_info_by_qq(params.qq)
            if info.friend_code:
                return info.friend_code
        if params.user_token:
            info = await self.fetch_player_info_by_user_token(params.user_token)
            if info.friend_code:
                return info.friend_code
        raise PlayerNotBoundError("无法自动获取好友码，请先使用 .bind lxns 绑定落雪查分器")

    async def resolve_params(
        self,
        session: async_scoped_session,
        user_id: str,
        *,
        require_full_scores: bool = False,
    ) -> LXNSParams:
        bind_info = await UserBindInfoORM.get_user_bind_info(session, user_id)

        if require_full_scores:
            if not bind_info or not bind_info.lxns_api_key:
                raise PlayerNotBoundError("你还没有绑定落雪查分器喵，请先用 .bind lxns 绑定一个查分器谢谢喵")
            return LXNSParams(
                friend_code=bind_info.mai_friend_code or None,
                qq=user_id if user_id.isdigit() else None,
                user_token=bind_info.lxns_api_key,
            )

        if bind_info and bind_info.mai_friend_code:
            return LXNSParams(
                friend_code=bind_info.mai_friend_code,
                user_token=bind_info.lxns_api_key or None,
            )

        if bind_info and bind_info.lxns_api_key:
            return LXNSParams(user_token=bind_info.lxns_api_key)

        if user_id.isdigit() and self._developer_api_key:
            logger.debug(f"[{user_id}] 数据库中不存在落雪绑定数据，尝试通过 QQ 请求玩家好友码")
            try:
                player_info = await self.fetch_player_info_by_qq(user_id)
                if player_info.friend_code:
                    return LXNSParams(friend_code=player_info.friend_code, qq=user_id)
            except (LookupError, PermissionError, ClientResponseError) as exc:
                logger.warning(f"[{user_id}] 无法通过 QQ 号请求落雪玩家数据: {exc}")

        raise PlayerNotBoundError("你还未绑定查分器，请使用 .bind 指令进行绑定！")

    async def fetch_player_info(self, params: LXNSParams) -> PlayerMaiInfo:
        if self._developer_api_key and params.friend_code:
            data = await self._get_resp(params.friend_code, self._developer_api_key)
            return self._info_unpack(data["data"])

        if params.user_token:
            return await self.fetch_player_info_by_user_token(params.user_token)

        if self._developer_api_key and params.qq:
            return await self.fetch_player_info_by_qq(params.qq)

        raise PlayerNotBoundError("缺少有效的落雪查分器鉴权信息，请先绑定落雪查分器")

    async def fetch_player_info_by_user_token(self, auth_token: str) -> PlayerMaiInfo:
        data = await self._get_resp_by_user_token("", auth_token)
        return self._info_unpack(data["data"])

    async def fetch_player_info_by_qq(self, qq: str) -> PlayerMaiInfo:
        data = await self._get_resp(f"qq/{qq}", self._developer_api_key)
        return self._info_unpack(data["data"])

    async def fetch_player_b50(self, params: LXNSParams) -> PlayerMaiB50:
        if self._developer_api_key and (params.friend_code or params.qq):
            friend_code = await self._get_friend_code(params)
            response = await self._get_resp(f"{friend_code}/bests", self._developer_api_key)
        elif params.user_token:
            response = await self._get_resp_by_user_token("bests", params.user_token)
        else:
            raise PlayerNotBoundError("缺少有效的落雪查分器鉴权信息，请先绑定落雪查分器")

        data: LXNSBest50Response = response.get("data", response)
        standard_scores = enrich_scores_metadata(
            [self._score_unpack(raw) for raw in data.get("standard", [])],
            MaiSongORM._cache,
        )
        dx_scores = enrich_scores_metadata(
            [self._score_unpack(raw) for raw in data.get("dx", [])],
            MaiSongORM._cache,
        )

        return PlayerMaiB50(standard=standard_scores, dx=dx_scores)

    @alru_cache(maxsize=128, ttl=10 * 60)
    async def _fetch_player_scores_by_token(self, user_token: str) -> list[PlayerMaiScore]:
        response = await self._get_resp_by_user_token("scores", user_token)
        raw_scores: list[dict[str, Any]] = response.get("data", response)
        unpacked = [self._score_unpack(raw) for raw in raw_scores]
        return enrich_scores_metadata(unpacked, MaiSongORM._cache)

    def invalidate_scores_cache(self, user_token: str) -> None:
        """上传成绩后清除指定用户的全量成绩缓存。"""
        self._fetch_player_scores_by_token.cache_invalidate(user_token)

    async def fetch_player_scores(self, params: LXNSParams) -> list[PlayerMaiScore]:
        """获取玩家完整成绩（落雪完整成绩必须使用个人 API 密钥）。"""
        if not params.user_token:
            raise PlayerNotBoundError("此功能需要获取完整游玩记录，请先使用 .bind lxns 绑定落雪个人 API 密钥")

        cached = await self._fetch_player_scores_by_token(params.user_token)
        # 返回浅拷贝，避免调用方就地修改 play_count / dx_rating 污染缓存
        return [replace(score) for score in cached]

    async def fetch_player_song_scores(
        self,
        params: LXNSParams,
        song_id: int,
        song_type: SongType,
    ) -> list[PlayerMaiScore]:
        """获取玩家单曲各难度最佳成绩。"""
        query = {"song_id": song_id, "song_type": song_type.value}
        if self._developer_api_key and (params.friend_code or params.qq):
            friend_code = await self._get_friend_code(params)
            response = await self._get_resp(f"{friend_code}/bests", self._developer_api_key, query_params=query)
        elif params.user_token:
            response = await self._get_resp_by_user_token("bests", params.user_token, query_params=query)
        else:
            raise PlayerNotBoundError("缺少有效的落雪查分器鉴权信息，请先绑定落雪查分器")

        raw_scores: list[dict[str, Any]] = response.get("data", response) or []
        unpacked = [self._score_unpack(raw) for raw in raw_scores]
        filtered = [score for score in unpacked if score.song_type == song_type]
        return enrich_scores_metadata(filtered, MaiSongORM._cache)

    async def fetch_player_r50(self, friend_code: str) -> list[PlayerMaiScore]:
        """获取玩家 Recent 50。"""
        endpoint = f"{friend_code}/recents"
        response = await self._get_resp(endpoint, self._developer_api_key)
        data: list[dict[str, Any]] = response.get("data", response)
        scores = [self._score_unpack(raw) for raw in data]
        return enrich_scores_metadata(scores, MaiSongORM._cache)

    @alru_cache(maxsize=128, ttl=10 * 60)
    async def _fetch_player_trend_all(self, friend_code: str) -> list[LXNSRatingTrend]:
        """并发拉取全部舞萌 DX 版本的趋势并合并；额外并发拉一次不带 version 的服务端默认最新版兜底。"""
        versions = [code * 100 for code in sorted(MAI_VERSION_MAP) if code >= 200]
        requests = [
            self._get_resp(f"{friend_code}/trend", self._developer_api_key, query_params={"version": version})
            for version in versions
        ]
        # 不带 version 参数由服务端返回当前最新版本，防止 MAI_VERSION_MAP 未及时更新时漏掉最新记录
        requests.append(self._get_resp(f"{friend_code}/trend", self._developer_api_key))
        chunks = await asyncio.gather(*requests, return_exceptions=True)

        # 服务端默认现版本排在最后：它失败说明是鉴权或网络问题，原样抛出；旧版本失败只是少一段历史
        latest_chunk = chunks[-1]
        if isinstance(latest_chunk, BaseException):
            raise latest_chunk

        merged: list[LXNSRatingTrend] = []
        seen_dates: set[str] = set()
        for version, chunk in zip(versions, chunks[:-1]):
            if isinstance(chunk, BaseException):
                logger.warning(f"获取落雪 {version} 版本的 Rating 趋势失败: {chunk}")
                continue
            records = chunk.get("data", chunk) if isinstance(chunk, dict) else chunk
            for item in records or []:
                seen_dates.add(str(item.get("date", "")))
                merged.append(cast(LXNSRatingTrend, {**item, "version": version}))

        latest_records = latest_chunk.get("data", latest_chunk) if isinstance(latest_chunk, dict) else latest_chunk
        unmapped_version = versions[-1] + 500
        for item in latest_records or []:
            if str(item.get("date", "")) not in seen_dates:
                merged.append(cast(LXNSRatingTrend, {**item, "version": unmapped_version}))
        return merged

    async def fetch_player_trend(self, friend_code: str) -> list[LXNSRatingTrend]:
        """获取玩家全部版本的 DX Rating 趋势（缓存 10 分钟）。"""
        return await self._fetch_player_trend_all(friend_code)
