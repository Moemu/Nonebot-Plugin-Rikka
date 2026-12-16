from abc import ABC, abstractmethod
from typing import Any, ClassVar, Generic, Optional, Type, TypeVar

from aiohttp import ClientResponseError, ClientSession, ClientTimeout
from nonebot_plugin_orm import async_scoped_session

from ._schema import PlayerMaiB50, PlayerMaiInfo, PlayerMaiScore, SongType

P = TypeVar("P")


class PlayerNotBoundError(ValueError):
    """用户未绑定对应查分器或缺少所需个人鉴权凭证。"""


class BaseScoreProvider(ABC, Generic[P]):
    provider: str
    """查分器名称"""

    base_url: str
    """查分器的 API 接口"""

    ParamsType: ClassVar[Type[Any]]

    def __init__(self) -> None:
        self._session: Optional[ClientSession] = None

    async def _get_session(self) -> ClientSession:
        """获取或创建共享的 aiohttp 会话"""
        if self._session is None or self._session.closed:
            self._session = ClientSession(timeout=ClientTimeout(total=60))
        return self._session

    def _build_headers(self, auth_token: Optional[str]) -> dict[str, str]:
        """构造请求头，子类可覆盖以适配不同鉴权字段。"""
        return {"Authorization": auth_token} if auth_token else {}

    @staticmethod
    def _map_http_error(e: ClientResponseError, url: str) -> Exception:
        if e.status in (401, 403):
            return PermissionError(f"鉴权失败: {e.status} {url}")
        if e.status == 404:
            return LookupError(f"未找到资源: {url}")
        if e.status == 429:
            return RuntimeError("请求过于频繁(429): 请稍后重试")
        return e

    async def _get_resp(
        self,
        endpoint: str,
        auth_token: Optional[str] = None,
        query_params: Optional[dict[str, Any]] = None,
    ) -> Any:
        """发起 GET 请求，自动拼接 URL 并附带鉴权。"""
        session = await self._get_session()
        headers = self._build_headers(auth_token)
        url = f"{self.base_url.rstrip('/')}/{endpoint.lstrip('/')}" if endpoint else self.base_url.rstrip("/")
        try:
            async with session.get(url, headers=headers, params=query_params) as resp:
                resp.raise_for_status()
                return await resp.json()
        except ClientResponseError as e:
            mapped = self._map_http_error(e, url)
            if mapped is e:
                raise
            raise mapped from e

    async def _post_resp(self, endpoint: str, params: Optional[Any] = None, auth_token: Optional[str] = None) -> Any:
        """发起 POST 请求，自动拼接 URL 并附带鉴权。"""
        session = await self._get_session()
        headers = self._build_headers(auth_token)
        url = f"{self.base_url.rstrip('/')}/{endpoint.lstrip('/')}" if endpoint else self.base_url.rstrip("/")
        try:
            async with session.post(url, headers=headers, json=params) as resp:
                resp.raise_for_status()
                return await resp.json()
        except ClientResponseError as e:
            mapped = self._map_http_error(e, url)
            if mapped is e:
                raise
            raise mapped from e

    async def close(self):
        """手动关闭 session"""
        if self._session and not self._session.closed:
            await self._session.close()

    @abstractmethod
    async def resolve_params(
        self,
        session: async_scoped_session,
        user_id: str,
        *,
        require_full_scores: bool = False,
    ) -> P:
        """根据用户绑定情况解析查分器所需的鉴权参数。"""
        raise NotImplementedError

    @abstractmethod
    async def fetch_player_info(self, params: P) -> PlayerMaiInfo:
        raise NotImplementedError

    @abstractmethod
    async def fetch_player_b50(self, params: P) -> PlayerMaiB50:
        raise NotImplementedError

    @abstractmethod
    async def fetch_player_scores(self, params: P) -> list[PlayerMaiScore]:
        """获取玩家完整游玩记录。"""
        raise NotImplementedError

    @abstractmethod
    async def fetch_player_song_scores(self, params: P, song_id: int, song_type: SongType) -> list[PlayerMaiScore]:
        """获取玩家指定乐曲与谱面类型的各难度成绩。"""
        raise NotImplementedError

    async def fetch_player_ap50(self, params: P) -> PlayerMaiB50:
        """基于完整游玩记录计算玩家 AP 50。"""
        from ...database import MaiSongORM
        from ._service import compute_ap50_from_scores

        scores = await self.fetch_player_scores(params)
        return compute_ap50_from_scores(scores, MaiSongORM._cache)
