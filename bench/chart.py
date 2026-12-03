"""Write docs/benchmarks.svg from a benchmark results file. No plotting dependency."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

GREEDY = "#c9701a"
CPSAT = "#2a6fdb"
INK = "#1f2430"
MUTED = "#5b6270"
GRID = "#e3e6eb"
FONT = "system-ui, -apple-system, Segoe UI, Roboto, sans-serif"

W, H = 920, 400
PANELS = ((50, 440), (520, 890))
TOP, BOTTOM = 70, 320


def _text(x, y, s, size=12, fill=INK, anchor="start", weight="400"):
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FONT}" font-size="{size}" '
        f'fill="{fill}" text-anchor="{anchor}" font-weight="{weight}">{s}</text>'
    )


def _fmt(v: float) -> str:
    if v >= 100:
        return f"{v:,.0f}"
    if v >= 10:
        return f"{v:.1f}"
    return f"{v:.2f}"


def _nice_max(v: float) -> float:
    mag = 10 ** math.floor(math.log10(v))
    for m in (1, 2, 2.5, 5, 10):
        if v <= m * mag:
            return m * mag
    return 10 * mag


def render(data: dict) -> str:
    rows = data["rows"]
    labels = [f"{r['orders']:,}" for r in rows]
    n = len(rows)
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
        'role="img" aria-labelledby="t d">',
        '<title id="t">CP-SAT versus greedy: value scheduled and solve time by order count</title>',
        '<desc id="d">Synthetic orders on real public orbits. Left: total value scheduled. '
        "Right: solve time in seconds on a log scale.</desc>",
        f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
    ]

    # Panel 1: grouped bars, value scheduled.
    x0, x1 = PANELS[0]
    vmax = _nice_max(max(max(r["greedy_value"], r["cpsat_value"]) for r in rows))
    out.append(_text(x0, 30, "Value scheduled", 15, weight="600"))
    out.append(_text(x0, 48, "Higher is better. Sum of order values.", 12, MUTED))
    for k in range(5):
        v = vmax * k / 4
        y = BOTTOM - (BOTTOM - TOP) * k / 4
        out.append(f'<line x1="{x0}" x2="{x1}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID}"/>')
        out.append(_text(x0 - 8, y + 4, f"{v:,.0f}", 11, MUTED, "end"))
    slot = (x1 - x0) / n
    bw = min(40, slot * 0.28)
    for i, r in enumerate(rows):
        cx = x0 + slot * (i + 0.5)
        for j, (key, col) in enumerate((("greedy_value", GREEDY), ("cpsat_value", CPSAT))):
            h = (BOTTOM - TOP) * r[key] / vmax
            bx = cx - bw - 1 + j * (bw + 2)
            out.append(
                f'<rect x="{bx:.1f}" y="{BOTTOM - h:.1f}" width="{bw:.1f}" height="{h:.1f}" '
                f'rx="3" fill="{col}"/>'
            )
            out.append(_text(bx + bw / 2, BOTTOM - h - 5, f"{r[key]:,}", 11, INK, "middle"))
        out.append(_text(cx, BOTTOM + 18, labels[i], 12, INK, "middle"))
    out.append(_text((x0 + x1) / 2, BOTTOM + 38, "Orders", 12, MUTED, "middle"))

    # Panel 2: lines on a log axis, solve time.
    x0, x1 = PANELS[1]
    times = [r["greedy_s"] for r in rows] + [r["cpsat_s"] for r in rows]
    lo = 10 ** math.floor(math.log10(max(min(times), 1e-4)))
    hi = 10 ** math.ceil(math.log10(max(times)))
    if hi <= lo:
        hi = lo * 10
    span = math.log10(hi) - math.log10(lo)

    def ty(v: float) -> float:
        return BOTTOM - (BOTTOM - TOP) * (math.log10(max(v, lo)) - math.log10(lo)) / span

    out.append(_text(x0, 30, "Solve time", 15, weight="600"))
    out.append(
        _text(
            x0,
            48,
            "Seconds, log scale. CP-SAT is the whole call, not only the search.",
            12,
            MUTED,
        )
    )
    e = math.log10(lo)
    while e <= math.log10(hi) + 1e-9:
        v = 10**e
        y = ty(v)
        out.append(f'<line x1="{x0}" x2="{x1}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID}"/>')
        out.append(_text(x0 - 8, y + 4, f"{v:g}", 11, MUTED, "end"))
        e += 1
    slot = (x1 - x0) / n
    for key, col, dy in (
        ("greedy_s", GREEDY, 16),
        ("cpsat_s", CPSAT, -10),
    ):
        pts = [(x0 + slot * (i + 0.5), ty(r[key])) for i, r in enumerate(rows)]
        if n > 1:
            d = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
            out.append(f'<polyline points="{d}" fill="none" stroke="{col}" stroke-width="2"/>')
        for (x, y), r in zip(pts, rows, strict=True):
            out.append(
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.5" fill="{col}" '
                'stroke="#fff" stroke-width="2"/>'
            )
            out.append(_text(x, y + dy, f"{_fmt(r[key])} s", 11, INK, "middle"))
    for i in range(n):
        out.append(_text(x0 + slot * (i + 0.5), BOTTOM + 18, labels[i], 12, INK, "middle"))
    out.append(_text((x0 + x1) / 2, BOTTOM + 38, "Orders", 12, MUTED, "middle"))

    # Legend.
    lx = 50
    for col, lab in ((GREEDY, "Greedy"), (CPSAT, "CP-SAT")):
        out.append(f'<rect x="{lx}" y="{H - 24}" width="12" height="12" rx="3" fill="{col}"/>')
        out.append(_text(lx + 18, H - 14, lab, 12))
        lx += 90
    out.append("</svg>")
    return "\n".join(out) + "\n"


def write_svg(data: dict, path: Path) -> None:
    path.write_text(render(data), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    src = Path(sys.argv[1])
    dst = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("docs/benchmarks.svg")
    write_svg(json.loads(src.read_text(encoding="utf-8")), dst)
