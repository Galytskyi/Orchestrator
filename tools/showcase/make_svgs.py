"""Generates the SVG pictures of the README, the documents and the page of
the orchestrator into assets/. Run from the root of the repository:

    python tools/showcase/make_svgs.py

Every text goes through `text()`, which estimates its width
(0.6 x font size per character, 0.64 for bold) and checks that it stays
inside the box it is given and inside the canvas.

The English pictures go to assets/<name>.svg; the same pictures in each
language of site/languages/ go to assets/<code>/<name>.svg, their words taken
from that dictionary through `T()` (a text with no translation stays
English). A translated text that leaves its box is listed like an English
one: shorten the translation, it is never cut here.
"""

import os
import sys
from xml.sax.saxutils import escape

import languages

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "assets")

BG = "#0d1117"
PANEL = "#111820"
GRID = "#253040"
ACC = "#10d39e"
AGENT = "#9d8cff"
PHASE = "#4cc2ff"
TXT = "#e6edf3"
MUT = "#8b949e"
FAINT = "#30363d"
FONT = "-apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Consolas, 'Liberation Mono', monospace"

problems = []

# The words of the language being drawn; set by render().
T = languages.Texts("en")


class Canvas:
    def __init__(self, name, w, h):
        self.name = name if T.code == "en" else f"{T.code}/{name}"
        self.w, self.h = w, h
        self.parts = []

    def add(self, s):
        self.parts.append(s)

    def text(self, x, y, s, size, fill=TXT, anchor="start", weight="normal",
             mono=False, box=None, extra=""):
        """box = (left, right): the text must fit between them."""
        per = 0.6 if (mono or weight == "normal") else 0.64
        width = len(s) * per * size
        left = {"start": x, "middle": x - width / 2, "end": x - width}[anchor]
        right = left + width
        lo, hi = box if box else (0, self.w)
        if left < lo - 0.5 or right > hi + 0.5:
            problems.append(f"{self.name}: '{s}' spans {left:.0f}..{right:.0f}, box {lo}..{hi}")
        if y - size < 0 or y + size * 0.3 > self.h:
            problems.append(f"{self.name}: '{s}' at y={y} leaves the canvas")
        family = f' font-family="{MONO}"' if mono else ""
        self.add(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" '
                 f'text-anchor="{anchor}" font-weight="{weight}"{family}{extra}>{escape(s)}</text>')

    def svg(self, style="", defs=""):
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
                f'viewBox="0 0 {self.w} {self.h}" font-family="{FONT}">')
        return ("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n" + head +
                (f"<style>{style}</style>" if style else "") +
                f"<defs>{defs}</defs>" + "".join(self.parts) + "</svg>\n")


def grid_defs(step=22):
    return (f'<pattern id="dots" width="{step}" height="{step}" patternUnits="userSpaceOnUse">'
            f'<circle cx="{step/2}" cy="{step/2}" r="1" fill="{GRID}"/></pattern>'
            f'<radialGradient id="glow"><stop offset="0" stop-color="{ACC}" stop-opacity="0.32"/>'
            f'<stop offset="0.55" stop-color="{ACC}" stop-opacity="0.08"/>'
            f'<stop offset="1" stop-color="{ACC}" stop-opacity="0"/></radialGradient>'
            f'<radialGradient id="vglow"><stop offset="0" stop-color="{AGENT}" stop-opacity="0.22"/>'
            f'<stop offset="1" stop-color="{AGENT}" stop-opacity="0"/></radialGradient>')


def background(c, rx=18, frame=True):
    c.add(f'<rect width="{c.w}" height="{c.h}" rx="{rx}" fill="{BG}"/>')
    c.add(f'<rect width="{c.w}" height="{c.h}" rx="{rx}" fill="url(#dots)"/>')
    if frame:
        c.add(f'<rect x="6" y="6" width="{c.w-12}" height="{c.h-12}" rx="{rx-4}" fill="none" '
              f'stroke="{FAINT}" stroke-dasharray="5 5"/>')


# ---------- icons: drawn around (0, 0), about 24 px wide ----------

BOLT = "M3,-17 L-10,3 L-1,3 L-4,17 L10,-4 L1,-4 Z"

ICONS = {
    "doc": "M-7,-10 h9 l5,5 v15 h-14 z M2,-10 v5 h5 M-4,-1 h8 M-4,3 h8 M-4,7 h5",
    "json": ("M-3,-10 c-3,0 -4,1 -4,4 v2 c0,2 -1,3 -3,4 c2,1 3,2 3,4 v2 c0,3 1,4 4,4 "
             "M3,-10 c3,0 4,1 4,4 v2 c0,2 1,3 3,4 c-2,1 -3,2 -3,4 v2 c0,3 -1,4 -4,4"),
    "cards": "M-9,-6 h14 v14 h-14 z M-5,-10 h14 v14 M-6,-1 h8 M-6,3 h5",
    "merge": "M-6,-6 V6 M7,-3 C7,4 1,9 -3,9",
    "check": "M-5.5,0.5 l3.5,4 l7.5,-8.5",
    "chart": "M-10,9 h20 M-6,9 v-7 M0,9 v-14 M6,9 v-10",
    "ticket": "M-11,-7 h22 v4.5 a2.5,2.5 0 0 0 0,5 v4.5 h-22 v-4.5 a2.5,2.5 0 0 0 0,-5 z M-3,-7 v14",
    "code": "M-7,-7 L-13,0 L-7,7 M7,-7 L13,0 L7,7 M3,-10 L-3,10",
    "lens": "M2.5,2.5 L10,10",
    "shield": "M0,-12 L10,-8 L10,0 C10,7 5,11 0,13 C-5,11 -10,7 -10,0 L-10,-8 Z M-4,0 l3,3 l6,-6",
    "plug": "M-5,-12 v6 M5,-12 v6 M-9,-6 h18 v4 c0,6 -4,9 -9,9 c-5,0 -9,-3 -9,-9 z M0,7 v6",
    # a light bulb: the idea
    "bulb": ("M-4,8 C-4,3 -9,1 -9,-4 C-9,-9 -5,-13 0,-13 C5,-13 9,-9 9,-4 C9,1 4,3 4,8 Z "
             "M-4,11 h8 M-2,14 h4"),
    # a window with code in it: the working software
    "window": "M-11,-9 h22 v18 h-22 z M-11,-4 h22 M-5,0 l-3,3 l3,3 M5,0 l3,3 l-3,3",
}
EXTRA = {  # circles that some icons need
    "merge": [(-6, -9, 3), (-6, 9, 3), (7, -6, 3)],
    "check": [(0, 0, 11)],
    "lens": [(-3, -3, 7.5)],
}


def icon(c, name, x, y, color, scale=1.0, width=1.8):
    sw = width / scale
    c.add(f'<g transform="translate({x:.1f},{y:.1f}) scale({scale})" fill="none" stroke="{color}" '
          f'stroke-width="{sw:.2f}" stroke-linecap="round" stroke-linejoin="round">'
          f'<path d="{ICONS[name]}"/>' +
          "".join(f'<circle cx="{a}" cy="{b}" r="{r}"/>' for a, b, r in EXTRA.get(name, [])) +
          '</g>')


def emblem(c, x, y, scale=1.0, glow=True):
    """Own mark: a gear with a bolt inside."""
    if glow:
        c.add(f'<circle cx="{x}" cy="{y}" r="{70*scale:.1f}" fill="url(#glow)"/>')
    c.add(f'<g transform="translate({x},{y}) scale({scale})">'
          # teeth: a thick dashed ring, ten teeth
          f'<circle r="30" fill="none" stroke="{ACC}" stroke-width="9" '
          f'stroke-dasharray="9.42 9.43" opacity="0.9"/>'
          f'<circle r="25" fill="{BG}" stroke="{ACC}" stroke-width="3"/>'
          f'<circle r="19" fill="none" stroke="{ACC}" stroke-width="1" opacity="0.35" stroke-dasharray="2 3"/>'
          f'<path d="{BOLT}" fill="{ACC}"/></g>')


# ---------- banner ----------

def banner():
    c = Canvas("banner", 1200, 300)
    background(c)
    emblem(c, 150, 150, 1.6)
    c.text(268, 128, "Orchestrator", 56, TXT, weight="bold", box=(268, 950))
    c.text(270, 170, T("for Claude Code"), 30, ACC, weight="600", box=(270, 950))
    c.text(270, 213, T("A plan of tasks in \u2014 a working product out"), 21, TXT, box=(270, 950))
    c.text(270, 250, T("Example: EV Charging Lab, a simulated network of EV charging stations"),
           14, MUT, box=(270, 950))
    # small flow on the right: plan -> run -> product
    y = 150
    c.add(f'<path d="M1004,{y} C1030,{y-26} 1052,{y-26} 1060,{y}" fill="none" stroke="{ACC}" '
          f'stroke-opacity="0.55" stroke-width="1.5" stroke-dasharray="3 4"/>')
    c.add(f'<path d="M1092,{y} C1104,{y+26} 1122,{y+26} 1140,{y}" fill="none" stroke="{ACC}" '
          f'stroke-opacity="0.55" stroke-width="1.5" stroke-dasharray="3 4"/>')
    c.add(f'<rect x="976" y="{y-22}" width="44" height="44" rx="10" fill="{PANEL}" stroke="{FAINT}"/>')
    icon(c, "doc", 998, y, MUT)
    emblem(c, 1076, y, 0.55)
    c.add(f'<rect x="1132" y="{y-22}" width="44" height="44" rx="10" fill="{PANEL}" stroke="{ACC}" '
          f'stroke-opacity="0.6"/>')
    icon(c, "check", 1154, y, ACC)
    c.text(998, y + 44, T("plan"), 12, MUT, anchor="middle")
    c.text(1076, y + 44, T("run"), 12, MUT, anchor="middle")
    c.text(1154, y + 44, T("product"), 12, MUT, anchor="middle", box=(1120, 1192))
    return c.svg(defs=grid_defs())


# ---------- badges ----------

def badges():
    items = [("Claude Code", " \u00b7 ".join([T("skills"), T("subagents"), T("hooks"), "MCP"])),
             (T("run"), f"5 {T('phases')} \u00b7 32 {T('tasks')}"),
             (T("tests"), T("{n} passed", n=459)),
             (T("time"), T.units("9 h 33 min"))]
    size, pad, gap, h = 13, 11, 12, 28
    widths = [(len(a) * 0.6 * size + 2 * pad, len(b) * 0.6 * size + 2 * pad) for a, b in items]
    total = sum(a + b for a, b in widths) + gap * (len(items) - 1)
    c = Canvas("badges", 1000, 36)
    x = (c.w - total) / 2
    y = (c.h - h) / 2
    for (label, value), (wl, wv) in zip(items, widths):
        c.add(f'<g><rect x="{x:.1f}" y="{y}" width="{wl+wv:.1f}" height="{h}" rx="6" fill="#0f2a22"/>'
              f'<rect x="{x:.1f}" y="{y}" width="{wl:.1f}" height="{h}" rx="6" fill="#21262d"/>'
              f'<rect x="{x+wl-6:.1f}" y="{y}" width="6" height="{h}" fill="#21262d"/>'
              f'<rect x="{x:.1f}" y="{y+0.5}" width="{wl+wv:.1f}" height="{h-1}" rx="6" fill="none" '
              f'stroke="{ACC}" stroke-opacity="0.45"/></g>')
        c.text(x + wl / 2, y + 19, label, size, "#c9d1d9", anchor="middle", box=(x, x + wl))
        c.text(x + wl + wv / 2, y + 19, value, size, ACC, anchor="middle",
               box=(x + wl, x + wl + wv))
        x += wl + wv + gap
    return c.svg()


# ---------- how it works ----------

def bez(p0, p1, p2, p3, t):
    u = 1 - t
    return tuple(u**3 * a + 3 * u * u * t * b + 3 * u * t * t * cc + t**3 * d
                 for a, b, cc, d in zip(p0, p1, p2, p3))


def io_box(c, x, y, w, h, ic, title, sub, color):
    c.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{PANEL}" stroke="{color}" '
          f'stroke-opacity="0.55" stroke-dasharray="4 4"/>')
    c.add(f'<rect x="{x+12}" y="{y+h/2-18}" width="36" height="36" rx="9" fill="{BG}" '
          f'stroke="{FAINT}"/>')
    icon(c, ic, x + 30, y + h / 2, color, 0.95)
    c.text(x + 60, y + 28, title, 16, TXT, weight="bold", box=(x + 60, x + w - 10))
    c.text(x + 60, y + 48, sub, 12, MUT, box=(x + 60, x + w - 10))


def io_chip(c, x, y, w, h, ic, title, sub, color):
    """A small box inside a frame: a smaller icon, the title and one short line under it."""
    c.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{PANEL}" stroke="{color}" '
          f'stroke-opacity="0.55" stroke-dasharray="4 4"/>')
    icon(c, ic, x + 22, y + h / 2, color, 0.75)
    c.text(x + 44, y + 20, title, 14, TXT, weight="bold", box=(x + 44, x + w - 8))
    c.text(x + 44, y + 36, sub, 11, MUT, box=(x + 44, x + w - 8))


def how_it_works():
    c = Canvas("how-it-works", 1200, 700)
    background(c)
    c.text(600, 50, T("How it works"), 26, TXT, anchor="middle", weight="bold")
    c.text(600, 76, T("One phrase starts the run; the orchestrator works through every phase to the end"),
           14, MUT, anchor="middle")
    c.text(30, 100, T("INPUT"), 12, ACC, weight="bold", extra=' letter-spacing="2"', box=(30, 120))
    c.text(1170, 100, T("OUTPUT"), 12, ACC, anchor="end", weight="bold", extra=' letter-spacing="2"',
           box=(1060, 1170))

    cx, cy = 600, 277
    left_x, right_x, bw, bh = 30, 900, 270, 64
    rows = [142, 232, 322, 412]
    inputs = [("doc", "plan.md", T("phases and their results")),
              ("doc", "phase-N.md", T("what each phase brings")),
              ("cards", T("task cards"), T("tasks.md: one card per task")),
              ("json", "status.json", T("the status of every task"))]
    outputs = [("merge", T("merged branch"), T("phase by phase into the run")),
               ("check", T("tests passed"), T("build, tests, acceptance")),
               ("chart", T("run reports"), T("time, tokens, agents")),
               ("ticket", T("Tracker (optional)"), T("a copy of the statuses"))]

    # glow and curves first, boxes on top
    c.add(f'<circle cx="{cx}" cy="{cy}" r="200" fill="url(#glow)"/>')
    pulses = []
    for i, ry in enumerate(rows):
        p = [(left_x + bw, ry), (375, ry), (375, cy), (450, cy)]
        c.add(f'<path d="M{p[0][0]},{p[0][1]} C{p[1][0]},{p[1][1]} {p[2][0]},{p[2][1]} {p[3][0]},{p[3][1]}" '
              f'fill="none" stroke="{ACC}" stroke-opacity="0.55" stroke-width="1.6"/>')
        if i in (0, 2):
            pulses.append(bez(*p, 0.45))
        q = [(750, cy), (825, cy), (825, ry), (right_x, ry)]
        c.add(f'<path d="M{q[0][0]},{q[0][1]} C{q[1][0]},{q[1][1]} {q[2][0]},{q[2][1]} {q[3][0]},{q[3][1]}" '
              f'fill="none" stroke="{ACC}" stroke-opacity="0.55" stroke-width="1.6"/>')
        if i in (1, 3):
            pulses.append(bez(*q, 0.55))
        c.add(f'<circle cx="{left_x+bw}" cy="{ry}" r="3" fill="{ACC}"/>')
        c.add(f'<circle cx="{right_x}" cy="{ry}" r="3" fill="{ACC}"/>')

    # bottom panel and the links to it
    py, ph = 480, 200
    c.add(f'<rect x="30" y="{py}" width="1140" height="{ph}" rx="16" fill="{PANEL}" fill-opacity="0.85" '
          f'stroke="{AGENT}" stroke-opacity="0.5" stroke-dasharray="5 5"/>')
    c.text(178, py + 28, T("AGENTS AND TOOLS"), 12, AGENT, weight="bold",
           extra=' letter-spacing="2"', box=(54, 600))
    tools = [("code", T("developer"), T("writes the code of one task"), AGENT),
             ("check", T("tester"), T("checks a task, marks it done"), AGENT),
             ("lens", T("reviewer"), T("reviews a phase at its K"), AGENT),
             ("shield", T("hooks"), T("guard the rules of a run"), ACC),
             ("plug", "MCP", T("Claude drives the product"), ACC)]
    step = 1140 / len(tools)
    ccy = py + 82
    for i, (ic, name, sub, color) in enumerate(tools):
        x = 30 + step * (i + 0.5)
        c.add(f'<path d="M{cx},357 C{cx},430 {x:.1f},420 {x:.1f},{ccy-34}" fill="none" stroke="{color}" '
              f'stroke-opacity="0.45" stroke-width="1.3" stroke-dasharray="3 4"/>')
    for i, (ic, name, sub, color) in enumerate(tools):
        x = 30 + step * (i + 0.5)
        c.add(f'<circle cx="{x:.1f}" cy="{ccy}" r="44" fill="url(#vglow)"/>' if color == AGENT else
              f'<circle cx="{x:.1f}" cy="{ccy}" r="44" fill="url(#glow)" opacity="0.6"/>')
        c.add(f'<circle cx="{x:.1f}" cy="{ccy}" r="32" fill="{BG}" stroke="{color}" stroke-width="1.6"/>')
        icon(c, ic, x, ccy, color, 1.15)
        lo, hi = 30 + step * i + 6, 30 + step * (i + 1) - 6
        c.text(x, ccy + 62, name, 15, TXT, anchor="middle", weight="bold", box=(lo, hi))
        c.text(x, ccy + 82, sub, 12, MUT, anchor="middle", box=(lo, hi))

    for (ic, t, s), ry in zip(inputs, rows):
        io_box(c, left_x, ry - bh / 2, bw, bh, ic, t, s, ACC)
    for (ic, t, s), ry in zip(outputs, rows):
        io_box(c, right_x, ry - bh / 2, bw, bh, ic, t, s, ACC)

    # centre node
    c.add(f'<rect x="450" y="197" width="300" height="160" rx="22" fill="{PANEL}" stroke="{ACC}" '
          f'stroke-width="1.8"/>')
    c.add(f'<rect x="458" y="205" width="284" height="144" rx="16" fill="none" stroke="{ACC}" '
          f'stroke-opacity="0.3" stroke-dasharray="3 4"/>')
    emblem(c, cx, 240, 0.62, glow=False)
    c.text(cx, 293, T("orchestrator"), 24, TXT, anchor="middle", weight="bold", box=(460, 740))
    c.text(cx, 315, T("skill run-tasks"), 14, ACC, anchor="middle", mono=True, box=(460, 740))
    c.text(cx, 338, T("hands out tasks \u00b7 merges branches"), 13, MUT, anchor="middle", box=(460, 740))

    for x, y in pulses:
        c.add(f'<circle class="pulse" cx="{x:.1f}" cy="{y:.1f}" r="7" fill="{ACC}" fill-opacity="0.25"/>'
              f'<circle class="pulse" cx="{x:.1f}" cy="{y:.1f}" r="3.5" fill="{ACC}"/>')
    style = (".pulse{animation:blink 2.4s ease-in-out infinite}"
             "@keyframes blink{0%,100%{opacity:.35}50%{opacity:1}}")
    return c.svg(style=style, defs=grid_defs())


# ---------- how it works, second version: plain words, no file names ----------

def how_it_works_v2():
    c = Canvas("how-it-works-v2", 1200, 700)
    background(c)
    c.text(600, 50, T("How it works"), 26, TXT, anchor="middle", weight="bold")
    c.text(600, 76, T("You write the plan; a team of Claude Code agents builds, tests, reviews and merges it"),
           14, MUT, anchor="middle")
    c.text(30, 94, T("YOU GIVE"), 12, ACC, weight="bold", extra=' letter-spacing="2"', box=(30, 160))
    c.text(1170, 94, T("YOU GET"), 12, ACC, anchor="end", weight="bold", extra=' letter-spacing="2"',
           box=(1040, 1170))

    cx, cy = 600, 277
    left_x, right_x, bw, bh = 30, 900, 270, 64
    # the idea on top; below it one frame with the task cards and the plan of phases,
    # centred on the orchestrator, and one line from the frame into it
    in_rows = [145, 240, 314]
    out_rows = [142, 232, 322, 412]
    inputs = [("bulb", T("Your idea"), T("what the software should do")),
              ("cards", T("Task cards"), T("what to do, when it is done")),
              ("doc", T("Phases (optional)"), T("groups of tasks"))]
    outputs = [("window", T("Working software"), T("built task by task")),
               ("check", T("Tests passed"), T("build, tests, acceptance")),
               ("lens", T("Reviewed code"), T("a review of all the code")),
               ("chart", T("Report of the run"), T("time, tokens, agents"))]
    pad = 12                                   # the frame around the cards and the plan
    in_x = [left_x, left_x + pad, left_x + pad]
    in_w = [bw, bw - 2 * pad, bw - 2 * pad]
    in_h = [bh, 46, 46]
    gy1, gy2 = in_rows[1] - in_h[1] / 2 - 10, in_rows[2] + in_h[2] / 2 + 10

    # glow and curves first, boxes on top
    c.add(f'<circle cx="{cx}" cy="{cy}" r="200" fill="url(#glow)"/>')
    pulses = []
    c.add(f'<rect x="{left_x}" y="{gy1}" width="{bw}" height="{gy2 - gy1}" rx="14" fill="{ACC}" '
          f'fill-opacity="0.04" stroke="{ACC}" stroke-opacity="0.45" stroke-dasharray="5 5"/>')
    # the idea is written as task cards, the cards are grouped into phases: short dashed arrows
    # down the middle of the boxes
    ax = left_x + bw / 2
    tops = [in_rows[0] + bh / 2, in_rows[1] + in_h[1] / 2]
    bottoms = [gy1, in_rows[2] - in_h[2] / 2]
    for y1, y2, label in zip(tops, bottoms, (T("written as"), T("grouped into"))):
        y1, y2 = y1 + 3, y2 - 3
        c.add(f'<path d="M{ax},{y1} L{ax},{y2 - 6}" fill="none" stroke="{ACC}" stroke-opacity="0.7" '
              f'stroke-width="1.6" stroke-dasharray="4 4"/>')
        c.add(f'<path d="M{ax - 5},{y2 - 7} L{ax},{y2} L{ax + 5},{y2 - 7}" fill="none" stroke="{ACC}" '
              f'stroke-opacity="0.9" stroke-width="1.6" stroke-linejoin="round"/>')
        c.text(ax + 14, (y1 + y2) / 2 + 4, label, 12, MUT, box=(ax + 14, left_x + bw))
    d = f"M{left_x + bw},{cy} L450,{cy}"
    c.add(f'<path d="{d}" fill="none" stroke="{ACC}" stroke-opacity="0.55" stroke-width="1.6"/>')
    pulses.append((d, "in"))
    c.add(f'<circle cx="{left_x + bw}" cy="{cy}" r="3" fill="{ACC}"/>')
    for i, ry in enumerate(out_rows):
        q = [(750, cy), (825, cy), (825, ry), (right_x, ry)]
        d = f"M{q[0][0]},{q[0][1]} C{q[1][0]},{q[1][1]} {q[2][0]},{q[2][1]} {q[3][0]},{q[3][1]}"
        c.add(f'<path d="{d}" fill="none" stroke="{ACC}" stroke-opacity="0.55" stroke-width="1.6"/>')
        pulses.append((d, "out"))
        c.add(f'<circle cx="{right_x}" cy="{ry}" r="3" fill="{ACC}"/>')

    # bottom panel: the team
    py, ph = 480, 200
    c.add(f'<rect x="30" y="{py}" width="1140" height="{ph}" rx="16" fill="{PANEL}" fill-opacity="0.85" '
          f'stroke="{AGENT}" stroke-opacity="0.5" stroke-dasharray="5 5"/>')
    # between the links to the developer and to the tester, so that no link crosses it
    c.text(230, py + 28, T("THE TEAM OF AGENTS"), 12, AGENT, weight="bold",
           extra=' letter-spacing="2"', box=(230, 420))
    team = [("code", T("developer"), T("writes the code of one task"), AGENT),
            ("check", T("tester"), T("checks that a task is done"), AGENT),
            ("lens", T("reviewer"), T("reviews all the code"), AGENT),
            ("shield", T("guard rails"), T("keep every agent to the rules"), ACC)]
    step = 1140 / len(team)
    ccy = py + 82
    for i, (ic, name, sub, color) in enumerate(team):
        x = 30 + step * (i + 0.5)
        c.add(f'<path d="M{cx},357 C{cx},430 {x:.1f},420 {x:.1f},{ccy-34}" fill="none" stroke="{color}" '
              f'stroke-opacity="0.45" stroke-width="1.3" stroke-dasharray="3 4"/>')
    for i, (ic, name, sub, color) in enumerate(team):
        x = 30 + step * (i + 0.5)
        c.add(f'<circle cx="{x:.1f}" cy="{ccy}" r="44" fill="url(#vglow)"/>' if color == AGENT else
              f'<circle cx="{x:.1f}" cy="{ccy}" r="44" fill="url(#glow)" opacity="0.6"/>')
        c.add(f'<circle cx="{x:.1f}" cy="{ccy}" r="32" fill="{BG}" stroke="{color}" stroke-width="1.6"/>')
        icon(c, ic, x, ccy, color, 1.15)
        lo, hi = 30 + step * i + 6, 30 + step * (i + 1) - 6
        c.text(x, ccy + 62, name, 15, TXT, anchor="middle", weight="bold", box=(lo, hi))
        c.text(x, ccy + 82, sub, 12, MUT, anchor="middle", box=(lo, hi))

    for i, ((ic, t, s), ry, x, w, h) in enumerate(zip(inputs, in_rows, in_x, in_w, in_h)):
        (io_box if i == 0 else io_chip)(c, x, ry - h / 2, w, h, ic, t, s, ACC)
    for (ic, t, s), ry in zip(outputs, out_rows):
        io_box(c, right_x, ry - bh / 2, bw, bh, ic, t, s, ACC)

    # centre node
    c.add(f'<rect x="450" y="197" width="300" height="160" rx="22" fill="{PANEL}" stroke="{ACC}" '
          f'stroke-width="1.8"/>')
    c.add(f'<rect x="458" y="205" width="284" height="144" rx="16" fill="none" stroke="{ACC}" '
          f'stroke-opacity="0.3" stroke-dasharray="3 4"/>')
    emblem(c, cx, 240, 0.62, glow=False)
    c.text(cx, 293, T("Orchestrator"), 24, TXT, anchor="middle", weight="bold", box=(460, 740))
    c.text(cx, 315, T("+ a team of agents"), 14, ACC, anchor="middle", weight="600", box=(460, 740))
    c.text(cx, 338, T("hands out tasks \u00b7 merges the work"), 13, MUT, anchor="middle", box=(460, 740))

    # dots run along the links: first from the inputs into the orchestrator, then out to the results
    # (SMIL animateMotion: works in an SVG shown through <img>, no script)
    cycle = 3.2
    for d, side in pulses:
        points, times = ("0;1;1", "0;0.5;1") if side == "in" else ("0;0;1", "0;0.5;1")
        shown = "0;1;1;0;0;0" if side == "in" else "0;0;0;1;1;0"
        shown_at = "0;0.04;0.46;0.5;0.54;1" if side == "in" else "0;0.5;0.54;0.58;0.96;1"
        c.add(f'<g opacity="0"><circle r="7" fill="{ACC}" fill-opacity="0.25"/>'
              f'<circle r="3.5" fill="{ACC}"/>'
              f'<animateMotion dur="{cycle}s" repeatCount="indefinite" calcMode="linear" '
              f'keyPoints="{points}" keyTimes="{times}" path="{d}"/>'
              f'<animate attributeName="opacity" dur="{cycle}s" repeatCount="indefinite" '
              f'values="{shown}" keyTimes="{shown_at}"/></g>')
    return c.svg(defs=grid_defs())


# ---------- branches ----------

def branches():
    c = Canvas("branches", 1200, 420)
    background(c)
    Y_MAIN, Y_RUN, Y_PH, Y_T1, Y_T2 = 80, 145, 215, 280, 335
    c.text(24, 36, T("Branches of a run"), 20, TXT, weight="bold")
    c.text(1176, 36, T("names as the orchestrator makes them, phase branches on"), 13, MUT, anchor="end")

    for y, label in [(Y_MAIN, T("default branch")), (Y_RUN, T("run branch")), (Y_PH, T("phase branch"))]:
        c.text(24, y + 4, label, 13, MUT, box=(24, 150))
    c.text(24, (Y_T1 + Y_T2) / 2 + 4, T("task branches"), 13, MUT, box=(24, 150))
    for y in (Y_MAIN, Y_RUN, Y_PH, Y_T1, Y_T2):
        c.add(f'<line x1="160" y1="{y}" x2="1176" y2="{y}" stroke="{FAINT}" stroke-opacity="0.45" '
              f'stroke-dasharray="1 5"/>')

    def line(x1, x2, y, color, dash=None, width=2.4):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        c.add(f'<line x1="{x1}" y1="{y}" x2="{x2}" y2="{y}" stroke="{color}" stroke-width="{width}" '
              f'stroke-linecap="round"{d}/>')

    def curve(x1, y1, x2, y2, color, width=2.4):
        m = (x1 + x2) / 2
        c.add(f'<path d="M{x1},{y1} C{m},{y1} {m},{y2} {x2},{y2}" fill="none" stroke="{color}" '
              f'stroke-width="{width}" stroke-linecap="round"/>')

    def commit(x, y, color):
        c.add(f'<circle cx="{x}" cy="{y}" r="4.5" fill="{BG}" stroke="{color}" stroke-width="2"/>')

    def merge_dot(x, y, color):
        c.add(f'<circle cx="{x}" cy="{y}" r="6" fill="{color}" stroke="{BG}" stroke-width="2"/>')

    def task(fork_x, start_x, end_x, merge_x, y, commits, name):
        curve(fork_x, Y_PH, start_x, y, AGENT)
        line(start_x, end_x, y, AGENT)
        curve(end_x, y, merge_x, Y_PH, AGENT)
        for x in commits:
            commit(x, y, AGENT)
        c.text(start_x, y + 17, name, 11, AGENT, mono=True)
        return merge_x

    def checkpoint(x, label):
        c.add(f'<circle cx="{x}" cy="{Y_PH}" r="26" fill="url(#glow)"/>')
        c.add(f'<circle cx="{x}" cy="{Y_PH}" r="13" fill="{BG}" stroke="{ACC}" stroke-width="2.2"/>')
        c.text(x, Y_PH + 4, label, 11, ACC, anchor="middle", weight="bold", box=(x - 12, x + 12))
        c.text(x, Y_PH - 21, T("checkpoint"), 11, MUT, anchor="middle")

    # main and the run branch
    line(170, 1176, Y_MAIN, MUT, width=2)
    commit(190, Y_MAIN, MUT)
    c.text(170, Y_MAIN - 12, "main", 12, MUT, mono=True)
    curve(215, Y_MAIN, 255, Y_RUN, ACC)
    line(255, 1110, Y_RUN, ACC)
    line(1110, 1172, Y_RUN, ACC, dash="2 6")
    commit(255, Y_RUN, ACC)
    c.text(268, Y_RUN - 12, "run", 12, ACC, mono=True, box=(268, 300))

    # phase 1
    curve(280, Y_RUN, 320, Y_PH, PHASE)
    line(320, 765, Y_PH, PHASE)
    c.text(332, Y_PH - 12, "run-phase-1", 12, PHASE, mono=True, box=(332, 420))
    merges = []
    merges.append(task(340, 380, 490, 530, Y_T2, [410, 450], "task/1.3-\u2026"))
    merges.append(task(360, 400, 465, 500, Y_T1, [425, 448], "task/1.2-\u2026"))
    merges.append(task(545, 580, 620, 650, Y_T1, [600], "task/1.4-\u2026"))
    curve(655, Y_PH, 690, Y_T2, AGENT)
    line(690, 720, Y_T2, AGENT)
    curve(720, Y_T2, 750, Y_PH, AGENT)
    commit(705, Y_T2, AGENT)
    c.text(690, Y_T2 + 17, "task/K1-fixes", 11, AGENT, mono=True, box=(690, 860))
    for x in merges:
        merge_dot(x, Y_PH, PHASE)
    checkpoint(750, "K1")
    curve(765, Y_PH, 800, Y_RUN, PHASE)
    merge_dot(800, Y_RUN, ACC)
    c.text(800, Y_RUN - 12, T("phase {n} merged", n=1), 11, MUT, anchor="middle", box=(745, 860))

    # phase 2, the same way
    curve(815, Y_RUN, 850, Y_PH, PHASE)
    line(850, 1072, Y_PH, PHASE)
    c.text(862, Y_PH - 12, "run-phase-2", 12, PHASE, mono=True, box=(862, 980))
    merges = []
    merges.append(task(860, 895, 990, 1020, Y_T2, [925, 960], "task/2.3-\u2026"))
    merges.append(task(878, 915, 970, 1000, Y_T1, [942], "task/2.2-\u2026"))
    for x in merges:
        merge_dot(x, Y_PH, PHASE)
    checkpoint(1060, "K2")
    curve(1072, Y_PH, 1105, Y_RUN, PHASE)
    merge_dot(1105, Y_RUN, ACC)
    c.text(1105, Y_RUN - 12, T("phase {n} merged", n=2), 11, MUT, anchor="middle", box=(1050, 1176))

    c.text(24, 385, T("Each task gets its own branch task/<id>-<name> from the phase branch and its own "
                      "working folder; tasks that do not wait for each other run side by side."), 12, MUT,
           box=(24, 1176))
    c.text(24, 405, T("Every merge is --no-ff, built and tested before the commit. A phase reaches the "
                      "run branch only after its checkpoint K: review and full test."), 12, MUT, box=(24, 1176))
    return c.svg(defs=grid_defs())


PICTURES = [("banner", banner), ("badges", badges), ("how-it-works", how_it_works),
            ("how-it-works-v2", how_it_works_v2), ("branches", branches)]


def render(texts):
    """{file name: SVG text} of every picture in the language of `texts`."""
    global T
    T = texts
    return {name + ".svg": make() for name, make in PICTURES}


def folder(code):
    """Where the pictures of a language go."""
    return OUT if code == "en" else os.path.join(OUT, code)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    for code in ["en"] + [code for code, _ in languages.languages()]:
        os.makedirs(folder(code), exist_ok=True)
        for name, svg in render(languages.Texts(code)).items():
            with open(os.path.join(folder(code), name), "w", encoding="utf-8", newline="\n") as f:
                f.write(svg)
    if problems:
        print("\n".join(problems))
        sys.exit(1)
    print("ok")


if __name__ == "__main__":
    main()
