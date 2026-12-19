"""帮助图：把 ``functions.command_help`` 整理出的分组数据渲染成与成绩图一致的浅色卡片。"""

from __future__ import annotations

from typing import Optional, Sequence

from ..functions.command_help import HelpSection
from .maimai.b50 import CREDIT, REPO
from .maimai.theme import FONTS
from .web import capture, format_footer_time, render_html

WIDTH = 1440
TITLE = "Rikka 指令帮助"
SUBTITLE = "命令前缀 . 或 / ，私聊可直接发送，群聊需 @ 机器人"


def build_help_html(
    sections: Sequence[HelpSection],
    *,
    title: str = TITLE,
    subtitle: str = SUBTITLE,
    timestamp: Optional[str] = None,
) -> str:
    """渲染帮助页 HTML；数据全部来自命令元数据，模板只负责排版。"""

    commands = sum(len(section.commands) for section in sections)
    subcommands = sum(len(command.entries) for section in sections for command in section.commands)
    subcommands += sum(len(section.entries) for section in sections)

    return render_html(
        "help.html.j2",
        FONTS,
        width=WIDTH,
        title=title,
        subtitle=subtitle,
        metrics=[
            ("COMMANDS", str(commands)),
            ("SUBCOMMANDS", str(subcommands)),
            ("GROUPS", str(len(sections))),
        ],
        sections=sections,
        credit=CREDIT,
        repo=REPO,
        source_time=format_footer_time(provider=None, sync_date=None, timestamp=timestamp),
    )


async def render_help(sections: Sequence[HelpSection], **kwargs) -> bytes:
    """渲染帮助图，返回 PNG。"""

    return await capture(build_help_html(sections, **kwargs), width=WIDTH)


__all__ = ["WIDTH", "build_help_html", "render_help"]
