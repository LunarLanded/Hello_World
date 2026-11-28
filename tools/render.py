#!/usr/bin/env python3
"""Render a reading as an inline SVG clock face plus six dial gauges.

    python tools/render.py --month 2026-09

Contract:

  * Input is a reading dict from tools/score.py (build_reading()). This module
    never scores — every number on the face is one score.py already computed.
  * Output is inline SVG written into docs/assets/faces/. No runtime JS
    dependency: every shape carries its own color as a presentation attribute
    rather than a CSS class, so the face still renders with styles and scripts
    off — a feed reader, an email client.
  * Hand angle maps directly from the headline: 0 = noon (top), 100 = midnight
    (back at the top, having swept the full clock) — one hand, one full lap.
  * Accessible or it doesn't ship: the reading and delta are real <text>, not
    only geometry, and the whole face carries a <title>/<desc> pair for screen
    readers. Legible in monochrome: band and confidence are always named in
    text next to the color, never carried by hue alone.
  * Emits an embeddable snippet: render_embed_svg() is a small standalone
    badge (hand + headline number + delta only) meant to be dropped into a
    page other than this one; main() also prints its <img> markup.
  * The delta and the trend arrow are part of the face, not decoration (plan
    §4) — but neither can be faked before the data exists. This is the first
    reading: there is no prior month and no headline history to take a
    12-month direction from, so both say so in plain text instead of drawing
    a number that isn't there. A reading without a delta is a mood.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from score import build_reading, load_rubric  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FACES_DIR = ROOT / "docs" / "assets" / "faces"

# ---------------------------------------------------------------------------
# Palette. No <style> block, no CSS variables — every shape below sets its own
# fill/stroke inline, on purpose (see module docstring).
# ---------------------------------------------------------------------------
SURFACE = "#17181a"
PANEL = "#1e2022"
HAIRLINE = "#34302a"
INK = "#ece7db"
INK_DIM = "#a19c8f"
INK_FAINT = "#6d6a61"
BRASS = "#d3a34e"
TRACK = "#2c2f30"
DRAFT_RED = "#b5533f"

DIAL_COLOR = {
    "nuclear": "#5b9bec",
    "climate": "#e07142",
    "biological": "#2fb083",
    "ai_shock": "#a396ee",
    "democratic_integrity": "#dd6a97",
    "coordination": "#3f9a3f",
}
DIAL_ORDER = ["nuclear", "climate", "biological", "ai_shock",
              "democratic_integrity", "coordination"]
CONFIDENCE_DOT = {"high": "#8fd18f", "medium": "#e0b23f", "low": INK_FAINT}

FONT_DISPLAY = "Fraunces, Georgia, 'Times New Roman', serif"
FONT_MONO = "'IBM Plex Mono', 'Courier New', monospace"
FONT_SANS = "'IBM Plex Sans', -apple-system, Helvetica, Arial, sans-serif"

GAUGE_START = 240.0   # degrees clockwise from noon/top; gauge opens at bottom
GAUGE_SWEEP = 240.0


def _polar(cx: float, cy: float, r: float, angle_deg: float) -> tuple[float, float]:
    """Point on a circle, 0deg = 12 o'clock, increasing clockwise."""
    rad = math.radians(angle_deg)
    return (cx + r * math.sin(rad), cy - r * math.cos(rad))


def _arc_path(cx: float, cy: float, r: float, start_deg: float, sweep_deg: float) -> str | None:
    """SVG path for a clockwise arc `sweep_deg` wide starting at `start_deg`.

    A single <path> arc command can't express a full 360 sweep (start and end
    coincide), which the headline hand needs at score 100 — split that case
    into two half-circle arcs instead.
    """
    if sweep_deg <= 0.001:
        return None
    if sweep_deg >= 359.99:
        mid = start_deg + 180
        p0 = _polar(cx, cy, r, start_deg)
        pm = _polar(cx, cy, r, mid)
        return (f"M {p0[0]:.2f} {p0[1]:.2f} "
                f"A {r} {r} 0 1 1 {pm[0]:.2f} {pm[1]:.2f} "
                f"A {r} {r} 0 1 1 {p0[0]:.2f} {p0[1]:.2f}")
    end_deg = start_deg + sweep_deg
    p0 = _polar(cx, cy, r, start_deg)
    p1 = _polar(cx, cy, r, end_deg)
    large_arc = 1 if sweep_deg > 180 else 0
    return f"M {p0[0]:.2f} {p0[1]:.2f} A {r} {r} 0 {large_arc} 1 {p1[0]:.2f} {p1[1]:.2f}"


def _needle(cx: float, cy: float, r: float, angle_deg: float, color: str, width: float) -> str:
    x, y = _polar(cx, cy, r, angle_deg)
    return (f'<line x1="{cx:.2f}" y1="{cy:.2f}" x2="{x:.2f}" y2="{y:.2f}" '
            f'stroke="{color}" stroke-width="{width}" stroke-linecap="round"/>')


def _esc(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def _no_delta_text(reading: dict, compact: bool) -> str:
    """Why there is no delta. score.py takes a delta only against the previous
    calendar month, so a skipped month is not the same fact as a first
    reading, and the face must not call the second reading the first."""
    indicators = Path(__file__).resolve().parent.parent / "data" / "indicators"
    earlier = sorted(p.stem for p in indicators.glob("[0-9][0-9][0-9][0-9]-[0-9][0-9].yml")
                     if p.stem < reading["month"])
    if not earlier:
        return "first reading" if compact else "first reading — no prior month"
    return (f"no reading for previous month" if compact
            else f"no reading for previous month — last was {earlier[-1]}")


def _headline_group(cx: float, cy: float, r: float, reading: dict, compact: bool = False) -> str:
    score = reading["headline"]
    sweep = max(0.0, min(100.0, score)) * 3.6
    track = _arc_path(cx, cy, r, 0, 360)
    value = _arc_path(cx, cy, r, 0, sweep)
    num_size = 34 if compact else 42
    parts = [f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{TRACK}" stroke-width="11"/>']
    if value:
        parts.append(f'<path d="{value}" fill="none" stroke="{BRASS}" '
                      f'stroke-width="11" stroke-linecap="round"/>')
    parts.append(_needle(cx, cy, r - 2, sweep, BRASS, 2.2))
    parts.append(f'<circle cx="{cx}" cy="{cy}" r="4.5" fill="{BRASS}"/>')

    for tick in (0, 25, 50, 75):
        tx0, ty0 = _polar(cx, cy, r + 8, tick * 3.6)
        tx1, ty1 = _polar(cx, cy, r + 3, tick * 3.6)
        parts.append(f'<line x1="{tx0:.2f}" y1="{ty0:.2f}" x2="{tx1:.2f}" y2="{ty1:.2f}" '
                      f'stroke="{INK_FAINT}" stroke-width="1.4"/>')

    noon_x, noon_y = _polar(cx, cy, r + 22, -8)
    mid_x, mid_y = _polar(cx, cy, r + 22, 8)
    parts.append(f'<text x="{noon_x:.2f}" y="{noon_y:.2f}" text-anchor="end" '
                 f'font-family="{FONT_MONO}" font-size="9" letter-spacing="0.08em" '
                 f'fill="{INK_FAINT}">NOON</text>')
    parts.append(f'<text x="{mid_x:.2f}" y="{mid_y:.2f}" text-anchor="start" '
                 f'font-family="{FONT_MONO}" font-size="9" letter-spacing="0.08em" '
                 f'fill="{INK_FAINT}">MIDNIGHT</text>')

    num = f"{score:.1f}"
    parts.append(f'<text x="{cx:.2f}" y="{cy + 8:.2f}" text-anchor="middle" '
                 f'font-family="{FONT_DISPLAY}" font-weight="600" font-size="{num_size}" '
                 f'fill="{BRASS}">{num}</text>')
    parts.append(f'<text x="{cx:.2f}" y="{cy + 26:.2f}" text-anchor="middle" '
                 f'font-family="{FONT_MONO}" font-size="9" letter-spacing="0.1em" '
                 f'fill="{INK_DIM}">HEADLINE</text>')

    delta = reading["delta"]
    if delta is None:
        move = _no_delta_text(reading, compact)
    else:
        move = f"{delta:+.1f} since previous month"
    parts.append(f'<text x="{cx:.2f}" y="{cy + r + 32:.2f}" text-anchor="middle" '
                 f'font-family="{FONT_SANS}" font-size="12" fill="{INK}">{_esc(move)}</text>')
    if not compact:
        trend = "trend: not available until 12 months of readings exist"
        parts.append(f'<text x="{cx:.2f}" y="{cy + r + 49:.2f}" text-anchor="middle" '
                     f'font-family="{FONT_SANS}" font-size="10.5" fill="{INK_FAINT}">'
                     f'{_esc(trend)}</text>')
    return "\n".join(parts)


def _dial_gauge(cx: float, cy: float, r: float, score: float, color: str,
                 track_w: float = 7, value_w: float = 7) -> str:
    track = _arc_path(cx, cy, r, GAUGE_START, GAUGE_SWEEP)
    frac = max(0.0, min(100.0, score)) / 100.0
    value = _arc_path(cx, cy, r, GAUGE_START, GAUGE_SWEEP * frac)
    needle_angle = GAUGE_START + GAUGE_SWEEP * frac
    parts = []
    if track:
        parts.append(f'<path d="{track}" fill="none" stroke="{TRACK}" '
                      f'stroke-width="{track_w}" stroke-linecap="round"/>')
    if value:
        parts.append(f'<path d="{value}" fill="none" stroke="{color}" '
                      f'stroke-width="{value_w}" stroke-linecap="round"/>')
    parts.append(_needle(cx, cy, r - 1, needle_angle, color, 1.6))
    parts.append(f'<circle cx="{cx}" cy="{cy}" r="2.6" fill="{color}"/>')
    return "\n".join(parts)


def _logo_mark(cx: float, cy: float, r: float, headline: float) -> str:
    """A minimal instrument dial with a needle fixed to the current reading,
    embedded in the face as its logo mark."""
    frac = max(0.0, min(100.0, headline)) / 100.0
    parts = [f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{HAIRLINE}" stroke-width="1.6"/>']
    value = _arc_path(cx, cy, r, GAUGE_START, GAUGE_SWEEP * frac)
    if value:
        parts.append(f'<path d="{value}" fill="none" stroke="{BRASS}" '
                      f'stroke-width="1.8" stroke-linecap="round"/>')
    parts.append(_needle(cx, cy, r - 3, GAUGE_START + GAUGE_SWEEP * frac, BRASS, 1.6))
    parts.append(f'<circle cx="{cx}" cy="{cy}" r="1.8" fill="{BRASS}"/>')
    return "\n".join(parts)


def render_face_svg(reading: dict) -> str:
    """The full face: headline clock plus six dial gauges, for docs/index.md."""
    W, H = 900, 830
    dials = reading["dials"]
    move = ("no prior month" if reading["delta"] is None
            else f"{reading['delta']:+.1f} since previous month")
    desc_lines = [f"{reading['month']} headline {reading['headline']} ({move})."]
    for name in DIAL_ORDER:
        d = dials[name]
        band = f"{d['band'][0]}–{d['band'][1]}" if d.get("band") else "n/a"
        desc_lines.append(f"{d['label']}: {d['score']}, band {band}, {d['confidence']} confidence.")
    if reading.get("synthetic"):
        desc_lines.append("Synthetic data, not a reading.")
    elif reading.get("draft"):
        desc_lines.append("Draft reading, not reviewed.")
    desc = " ".join(desc_lines)

    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
        f'width="100%" role="img" aria-labelledby="hw-title hw-desc">',
        f'<title id="hw-title">Hello_World — {reading["month"]} reading</title>',
        f'<desc id="hw-desc">{_esc(desc)}</desc>',
        f'<rect x="0" y="0" width="{W}" height="{H}" rx="10" fill="{SURFACE}" stroke="{HAIRLINE}"/>',
    ]

    # header: logo + wordmark + status
    svg.append(_wrap_g(_logo_mark(52, 46, 20, reading["headline"])))
    svg.append(f'<text x="86" y="42" font-family="{FONT_DISPLAY}" font-weight="600" '
               f'font-size="24" fill="{INK}">Hello_World</text>')
    svg.append(f'<text x="86" y="60" font-family="{FONT_MONO}" font-size="10.5" '
               f'letter-spacing="0.06em" fill="{INK_DIM}">successor to the Doomsday Clock '
               f'· method v{reading["method_version"]}</text>')
    if reading.get("synthetic"):
        svg.append(f'<text x="{W - 30}" y="42" text-anchor="end" font-family="{FONT_MONO}" '
                   f'font-size="11" font-weight="600" letter-spacing="0.06em" '
                   f'fill="{DRAFT_RED}">SYNTHETIC — NOT A READING</text>')
        svg.append(f'<text x="{W - 30}" y="58" text-anchor="end" font-family="{FONT_MONO}" '
                   f'font-size="10" fill="{INK_FAINT}">invented numbers, format demo only</text>')
    elif reading.get("draft"):
        svg.append(f'<text x="{W - 30}" y="42" text-anchor="end" font-family="{FONT_MONO}" '
                   f'font-size="11" font-weight="600" letter-spacing="0.06em" '
                   f'fill="{DRAFT_RED}">DRAFT — NOT REVIEWED</text>')
        svg.append(f'<text x="{W - 30}" y="58" text-anchor="end" font-family="{FONT_MONO}" '
                   f'font-size="10" fill="{INK_FAINT}">not citable</text>')

    svg.append(f'<line x1="30" y1="82" x2="{W - 30}" y2="82" stroke="{HAIRLINE}"/>')

    # headline clock
    svg.append(_wrap_g(_headline_group(W / 2, 232, 105, reading)))

    svg.append(f'<line x1="30" y1="418" x2="{W - 30}" y2="418" stroke="{HAIRLINE}"/>')
    svg.append(f'<text x="30" y="444" font-family="{FONT_DISPLAY}" font-weight="600" '
               f'font-size="16" fill="{INK}">The six dials</text>')
    svg.append(f'<text x="{W - 30}" y="444" text-anchor="end" font-family="{FONT_MONO}" '
               f'font-size="9.5" letter-spacing="0.05em" fill="{INK_FAINT}">'
               f'0 = NOON · 100 = MIDNIGHT · HIGHER IS WORSE</text>')

    cols, rows = 3, 2
    card_w, card_h = 270, 168
    gap_x, gap_y = 15, 16
    grid_left = (W - (cols * card_w + (cols - 1) * gap_x)) / 2
    grid_top = 466

    for i, name in enumerate(DIAL_ORDER):
        d = dials[name]
        col, row = i % cols, i // cols
        x = grid_left + col * (card_w + gap_x)
        y = grid_top + row * (card_h + gap_y)
        color = DIAL_COLOR[name]
        band = f"{d['band'][0]}–{d['band'][1]}" if d.get("band") else "n/a"
        conf_dot = CONFIDENCE_DOT.get(d["confidence"], INK_FAINT)
        score_text = str(d["score"]) if float(d["score"]).is_integer() else f"{d['score']:.1f}"

        card = [f'<rect x="0" y="0" width="{card_w}" height="{card_h}" rx="5" '
                f'fill="{PANEL}" stroke="{HAIRLINE}"/>']
        card.append(_wrap_g(_dial_gauge(38, 40, 26, d["score"], color), dx=14, dy=10))
        name_w = card_w - 66 - 54  # leave a fixed slot on the right for the score
        card.append(_wrapped_text(d["label"], x=66, y=24, width=name_w,
                                   font=FONT_SANS, size=12.5, color=INK,
                                   line_height=15, max_lines=2, font_weight=600))
        card.append(f'<text x="66" y="66" font-family="{FONT_MONO}" font-size="9.5" '
                    f'fill="{INK_DIM}">band {band} · weight {d["weight"]}</text>')
        card.append(f'<text x="{card_w - 14}" y="38" text-anchor="end" '
                    f'font-family="{FONT_DISPLAY}" font-weight="600" font-size="22" '
                    f'fill="{color}">{score_text}</text>')
        card.append(f'<circle cx="20" cy="86" r="3.2" fill="{conf_dot}"/>')
        card.append(f'<text x="30" y="89.5" font-family="{FONT_MONO}" font-size="9" '
                    f'letter-spacing="0.04em" fill="{INK_DIM}">'
                    f'{d["confidence"].upper()} CONFIDENCE</text>')

        excerpt = _first_sentence(d["rationale"])
        card.append(_wrapped_text(excerpt, x=14, y=110, width=card_w - 28,
                                   font=FONT_SANS, size=10.5, color="#c2bcae",
                                   line_height=13, max_lines=4))

        svg.append(_wrap_g("\n".join(card), dx=x, dy=y))

    footer_y = grid_top + rows * card_h + (rows - 1) * gap_y + 34
    sens = reading["sensitivity"]
    sens_text = " · ".join(f"{k.replace('_', '-')} {v}" for k, v in sens.items())
    svg.append(f'<line x1="30" y1="{footer_y - 20:.0f}" x2="{W - 30}" y2="{footer_y - 20:.0f}" '
               f'stroke="{HAIRLINE}"/>')
    svg.append(f'<text x="30" y="{footer_y:.0f}" font-family="{FONT_MONO}" font-size="9.5" '
               f'fill="{INK_FAINT}">Hello_World is private while the method is drafted '
               f'— this face is a working view, not a publication.</text>')
    svg.append(f'<text x="{W - 30}" y="{footer_y:.0f}" text-anchor="end" '
               f'font-family="{FONT_MONO}" font-size="9.5" fill="{INK_FAINT}">'
               f'sensitivity · {sens_text}</text>')

    svg.append("</svg>")
    return "\n".join(svg)


def render_embed_svg(reading: dict) -> str:
    """A small standalone badge: hand, headline number, delta. Meant to be
    embedded on a page other than docs/index.md — a README, a linked summary
    — so it carries its own background and full accessibility text rather
    than assuming the page around it supplies either."""
    W, H = 260, 212
    cx, cy, r = W / 2, 86, 54
    move = (_no_delta_text(reading, True) if reading["delta"] is None
            else f"{reading['delta']:+.1f} since previous month")
    title = f"Hello_World — {reading['month']}: {reading['headline']} ({move})"
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
        f'width="{W}" height="{H}" role="img" aria-label="{_esc(title)}">',
        f'<title>{_esc(title)}</title>',
        f'<rect x="0" y="0" width="{W}" height="{H}" rx="8" fill="{SURFACE}" stroke="{HAIRLINE}"/>',
        _wrap_g(_headline_group(cx, cy, r, reading, compact=True)),
        f'<text x="{cx:.0f}" y="{H - 14}" text-anchor="middle" font-family="{FONT_MONO}" '
        f'font-size="9" letter-spacing="0.06em" fill="{INK_FAINT}">HELLO_WORLD '
        f'· v{reading["method_version"]}</text>',
        "</svg>",
    ]
    return "\n".join(svg)


def _wrap_g(inner: str, dx: float = 0, dy: float = 0) -> str:
    transform = f' transform="translate({dx},{dy})"' if (dx or dy) else ""
    return f'<g{transform}>\n{inner}\n</g>'


def _first_sentence(text: str) -> str:
    flat = " ".join(text.split())
    for stop in (". ", ".\n"):
        idx = flat.find(stop)
        if idx != -1:
            return flat[: idx + 1]
    return flat


def _wrapped_text(text: str, x: float, y: float, width: float, font: str,
                   size: float, color: str, line_height: float, max_lines: int,
                   font_weight: int = 400) -> str:
    # Rough character budget, not real font metrics: fine at these sizes for a
    # generated face, where "close enough to not overflow the card" is the bar.
    chars_per_line = max(10, int(width / (size * 0.52)))
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if len(candidate) > chars_per_line and current:
            lines.append(current)
            current = word
        else:
            current = candidate
        if len(lines) == max_lines:
            break
    if current and len(lines) < max_lines:
        lines.append(current)
    if len(lines) == max_lines and " ".join(words) != " ".join(lines):
        lines[-1] = lines[-1].rstrip() + "…"

    parts = []
    for i, line in enumerate(lines):
        parts.append(f'<text x="{x}" y="{y + i * line_height}" font-family="{font}" '
                     f'font-weight="{font_weight}" font-size="{size}" '
                     f'fill="{color}">{_esc(line)}</text>')
    return "\n".join(parts)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", required=True, help="YYYY-MM")
    parser.add_argument("--method", default="0.1", help="method version (default 0.1)")
    args = parser.parse_args()

    reading = build_reading(args.month, load_rubric(args.method))

    FACES_DIR.mkdir(parents=True, exist_ok=True)
    face_path = FACES_DIR / f"{args.month}.svg"
    embed_path = FACES_DIR / f"{args.month}-embed.svg"
    face_path.write_text(render_face_svg(reading))
    embed_path.write_text(render_embed_svg(reading))

    print(f"wrote {face_path.relative_to(ROOT)}")
    print(f"wrote {embed_path.relative_to(ROOT)}")
    print()
    print("embed snippet:")
    print(f'<img src="/assets/faces/{args.month}-embed.svg" '
          f'alt="Hello_World {args.month} reading: {reading["headline"]}" '
          f'width="260" height="210">')


if __name__ == "__main__":
    main()
