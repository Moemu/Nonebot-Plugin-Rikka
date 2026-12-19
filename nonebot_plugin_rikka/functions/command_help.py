"""帮助内容构建：指令列表直接从 Alconna 命令元数据生成，图片与纯文本共用同一份数据。

设计目标是**不维护手写指令表**：

* 命令名、前缀、分组、用法、描述全部取自 ``Alconna.meta``（``[分组]`` 前缀 + ``usage``）
  与子命令的 ``help_text``，新增指令只要照常写 ``on_alconna`` 就会自动出现在帮助里；
* 只有「当前是否可用 / 备注」这类运行时信息需要显式声明，通过 :func:`set_help_meta`
  挂到 ``Alconna.meta.extra`` 上；
* 非 Alconna 触发（排卡快捷报卡、二维码导入等）通过 :func:`register_help_section` 追加。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Optional, Sequence

from arclet.alconna import Alconna
from nonebot import get_loaded_plugins, logger
from nonebot_plugin_alconna import AlconnaMatcher

PLUGIN_NAME = "nonebot_plugin_rikka"
HELP_META_KEY = "rikka.help"
"""挂在 ``Alconna.meta.extra`` 上的帮助附加信息键。"""

DEFAULT_GROUP = "其他"
GROUP_ORDER: tuple[str, ...] = ("查分器相关", "舞萌DX", "中二节奏", "排卡", DEFAULT_GROUP)
"""已知分组的展示顺序；未列出的分组按首次出现顺序追加在后面。"""

_GROUP_TAG_RE = re.compile(r"^\s*\[([^\]]+)\]\s*")
_USAGE_START_RE = re.compile(r"^[./][A-Za-z0-9][\w\-]*$")
_CJK_RE = re.compile(r"[\u3000-\u9fff\uff00-\uffef]")
_BRACKET_RE = re.compile(r"<[^>]*>|\[[^\]]*\]|\([^)]*\)")


@dataclass
class HelpMeta:
    """单条命令的运行时帮助信息（可用性 / 备注 / 分组覆盖）。"""

    available: Optional[Callable[[], bool]] = None
    """返回 ``False`` 时该命令视为当前不可用；``None`` 表示恒可用。"""

    hide_unavailable: bool = False
    """不可用时直接从帮助里隐藏（用于被 permission 拦死、根本不会响应的指令）。"""

    note: str = ""
    """可用时显示的补充说明。"""

    unavailable_note: str = "当前不可用"
    """不可用时显示的说明。"""

    group: Optional[str] = None
    """覆盖从 ``meta.description`` 里解析出的分组。"""


@dataclass
class HelpEntry:
    """一条子指令 / 快捷触发。"""

    usage: str
    description: str
    aliases: tuple[str, ...] = ()
    note: str = ""


@dataclass
class HelpCommand:
    """一个 Alconna 命令（含其子指令）。"""

    name: str
    group: str
    usage: str
    description: str
    aliases: tuple[str, ...] = ()
    note: str = ""
    available: bool = True
    entries: list[HelpEntry] = field(default_factory=list)
    position: tuple[int, int] = (0, 0)
    """``meta.extra["matcher.position"]``，用于保持源码定义顺序。"""


@dataclass
class HelpSection:
    """一个分组。"""

    title: str
    commands: list[HelpCommand] = field(default_factory=list)
    entries: list[HelpEntry] = field(default_factory=list)

    @property
    def stats(self) -> list[tuple[str, str]]:
        subcommands = sum(len(command.entries) for command in self.commands)
        stats: list[tuple[str, str]] = []
        if self.commands:
            stats.append(("指令", str(len(self.commands))))
        if subcommands:
            stats.append(("子指令", str(subcommands)))
        if self.entries:
            stats.append(("触发", str(len(self.entries))))
        return stats


_COMMAND_ENTRIES: dict[str, list[HelpEntry]] = {}
"""命令名 → 手工补充的子指令（用于在 handler 里手动解析子动作的命令，如 ``.排卡``）。"""

_EXTRA_SECTIONS: list[tuple[str, list[HelpEntry]]] = []
"""独立分组（不属于任何 Alconna 命令的触发方式）。"""


def _resolve_alconna(target: Any) -> Optional[Alconna]:
    """接受 ``Alconna`` 实例或 ``AlconnaMatcher`` 子类，统一取出 Alconna。"""

    if isinstance(target, Alconna):
        return target
    getter = getattr(target, "command", None)
    if callable(getter):
        try:
            command = getter()
        except Exception as exc:  # pragma: no cover - 防御性
            logger.debug(f"获取命令对象失败: {exc}")
            return None
        return command if isinstance(command, Alconna) else None
    return None


def set_help_meta(
    target: Any,
    *,
    available: Optional[Callable[[], bool]] = None,
    hide_unavailable: bool = False,
    note: str = "",
    unavailable_note: str = "当前不可用",
    group: Optional[str] = None,
) -> Any:
    """给命令挂上帮助附加信息，返回 ``target`` 以便直接包在 ``on_alconna(...)`` 外面。"""

    alconna = _resolve_alconna(target)
    if alconna is not None:
        alconna.meta.extra[HELP_META_KEY] = HelpMeta(
            available=available,
            hide_unavailable=hide_unavailable,
            note=note,
            unavailable_note=unavailable_note,
            group=group,
        )
    return target


def _to_entry(item: Sequence[str] | HelpEntry) -> HelpEntry:
    if isinstance(item, HelpEntry):
        return item
    usage, description, *rest = item
    return HelpEntry(usage=usage, description=description, note=rest[0] if rest else "")


def register_command_entries(command: str, entries: Iterable[Sequence[str] | HelpEntry]) -> None:
    """为某个命令补充子指令，元素为 ``(用法, 描述[, 备注])``；同名重复注册时覆盖，避免插件重载后重复。"""

    _COMMAND_ENTRIES[command] = [_to_entry(item) for item in entries]


def register_help_section(title: str, entries: Iterable[Sequence[str] | HelpEntry]) -> None:
    """追加一个独立分组，元素为 ``(用法, 描述[, 备注])``；同名重复注册时覆盖。"""

    parsed = [_to_entry(item) for item in entries]
    for index, (existing_title, _) in enumerate(_EXTRA_SECTIONS):
        if existing_title == title:
            _EXTRA_SECTIONS[index] = (title, parsed)
            return
    _EXTRA_SECTIONS.append((title, parsed))


def _tokenize(text: str) -> list[str]:
    """按空白切分，但 ``<>`` / ``[]`` / ``()`` 内的空白视为同一 token（如 ``[num = 5]``）。"""

    tokens: list[str] = []
    buffer = ""
    depth = 0
    for char in text:
        if char in "<[(":
            depth += 1
        elif char in ">])":
            depth = max(0, depth - 1)
        if char.isspace() and depth == 0:
            if buffer:
                tokens.append(buffer)
                buffer = ""
            continue
        buffer += char
    if buffer:
        tokens.append(buffer)
    return tokens


def _is_usage_token(token: str) -> bool:
    """括号内的中文（``<id|别名>``）算用法的一部分，括号外的中文则说明描述开始了。"""

    return not _CJK_RE.search(_BRACKET_RE.sub("", token))


def split_usage(text: str) -> tuple[str, str]:
    """把「用法 + 描述」混写的一段文字拆成 ``(用法, 描述)``。

    ``help_text`` 历史上两种写法都有（``".update songs 更新乐曲信息数据库"`` 与
    ``"获取乐曲信息 /mai minfo <id|别名>"``），这里统一处理；没有用法时返回空串。
    """

    tokens = _tokenize(text)
    start = next((index for index, token in enumerate(tokens) if _USAGE_START_RE.match(token)), None)
    if start is None:
        return "", text.strip()

    end = start + 1
    while end < len(tokens) and _is_usage_token(tokens[end]):
        end += 1

    usage = " ".join(tokens[start:end])
    description = " ".join([*tokens[:start], *tokens[end:]]).strip()
    return usage, description


def _split_group(text: str) -> tuple[Optional[str], str]:
    """拆出 ``meta.description`` 开头的 ``[分组]`` 标签。"""

    match = _GROUP_TAG_RE.match(text or "")
    if not match:
        return None, (text or "").strip()
    return match.group(1).strip(), text[match.end() :].strip()


def _clean_shortcuts(shortcuts: Iterable[Any]) -> tuple[str, ...]:
    """``get_shortcuts()`` 会带上前缀标记（``[.│/]今日舞萌 ...args``），这里还原成纯别名。"""

    result: list[str] = []
    for item in shortcuts:
        text = re.sub(r"^\[[^\]]*\]", "", str(item)).strip()
        text = re.sub(r"\s*\.\.\.args$", "", text).strip()
        if text and text not in result:
            result.append(text)
    return tuple(result)


def _command_name(alconna: Alconna) -> str:
    command = alconna.command
    if isinstance(command, str):
        return command
    if isinstance(command, (list, tuple)):
        return " ".join(str(part) for part in command)
    return str(command)


def _normalize_prefix(usage: str, prefix: str) -> str:
    """``help_text`` 里 ``.`` / ``/`` 两种前缀混用，统一成命令实际的首选前缀。"""

    return f"{prefix}{usage[1:]}" if usage[:1] in (".", "/") else usage


def _build_command(alconna: Alconna) -> Optional[HelpCommand]:
    name = _command_name(alconna)
    prefixes = [str(item) for item in (alconna.prefixes or ())]
    prefix = prefixes[0] if prefixes else "."
    meta = alconna.meta

    group, description = _split_group(meta.description or "")
    inline_usage, description = split_usage(description)
    usage = _normalize_prefix((meta.usage or inline_usage or f"{prefix}{name}").strip(), prefix)

    entries: list[HelpEntry] = []
    for option in alconna.options:
        if option.name.startswith("-"):  # 内置的 --help / --comp / --shortcut
            continue
        raw_help = (option.help_text or "").strip()
        if option.name == "help" and raw_help in ("", "help"):
            continue
        entry_usage, entry_description = split_usage(_split_group(raw_help)[1])
        if not entry_usage and not entry_description:
            continue
        entries.append(
            HelpEntry(
                usage=_normalize_prefix(entry_usage or f"{prefix}{name} {option.name}", prefix),
                description=entry_description,
                aliases=tuple(alias for alias in getattr(option, "aliases", ()) if alias != option.name),
            )
        )
    entries.extend(_COMMAND_ENTRIES.get(name, ()))

    if entries and len(usage) > 24:
        # 子指令已经逐条列出，根命令再重复一长串变体用法只会撑高版面
        usage = f"{prefix}{name}"

    help_meta = meta.extra.get(HELP_META_KEY)
    available = True
    note = ""
    if isinstance(help_meta, HelpMeta):
        group = help_meta.group or group
        note = help_meta.note
        if help_meta.available is not None:
            try:
                available = bool(help_meta.available())
            except Exception as exc:  # pragma: no cover - 判定失败时按可用处理
                logger.warning(f"判定命令 {name} 可用性失败: {exc}")
                available = True
        if not available:
            if help_meta.hide_unavailable:
                return None
            note = help_meta.unavailable_note

    position = meta.extra.get("matcher.position") or (0, 0)
    return HelpCommand(
        name=name,
        group=group or DEFAULT_GROUP,
        usage=usage,
        description=description,
        aliases=_clean_shortcuts(alconna.get_shortcuts()),
        note=note,
        available=available,
        entries=entries,
        position=tuple(position) if isinstance(position, (list, tuple)) else (0, 0),  # type: ignore[arg-type]
    )


def collect_commands(plugin_name: str = PLUGIN_NAME) -> list[HelpCommand]:
    """收集插件里所有 Alconna 命令，按源码定义顺序返回。"""

    commands: list[HelpCommand] = []
    for plugin in get_loaded_plugins():
        if plugin.module_name != plugin_name:
            continue
        for matcher in plugin.matcher:
            if not (isinstance(matcher, type) and issubclass(matcher, AlconnaMatcher)):
                continue
            alconna = _resolve_alconna(matcher)
            if alconna is None:
                continue
            try:
                command = _build_command(alconna)
            except Exception as exc:  # pragma: no cover - 单条命令失败不影响整体
                logger.warning(f"解析命令 {getattr(matcher, '__name__', matcher)} 的帮助信息失败: {exc}")
                continue
            if command is not None:
                commands.append(command)

    commands.sort(key=lambda item: (item.position[0], item.position[1], item.name))
    return commands


def build_help_sections(*, root: Optional[str] = None) -> list[HelpSection]:
    """构建帮助分组；``root`` 传入命令名时只保留该命令（用于 ``.mai help`` 这类子菜单）。"""

    commands = collect_commands()
    if root is not None:
        commands = [command for command in commands if command.name == root]

    grouped: dict[str, HelpSection] = {}
    for command in commands:
        section = grouped.setdefault(command.group, HelpSection(title=command.group))
        section.commands.append(command)

    titles = [title for title in GROUP_ORDER if title in grouped]
    titles += [title for title in grouped if title not in GROUP_ORDER]
    sections = [grouped[title] for title in titles]

    if root is None:
        sections.extend(HelpSection(title=title, entries=list(entries)) for title, entries in _EXTRA_SECTIONS)
    return sections


def build_help_text(sections: Sequence[HelpSection]) -> str:
    """把分组数据渲染成纯文本（图片渲染失败时的回退，也用于 ``.mai help`` 这类子菜单）。"""

    lines: list[str] = []
    for section in sections:
        lines.append(f"--- {section.title} ---")
        for command in section.commands:
            lines.append(_format_line(command.usage, command.description, command.aliases, command.note))
            lines.extend(
                _format_line(entry.usage, entry.description, entry.aliases, entry.note) for entry in command.entries
            )
        lines.extend(
            _format_line(entry.usage, entry.description, entry.aliases, entry.note) for entry in section.entries
        )
        lines.append("")
    return "\n".join(lines).strip()


def _format_line(usage: str, description: str, aliases: tuple[str, ...], note: str) -> str:
    parts = [usage, description]
    if aliases:
        parts.append(f"[别名: {'/'.join(aliases)}]")
    if note:
        parts.append(f"（{note}）")
    return " ".join(part for part in parts if part).strip()
