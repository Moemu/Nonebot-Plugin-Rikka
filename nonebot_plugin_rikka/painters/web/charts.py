"""图表几何：Python 只算坐标，图形全部写在模板里（SVG / Tailwind），不依赖图表库。"""

from __future__ import annotations

import bisect
import math
from datetime import date
from typing import Any, Sequence

Point = tuple[float, float]
"""数据点：(x, y)。"""

# ── 雷达图 ──

Axis = tuple[str, float]
"""(轴标签, 数值)"""

RADAR_WIDTH, RADAR_HEIGHT, RADAR_RADIUS = 320, 272, 96
RADAR_LABEL_GAP = 18
"""雷达图画布与半径；标签落在半径外 18px，第二行是数值。"""


def radar(axes: Sequence[Axis]) -> dict[str, Any]:
    """极坐标雷达图：首轴朝上、顺时针排布，按本图最大值归一化。"""
    width, height, radius = RADAR_WIDTH, RADAR_HEIGHT, RADAR_RADIUS
    count = len(axes)
    if not count:
        return {"rings": [], "spokes": [], "area": "", "vertices": [], "labels": []}

    cx, cy = width / 2, height / 2
    peak = max(value for _, value in axes) or 1

    def point(index: float, r: float) -> tuple[float, float]:
        angle = 2 * math.pi * index / count
        return round(cx + r * math.sin(angle), 1), round(cy - r * math.cos(angle), 1)

    def path(points: Sequence[tuple[float, float]]) -> str:
        return " ".join(f"{x},{y}" for x, y in points)

    labels = []
    for index, (text, value) in enumerate(axes):
        x, y = point(index, radius + RADAR_LABEL_GAP)
        sin = math.sin(2 * math.pi * index / count)
        labels.append(
            {
                "text": text,
                "value": value,
                "x": x,
                "y": round(y - 3, 1),
                "value_y": round(y + 11, 1),
                "anchor": "middle" if abs(sin) < 0.3 else ("start" if sin > 0 else "end"),
            }
        )

    spans = [point(i, radius * value / peak) for i, (_, value) in enumerate(axes)]
    return {
        "cx": cx,
        "cy": cy,
        "rings": [path([point(i, radius * step / 4) for i in range(count)]) for step in (1, 2, 3, 4)],
        "spokes": [point(i, radius) for i in range(count)],
        "area": path(spans),
        "vertices": spans,
        "labels": labels,
    }


# ── 折线图 ──

LINE_WIDTH = 2.5
"""合计线线宽。"""

Segment = tuple[Point, Point, Point, Point]
"""一段三次贝塞尔：(起点, 控制点 1, 控制点 2, 终点)。"""


def _tangents(spans: Sequence[float], slopes: Sequence[float]) -> list[float]:
    """Fritsch–Carlson 单调切线：相邻斜率异号处取 0，其余限制在 3 倍最小相邻斜率以内，保证曲线不过冲。"""
    count = len(spans) + 1
    tangents = [0.0] * count
    tangents[0], tangents[-1] = slopes[0], slopes[-1]
    for i in range(1, count - 1):
        before, after = slopes[i - 1], slopes[i]
        if before * after <= 0:
            continue
        limit = 3.0 * min(abs(before), abs(after))
        tangents[i] = max(-limit, min(limit, (before + after) / 2))
    return tangents


def _segments(points: Sequence[Point]) -> list[Segment]:
    """把像素坐标连成单调三次插值的三次贝塞尔段：经过每个点、平滑且不过冲。"""
    if len(points) < 2:
        return []

    spans = [max(points[i + 1][0] - points[i][0], 1e-6) for i in range(len(points) - 1)]
    slopes = [(points[i + 1][1] - points[i][1]) / spans[i] for i in range(len(points) - 1)]
    tangents = _tangents(spans, slopes)

    segments = []
    for i, span in enumerate(spans):
        (x0, y0), (x1, y1) = points[i], points[i + 1]
        third = span / 3
        segments.append(
            (
                (x0, y0),
                (round(x0 + third, 1), round(y0 + tangents[i] * third, 1)),
                (round(x1 - third, 1), round(y1 - tangents[i + 1] * third, 1)),
                (x1, y1),
            )
        )
    return segments


def _path(segments: Sequence[Segment]) -> str:
    """贝塞尔段连成 SVG 路径，以第一段的起点作为 ``M``。"""
    if not segments:
        return ""
    (x, y), commands = segments[0][0], []
    for _, control1, control2, end in segments:
        commands.append(f"C{control1[0]},{control1[1]} {control2[0]},{control2[1]} {end[0]},{end[1]}")
    return f"M{x},{y} " + " ".join(commands)


def smooth_path(points: Sequence[Point]) -> str:
    """把像素坐标连成 SVG 路径：单调三次插值，经过每个点、平滑且不过冲。"""
    if not points:
        return ""
    if len(points) == 1:
        return f"M{points[0][0]},{points[0][1]}"
    return _path(_segments(points))


def kernel_smooth(points: Sequence[Point], bandwidth: float) -> list[Point]:
    """按 ``x`` 轴距离做高斯加权平均（``bandwidth`` 是标准差），首末值保持原值。

    权重只看时间距离，所以相隔很远的点互不影响：长期停玩造成的空档两侧不会被平均到一起。
    """
    if bandwidth < 0.25 or len(points) <= 2:
        return list(points)

    xs = [x for x, _ in points]
    reach = 3 * bandwidth
    smoothed = []
    for x, _ in points:
        low, high = bisect.bisect_left(xs, x - reach), bisect.bisect_right(xs, x + reach)
        weights = [math.exp(-0.5 * ((other - x) / bandwidth) ** 2) for other in xs[low:high]]
        smoothed.append((x, sum(w * p[1] for w, p in zip(weights, points[low:high])) / sum(weights)))
    smoothed[0], smoothed[-1] = points[0], points[-1]
    return smoothed


def _halve(segment: Segment) -> tuple[Segment, Segment]:
    """在参数中点处把一段贝塞尔一分为二（De Casteljau）；控制点沿 x 等距时，这里也是 x 的中点。"""
    p0, a, b, p1 = segment

    def mid(start: Point, end: Point) -> Point:
        return round((start[0] + end[0]) / 2, 1), round((start[1] + end[1]) / 2, 1)

    q0, q1, q2 = mid(p0, a), mid(a, b), mid(b, p1)
    r0, r1 = mid(q0, q1), mid(q1, q2)
    split = mid(r0, r1)
    return (p0, q0, r0, split), (split, r1, q2, p1)


def _reversed(segments: Sequence[Segment]) -> list[Segment]:
    """倒着走一遍：反向的贝塞尔段，两个控制点对调。"""
    return [(end, control2, control1, start) for start, control1, control2, end in reversed(segments)]


def _colored(segments: Sequence[Segment], colors: Sequence[str]) -> list[tuple[str, list[Segment]]]:
    """按每个点所属的颜色把曲线并成几段；相邻两点颜色不同时，在两点的中点处切换颜色。"""
    pieces: list[tuple[str, list[Segment]]] = []
    for index, segment in enumerate(segments):
        before, after = colors[index], colors[index + 1]
        parts = [(before, segment)] if before == after else list(zip((before, after), _halve(segment)))
        for color, part in parts:
            if pieces and pieces[-1][0] == color:
                pieces[-1][1].append(part)
            else:
                pieces.append((color, [part]))
    return pieces


def _nice_step(span: float, target: int) -> float:
    """取 1 / 2 / 5 × 10^n 中第一个把 ``span`` 分成不超过 ``target`` 段的步长；Rating 是整数，最小为 1。"""
    raw = span / target
    magnitude = 10 ** math.floor(math.log10(raw)) if raw >= 1 else 1
    return max(1.0, next(step * magnitude for step in (1, 2, 5, 10) if raw <= step * magnitude))


def _date_ticks(x_lo: float, x_hi: float, max_ticks: int = 8) -> list[tuple[float, str]]:
    """横轴刻度：4 个月以内按天（1 / 2 / 7 / 14 / 28 天），更久按月起点；标签相应为 月-日 或 年-月。"""
    span = x_hi - x_lo
    if span <= 120:
        step = next(step for step in (1, 2, 7, 14, 28) if span / step <= max_ticks)
        first = math.ceil(x_lo / step) * step
        return [(v, date.fromordinal(int(v)).strftime("%m-%d")) for v in range(int(first), int(x_hi) + 1, step)]

    start = date.fromordinal(int(x_lo))
    year, month = start.year, start.month
    month_step = max(1, math.ceil(span / 30 / max_ticks))
    ticks: list[tuple[float, str]] = []
    while True:
        ordinal = date(year, month, 1).toordinal()
        if ordinal > x_hi:
            return ticks
        if ordinal >= x_lo:
            ticks.append((ordinal, date(year, month, 1).strftime("%Y-%m")))
        shifted = month - 1 + month_step
        year, month = year + shifted // 12, shifted % 12 + 1


def line_chart(
    series: Sequence[tuple[str, Sequence[Point]]],
    colors: Sequence[str],
    *,
    stacked: bool = False,
    width: int = 1326,
    height: int = 380,
    left: int = 64,
    right: int = 64,
    top: int = 16,
    bottom: int = 36,
) -> dict[str, Any]:
    """真实时间横轴的折线图，``x`` 为日期序号，``colors`` 是每个数据点所属游戏版本的颜色（与数据点一一对应）。

    合计线按 ``colors`` 分色，相邻两点颜色不同时在两点的中点处切换；``stacked=False`` 时合计线下的区域同样分色。
    ``stacked=True``：各序列自下而上堆叠成色带（各序列需有相同的 ``x``），顶边即合计线。
    """
    # 各层的曲线点：堆叠时逐层累加，最上层的顶边就是合计
    curves: list[Sequence[Point]] = []
    acc = [0.0] * len(series[0][1])
    for _, points in series:
        if stacked:
            acc = [level + y for level, (_, y) in zip(acc, points)]
            points = [(x, level) for (x, _), level in zip(points, acc)]
        curves.append(points)

    plot_left, plot_right = left, width - right
    plot_top, plot_bottom = top, height - bottom
    xs = [x for curve in curves for x, _ in curve]
    ys = [y for curve in curves for _, y in curve]
    x_lo, x_hi = (min(xs), max(xs)) if xs else (0.0, 1.0)
    if x_hi == x_lo:
        x_lo, x_hi = x_lo - 0.5, x_hi + 0.5
    y_lo, y_hi = (min(ys), max(ys)) if ys else (0.0, 1.0)
    pad = max(10.0, (y_hi - y_lo) * 0.08)
    y_lo, y_hi = y_lo - pad, y_hi + pad

    def px(x: float) -> float:
        return round(plot_left + (x - x_lo) / (x_hi - x_lo) * (plot_right - plot_left), 1)

    def py(y: float) -> float:
        return round(plot_bottom - (y - y_lo) / (y_hi - y_lo) * (plot_bottom - plot_top), 1)

    step = _nice_step(y_hi - y_lo, 5)
    first = math.ceil(y_lo / step) * step
    values = [first + i * step for i in range(int((y_hi - first) / step + 1e-9) + 1)]

    pixel = [[(px(x), py(y)) for x, y in curve] for curve in curves]
    pieces = _colored(_segments(pixel[-1]), colors)
    lines = [{"color": color, "d": _path(chunk)} for color, chunk in pieces]

    def to_baseline(chunk: Sequence[Segment]) -> str:
        return f"{_path(chunk)}L{chunk[-1][3][0]},{plot_bottom}L{chunk[0][0][0]},{plot_bottom}Z"

    bands, areas = [], []
    if stacked:
        # 每条累加曲线都是一个色带的顶边：最下层填到基线，其余填到下一层的曲线；颜色由模板按序列名取
        for index in range(len(curves)):
            upper = _path(_segments(pixel[index]))
            lower = (
                to_baseline(_segments(pixel[index]))
                if index == 0
                else f"{upper}L{_path(_reversed(_segments(pixel[index - 1])))[1:]}Z"
            )
            bands.append({"key": series[index][0], "d": lower})
    else:
        areas = [{"color": color, "d": to_baseline(chunk)} for color, chunk in pieces]

    end = None
    if xs:
        last_x, last_y = curves[-1][-1]
        end = {"x": px(last_x), "y": py(last_y), "label": f"{last_y:,.0f}", "color": colors[-1]}

    return {
        "width": width,
        "height": height,
        "left": plot_left,
        "right": plot_right,
        "bottom": plot_bottom,
        "y_ticks": [{"y": py(value), "label": f"{value:,.0f}"} for value in values],
        "x_ticks": [{"x": px(value), "label": label} for value, label in _date_ticks(x_lo, x_hi)],
        "bands": bands,
        "areas": areas,
        "lines": lines,
        "end": end,
    }


if __name__ == "__main__":
    chart = radar([("A", 10), ("B", 0), ("C", 5)])
    assert chart["vertices"][0] == (160.0, 40.0), "满值顶点在正上方（cy - radius）"
    assert chart["vertices"][1] == (160.0, 136.0), "0 值落在圆心"
    assert chart["vertices"][2][0] < 160.0 and chart["vertices"][2][1] > 136.0, "顺时针：第三轴在左下"
    assert [label["anchor"] for label in chart["labels"]] == ["middle", "start", "end"]
    assert radar([])["spokes"] == []

    # 平台后跳升：拐点两侧斜率异号/为零，切线归零，曲线不会冲出平台
    assert _tangents([1.0, 1.0], [0.0, 10.0]) == [0.0, 0.0, 10.0]
    assert _tangents([1.0, 1.0], [10.0, 2.0]) == [10.0, 6.0, 2.0]  # 同号取均值，且未超过 3 倍最小斜率
    assert _tangents([1.0, 1.0], [10.0, 1.0]) == [10.0, 3.0, 1.0], "被限制到 3 倍最小斜率"
    path = smooth_path([(0, 0), (10, 0), (20, 100), (30, 100)])
    assert path.startswith("M0,") and path.endswith(" 30,100") and path.count(" C") == 3, path

    segments = _segments([(0.0, 0.0), (10.0, 0.0), (20.0, 100.0), (30.0, 100.0)])
    left, right = _halve(segments[2])
    assert left[0] == (20.0, 100.0) and right[3] == (30.0, 100.0) and left[3] == right[0] == (25.0, 100.0)
    assert _halve(segments[1])[0][3] == (15.0, 50.0), "斜段也在 x 的中点处分开"
    assert _reversed(_reversed(segments)) == segments, "反向再反向回到原曲线"

    pieces = _colored(_segments([(0.0, 0.0), (10.0, 10.0), (20.0, 20.0)]), ["#A", "#A", "#B"])
    assert [color for color, _ in pieces] == ["#A", "#B"] and len(pieces[0][1]) == 2 and len(pieces[1][1]) == 1
    assert pieces[0][1][-1][3] == pieces[1][1][0][0] == (15.0, 15.0), "在两点的中点处切换颜色，两段首尾相接"

    smoothed = kernel_smooth([(float(i), v) for i, v in enumerate([0, 0, 0, 30, 30, 30])], 0.6)
    assert smoothed[0] == (0.0, 0) and 4.9 < smoothed[2][1] < 5.1, "近邻加权平均，首值不变"
    gapped = kernel_smooth([(0.0, 10), (1.0, 10), (41.0, 0), (42.0, 0)], 0.6)
    assert all(abs(y - want) < 1e-9 for (_, y), want in zip(gapped, [10, 10, 0, 0])), "空档两侧互不影响"
    assert all(len(label) == 7 for _, label in _date_ticks(730000, 739000)), "跨度超过 4 个月按年-月标注"

    day = 730000
    chart = line_chart([("total", [(day, 14000), (day + 1, 14050), (day + 10, 14100)])], ["#685DC8"] * 3)
    assert chart["end"]["label"] == "14,100" and chart["end"]["color"] == "#685DC8"
    assert chart["x_ticks"][0]["label"] == date.fromordinal(day).strftime("%m-%d"), "4 个月内按月-日标注"
    assert [tick["label"] for tick in chart["y_ticks"]] == ["14,000", "14,050", "14,100"], "刻度落在整数位"
    assert len(chart["lines"]) == 1 and len(chart["areas"]) == 1, "只有一个版本时整条曲线是一段"
    assert chart["areas"][0]["d"].startswith(chart["lines"][0]["d"]) and chart["areas"][0]["d"].endswith(
        f",{chart['bottom']}Z"
    )

    split = line_chart([("total", [(day, 10), (day + 1, 12), (day + 40, 3), (day + 41, 4)])], ["#A", "#A", "#B", "#B"])
    assert [line["color"] for line in split["lines"]] == ["#A", "#B"] and [a["color"] for a in split["areas"]] == [
        "#A",
        "#B",
    ], "按版本分色"
    assert split["lines"][0]["d"].endswith(split["lines"][1]["d"][1:].split(" C")[0]), "两段曲线首尾相接"
    assert split["end"]["color"] == "#B", "末值标注用最后一点所属版本的颜色"

    stacked = line_chart(
        [("standard", [(day, 10), (day + 1, 12)]), ("dx", [(day, 5), (day + 1, 6)])], ["#1F9E8E"] * 2, stacked=True
    )
    assert stacked["end"]["label"] == "18", "合计线是堆叠后的顶边"
    assert [band["key"] for band in stacked["bands"]] == ["standard", "dx"], "除顶层外都画成色带"
    assert stacked["bands"][0]["d"].endswith(f",{stacked['bottom']}Z") and stacked["bands"][1]["d"].endswith("Z")
    assert [line["color"] for line in stacked["lines"]] == ["#1F9E8E"] and stacked["areas"] == []
    print("charts ok")
