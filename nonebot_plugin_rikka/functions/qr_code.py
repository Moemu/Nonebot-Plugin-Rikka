from __future__ import annotations

import asyncio
from pathlib import Path

import cv2
import httpx
import numpy as np
from nonebot import logger
from nonebot.adapters import Bot, Event
from nonebot_plugin_alconna import UniMessage
from nonebot_plugin_alconna.uniseg import Image as UniImage
from nonebot_plugin_alconna.uniseg.tools import image_fetch

from ..constants import USER_AGENT


def decode_qr_code(image_bytes: bytes) -> str | None:
    """解码图片中的第一个二维码，无法识别时返回 None。"""

    image = cv2.imdecode(np.frombuffer(image_bytes, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        return None

    content, _, _ = cv2.QRCodeDetector().detectAndDecode(image)
    return content or None


async def _fetch_image_bytes(event: Event, bot: Bot, image: UniImage) -> bytes | None:
    """读取图片数据：优先直接读取图片地址，失败时交给 alconna 按适配器获取。"""

    if image.raw:
        return image.raw_bytes

    if image.path:
        return Path(image.path).read_bytes()

    if image.url and image.url.startswith(("http://", "https://")):
        try:
            async with httpx.AsyncClient(
                timeout=15,
                follow_redirects=True,
                headers={"User-Agent": USER_AGENT},
            ) as client:
                response = await client.get(image.url)
                response.raise_for_status()
                return response.content
        except Exception as exc:
            logger.debug(f"直接下载二维码图片失败，尝试通过适配器获取: {exc}")

    return await image_fetch(event, bot, {}, image)


async def extract_qr_code(event: Event, bot: Bot, message: UniMessage) -> str | None:
    """提取消息图片中的第一个二维码内容，无法识别时返回 None。"""

    for image in message[UniImage]:
        try:
            image_bytes = await _fetch_image_bytes(event, bot, image)
            if not image_bytes:
                continue
            content = await asyncio.to_thread(decode_qr_code, image_bytes)
        except Exception as exc:
            logger.debug(f"识别消息图片中的二维码失败: {exc}")
            continue

        if content:
            return content

    return None
