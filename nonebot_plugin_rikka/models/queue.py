from __future__ import annotations

import json
from dataclasses import dataclass

DEFAULT_OPEN_TIME = "10:00"
DEFAULT_CLOSE_TIME = "23:00"
QUEUE_GAME_KEYWORDS = frozenset({"舞萌", "舞萌dx", "maimai", "中二", "中二节奏", "chunithm"})


@dataclass(frozen=True)
class QueueMachine:
    """排卡店铺的机台类型与数量"""

    type: str
    count: int


def parse_aliases(raw: str) -> list[str]:
    """解析数据库中的店铺别名 JSON 字段。"""

    try:
        data = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return []
    if not isinstance(data, list):
        return []

    aliases: list[str] = []
    for item in data:
        if isinstance(item, str) and item.strip():
            aliases.append(item.strip())
    return aliases


def dump_aliases(aliases: list[str]) -> str:
    """将店铺别名列表序列化为 JSON 字符串。"""

    return json.dumps(aliases, ensure_ascii=False)


def parse_machines(raw: str) -> list[QueueMachine]:
    """解析数据库中的机台类型与数量 JSON 字段。"""

    try:
        data = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return []
    if not isinstance(data, list):
        return []

    machines: list[QueueMachine] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        machine_type = item.get("type")
        count = item.get("count")
        if isinstance(machine_type, str) and machine_type.strip() and isinstance(count, int) and count > 0:
            machines.append(QueueMachine(type=machine_type.strip(), count=count))
    return machines


def dump_machines(machines: list[QueueMachine]) -> str:
    """将机台类型与数量列表序列化为 JSON 字符串。"""

    return json.dumps(
        [{"type": machine.type, "count": machine.count} for machine in machines],
        ensure_ascii=False,
    )
