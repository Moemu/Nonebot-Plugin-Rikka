from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Optional, Sequence

from ..models.queue import DEFAULT_CLOSE_TIME, DEFAULT_OPEN_TIME

DEFAULT_FORECAST_HOURS = 8
DEFAULT_FORECAST_STEP_MINUTES = 60
QUEUE_HISTORY_WINDOW_DAYS = 90

_ANCHOR_DECAY_MINUTES = 90.0
_RECENCY_TIME_CONSTANT_DAYS = 14.0
_PRIOR_OPEN_FLOOR = 0.15
_PRIOR_PLATEAU_START = 0.5
_PRIOR_PLATEAU_END = 0.82
_WEEKDAY_PRIOR_FACTOR = 0.55


@dataclass(frozen=True)
class QueueQueryRequest:
    """关键词查卡请求"""

    reference: Optional[str]


@dataclass(frozen=True)
class QueueReportRequest:
    """关键词报卡请求"""

    reference: Optional[str]
    operation: Literal["set", "add", "subtract"]
    count: int


QueueKeywordRequest = QueueQueryRequest | QueueReportRequest


@dataclass(frozen=True)
class QueueReportPoint:
    """预测模型使用的单条报卡样本"""

    timestamp: int
    count: int


@dataclass(frozen=True)
class QueueForecastPoint:
    """单个未来时间点的排卡预测"""

    timestamp: int
    count: int


@dataclass(frozen=True)
class QueuePrediction:
    """店铺排卡预测结果"""

    current_count: Optional[int]
    forecast: list[QueueForecastPoint]
    sample_count: int
    confidence: int
    best_timestamp: Optional[int]


def parse_clock_minutes(value: str) -> Optional[int]:
    """解析 HH:MM 格式的时间，返回当天分钟数。"""
    try:
        hour_text, minute_text = value.strip().split(":")
        hour = int(hour_text)
        minute = int(minute_text)
    except (AttributeError, ValueError):
        return None
    if not (0 <= hour < 24 and 0 <= minute < 60):
        return None
    return hour * 60 + minute


def parse_queue_keyword(text: str) -> Optional[QueueKeywordRequest]:
    """解析 几卡 / 舞萌3卡 / 舞萌+1卡 这类排卡关键词消息。"""
    normalized = text.strip().rstrip("。！？!?").strip()
    if normalized[:1] in (".", "/"):
        normalized = normalized[1:].strip()
    if not normalized:
        return None

    query_match = re.fullmatch(r"(?:(?P<reference>.+?)\s*)?(?:几卡|几人)", normalized)
    if query_match:
        reference = (query_match.group("reference") or "").strip()
        return QueueQueryRequest(reference=reference or None)

    short_query_match = re.fullmatch(r"(?P<reference>.+?)\s*几", normalized)
    if short_query_match:
        reference = short_query_match.group("reference").strip()
        if reference:
            return QueueQueryRequest(reference=reference)
        return None

    # 先解析显式运算符，避免 "+1卡" 被当成别名为 "+" 的报卡；无运算符时要求
    # 引用部分以非数字结尾，避免 "10卡" 被拆成 reference="1"、count=0。
    operator_match = re.fullmatch(
        r"(?:(?P<reference>.+?)\s*)?(?P<operation>[=+\-])\s*(?P<count>\d+)\s*(?:卡|人)",
        normalized,
    )
    if operator_match:
        raw_operation = operator_match.group("operation")
        operation: Literal["set", "add", "subtract"] = "set"
        if raw_operation == "+":
            operation = "add"
        elif raw_operation == "-":
            operation = "subtract"
        reference = (operator_match.group("reference") or "").strip()
        return QueueReportRequest(
            reference=reference or None,
            operation=operation,
            count=int(operator_match.group("count")),
        )

    set_match = re.fullmatch(
        r"(?:(?P<reference>[^\s]*[^\d\s])\s*)?(?P<count>\d+)\s*(?:卡|人)",
        normalized,
    )
    if set_match:
        reference = (set_match.group("reference") or "").strip()
        return QueueReportRequest(
            reference=reference or None,
            operation="set",
            count=int(set_match.group("count")),
        )
    return None


def _is_weekend(dt: datetime) -> bool:
    return dt.weekday() >= 5


def _smoothstep(value: float) -> float:
    value = min(1.0, max(0.0, value))
    return value * value * (3 - 2 * value)


def _operating_progress(minutes: int, open_minutes: int, close_minutes: int) -> Optional[float]:
    """返回时间在营业时段内的进度，非营业时段返回 None。"""
    if open_minutes == close_minutes:
        return minutes / (24 * 60)
    if open_minutes < close_minutes:
        if open_minutes <= minutes < close_minutes:
            return (minutes - open_minutes) / (close_minutes - open_minutes)
        return None

    duration = 24 * 60 - open_minutes + close_minutes
    if minutes >= open_minutes:
        return (minutes - open_minutes) / duration
    if minutes < close_minutes:
        return (24 * 60 - open_minutes + minutes) / duration
    return None


def _resolve_operating_hours(open_time: str, close_time: str) -> tuple[int, int]:
    open_minutes = parse_clock_minutes(open_time)
    close_minutes = parse_clock_minutes(close_time)
    if open_minutes is None:
        open_minutes = parse_clock_minutes(DEFAULT_OPEN_TIME) or 10 * 60
    if close_minutes is None:
        close_minutes = parse_clock_minutes(DEFAULT_CLOSE_TIME) or 23 * 60
    return open_minutes, close_minutes


def is_queue_open(dt: datetime, open_time: str, close_time: str) -> bool:
    """判断指定时间是否在店铺营业时段内。"""
    open_minutes, close_minutes = _resolve_operating_hours(open_time, close_time)
    return _operating_progress(dt.hour * 60 + dt.minute, open_minutes, close_minutes) is not None


def _prior_shape(dt: datetime, open_minutes: int, close_minutes: int) -> float:
    """无历史数据时的先验客流形状。"""
    minutes = dt.hour * 60 + dt.minute
    progress = _operating_progress(minutes, open_minutes, close_minutes)
    if progress is None:
        return 0.0

    if progress < _PRIOR_PLATEAU_START:
        shape = _PRIOR_OPEN_FLOOR + (1 - _PRIOR_OPEN_FLOOR) * _smoothstep(progress / _PRIOR_PLATEAU_START)
    elif progress <= _PRIOR_PLATEAU_END:
        shape = 1.0
    else:
        shape = 1 - (1 - _PRIOR_OPEN_FLOOR) * _smoothstep((progress - _PRIOR_PLATEAU_END) / (1 - _PRIOR_PLATEAU_END))

    if not _is_weekend(dt):
        shape *= _WEEKDAY_PRIOR_FACTOR
    return shape


def build_queue_prediction(
    reports: Sequence[QueueReportPoint],
    *,
    open_time: str,
    close_time: str,
    machine_count: int,
    now: datetime,
    forecast_hours: int = DEFAULT_FORECAST_HOURS,
    forecast_step_minutes: int = DEFAULT_FORECAST_STEP_MINUTES,
) -> QueuePrediction:
    """根据历史报卡和当前时刻推算排卡趋势。

    报卡时刻以报卡值为准；之后随时间向时段均值自然回归，越接近报卡时间越相信
    报卡值，越远的未来越相信周中/周末的时段画像。
    """
    if now.tzinfo is None:
        now = now.astimezone()
    timezone = now.tzinfo
    now_timestamp = int(now.timestamp())
    open_minutes, close_minutes = _resolve_operating_hours(open_time, close_time)

    valid_reports = [report for report in reports if report.count >= 0 and report.timestamp <= now_timestamp + 60]
    latest = max(valid_reports, key=lambda item: item.timestamp) if valid_reports else None

    weighted_counts: dict[tuple[bool, int], float] = {}
    weighted_sums: dict[tuple[bool, int], float] = {}
    for report in valid_reports:
        age_seconds = max(0, now_timestamp - report.timestamp)
        weight = math.exp(-age_seconds / (_RECENCY_TIME_CONSTANT_DAYS * 24 * 60 * 60))
        report_time = datetime.fromtimestamp(report.timestamp, timezone)
        slot = (_is_weekend(report_time), report_time.hour)
        weighted_counts[slot] = weighted_counts.get(slot, 0.0) + weight
        weighted_sums[slot] = weighted_sums.get(slot, 0.0) + weight * report.count

    observed_average = {slot: weighted_sums[slot] / weight for slot, weight in weighted_counts.items() if weight > 0}
    capacity = max(0, machine_count) * 2
    if not valid_reports and capacity <= 0:
        return QueuePrediction(current_count=None, forecast=[], sample_count=0, confidence=10, best_timestamp=None)

    base_scale = float(capacity) if capacity > 0 else 1.0
    if observed_average:
        peak_slot = max(observed_average, key=observed_average.__getitem__)
        peak_weight = weighted_counts[peak_slot]
        peak_confidence = peak_weight / (peak_weight + 2.0)
        scale = observed_average[peak_slot] * peak_confidence + base_scale * (1 - peak_confidence)
    else:
        scale = base_scale

    def profile_value(dt: datetime) -> float:
        slot = (_is_weekend(dt), dt.hour)
        prior = _prior_shape(dt, open_minutes, close_minutes) * scale
        weight = weighted_counts.get(slot, 0.0)
        if weight <= 0:
            return prior

        average = observed_average[slot]
        alpha = weight / (weight + 2.0)
        return alpha * average + (1 - alpha) * prior

    anchor_profile: Optional[float] = None
    if latest is not None:
        anchor_profile = profile_value(datetime.fromtimestamp(latest.timestamp, timezone))

    def predict_at(target: datetime) -> float:
        predicted = profile_value(target)
        if latest is not None and anchor_profile is not None:
            elapsed_minutes = max(0.0, (target.timestamp() - latest.timestamp) / 60)
            decay = math.exp(-elapsed_minutes / _ANCHOR_DECAY_MINUTES)
            predicted += (latest.count - anchor_profile) * decay
        return max(0.0, predicted)

    current_count = round(predict_at(now)) if latest is not None else None
    step_minutes = max(1, forecast_step_minutes)
    steps = max(0, int(forecast_hours * 60 // step_minutes))
    forecast: list[QueueForecastPoint] = []
    best_point: Optional[QueueForecastPoint] = None
    for step in range(1, steps + 1):
        target = now + timedelta(minutes=step * step_minutes)
        point = QueueForecastPoint(
            timestamp=int(target.timestamp()),
            count=max(0, round(predict_at(target))),
        )
        forecast.append(point)

        target_minutes = target.hour * 60 + target.minute
        if _operating_progress(target_minutes, open_minutes, close_minutes) is not None:
            if best_point is None or (point.count, point.timestamp) < (
                best_point.count,
                best_point.timestamp,
            ):
                best_point = point

    recent_cutoff = now_timestamp - 24 * 60 * 60
    recent_count = sum(1 for report in valid_reports if report.timestamp >= recent_cutoff)
    confidence = 10
    confidence += min(25, len(valid_reports) * 2)
    confidence += min(25, recent_count * 5)
    confidence += min(25, len(observed_average) * 3)
    confidence = min(90, confidence)

    return QueuePrediction(
        current_count=current_count,
        forecast=forecast,
        sample_count=len(valid_reports),
        confidence=confidence,
        best_timestamp=best_point.timestamp if best_point else None,
    )
