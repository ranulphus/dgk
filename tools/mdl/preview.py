"""preview.py - pictures of a model for checking it by eye (mdl.py preview, mdl.py build --preview).

A small software renderer (orthographic, z-buffered, Gouraud-shaded from the triangles' corner normals, a dark
outline round each part) draws:
  <model>.png          a contact sheet: a row a level that differs from the one before it, a column a view (front,
                       right, top, three-quarter), every picture at one scale; the named points marked (a dot, its
                       direction, its name); the model's size, a scale bar and the materials' colours at the top
  <model>-<clip>.png   each clip as a strip of 8 frames over its length (three-quarter and right views)
Clarity before beauty: a fixed light from above-front-left (the same in every view, so a face reads the same
everywhere), an ambient and a little light from the viewer so no face the view shows is black. Glowing and unlit
materials are drawn flat at their own colour.

The frame is the models' (docs/models.md): x the model's right, y up, z forward. So the front view (from +z) shows
the model's right on the picture's left; the right view (from +x) has the nose on the picture's right; the top
view (from +y) has the nose up. Each column's heading draws the axes as the view sees them.
"""
import math
import os
import sys
from array import array

from .model import (LEVELS, LEVEL_NAMES, F_GLOW, F_UNLIT, F_TWO_SIDED, F_GLASS, pose_world, clip_angles, world_tris,
                    apply3, add, sub, dot, cross, unit, bounds)
from .png import write_png


# ---- colours: packed 0xRRGGBB ints --------------------------------------------------------------------------------

def rgb(r, g, b):
    return (int(r) << 16) | (int(g) << 8) | int(b)


SHEET_BG = rgb(196, 196, 196)       # between the pictures
CELL_BG = rgb(222, 222, 222)        # behind the model
INK = rgb(24, 24, 24)               # text
EDGE = rgb(40, 40, 40)              # the outline round the model
HALO = rgb(240, 240, 240)           # round small text drawn over the model
AXIS_RGB = (rgb(210, 40, 40), rgb(30, 150, 40), rgb(40, 80, 220))     # x, y, z
POINT_RGB = (rgb(230, 20, 20), rgb(20, 90, 255), rgb(0, 170, 60), rgb(220, 0, 200), rgb(255, 120, 0),
             rgb(0, 170, 190), rgb(130, 50, 220), rgb(160, 120, 0))

# the light: toward it (from above, front, left), its share, the ambient and the viewer's fill
LIGHT = unit((-0.45, 0.75, 0.5))
AMBIENT, DIFFUSE, FILL = 0.38, 0.55, 0.25
SHADES = 64                         # shading steps a material
SHADE_MAX = 1.2                     # the brightest step's intensity
PAD = 8                             # palette entries before and after (interpolation may stray a little)
OCCLUDE_PX = 2.5                    # depth (in pixels) behind a surface for a point to count as hidden
CREASE_PX = 2.5                     # a jump in depth (in pixels) outlined as an edge between parts


# ---- a 5x7 font (capitals, digits, a few signs; small letters drawn as capitals) ----------------------------------

_GLYPHS = {
    "A": ".###. #...# #...# ##### #...# #...# #...#", "B": "####. #...# #...# ####. #...# #...# ####.",
    "C": ".###. #...# #.... #.... #.... #...# .###.", "D": "####. #...# #...# #...# #...# #...# ####.",
    "E": "##### #.... #.... ####. #.... #.... #####", "F": "##### #.... #.... ####. #.... #.... #....",
    "G": ".###. #...# #.... #.### #...# #...# .####", "H": "#...# #...# #...# ##### #...# #...# #...#",
    "I": ".###. ..#.. ..#.. ..#.. ..#.. ..#.. .###.", "J": "..### ...#. ...#. ...#. ...#. #..#. .##..",
    "K": "#...# #..#. #.#.. ##... #.#.. #..#. #...#", "L": "#.... #.... #.... #.... #.... #.... #####",
    "M": "#...# ##.## #.#.# #.#.# #...# #...# #...#", "N": "#...# #...# ##..# #.#.# #..## #...# #...#",
    "O": ".###. #...# #...# #...# #...# #...# .###.", "P": "####. #...# #...# ####. #.... #.... #....",
    "Q": ".###. #...# #...# #...# #.#.# #..#. .##.#", "R": "####. #...# #...# ####. #.#.. #..#. #...#",
    "S": ".#### #.... #.... .###. ....# ....# ####.", "T": "##### ..#.. ..#.. ..#.. ..#.. ..#.. ..#..",
    "U": "#...# #...# #...# #...# #...# #...# .###.", "V": "#...# #...# #...# #...# #...# .#.#. ..#..",
    "W": "#...# #...# #...# #.#.# #.#.# #.#.# .#.#.", "X": "#...# #...# .#.#. ..#.. .#.#. #...# #...#",
    "Y": "#...# #...# .#.#. ..#.. ..#.. ..#.. ..#..", "Z": "##### ....# ...#. ..#.. .#... #.... #####",
    "0": ".###. #...# #..## #.#.# ##..# #...# .###.", "1": "..#.. .##.. ..#.. ..#.. ..#.. ..#.. .###.",
    "2": ".###. #...# ....# ...#. ..#.. .#... #####", "3": "##### ...#. ..#.. ...#. ....# #...# .###.",
    "4": "...#. ..##. .#.#. #..#. ##### ...#. ...#.", "5": "##### #.... ####. ....# ....# #...# .###.",
    "6": "..##. .#... #.... ####. #...# #...# .###.", "7": "##### ....# ...#. ..#.. .#... .#... .#...",
    "8": ".###. #...# #...# .###. #...# #...# .###.", "9": ".###. #...# #...# .#### ....# ...#. .##..",
    " ": "..... ..... ..... ..... ..... ..... .....", ".": "..... ..... ..... ..... ..... .##.. .##..",
    ",": "..... ..... ..... ..... .##.. ..#.. .#...", ":": "..... .##.. .##.. ..... .##.. .##.. .....",
    ";": "..... .##.. .##.. ..... .##.. ..#.. .#...", "-": "..... ..... ..... ##### ..... ..... .....",
    "+": "..... ..#.. ..#.. ##### ..#.. ..#.. .....", "=": "..... ..... ##### ..... ##### ..... .....",
    "/": "..... ....# ...#. ..#.. .#... #.... .....", "(": "...#. ..#.. .#... .#... .#... ..#.. ...#.",
    ")": ".#... ..#.. ...#. ...#. ...#. ..#.. .#...", "_": "..... ..... ..... ..... ..... ..... #####",
    "%": "##... ##..# ...#. ..#.. .#... #..## ...##", "#": ".#.#. .#.#. ##### .#.#. ##### .#.#. .#.#.",
    "*": "..... ..#.. #.#.# .###. #.#.# ..#.. .....", "<": "...#. ..#.. .#... #.... .#... ..#.. ...#.",
    ">": ".#... ..#.. ...#. ....# ...#. ..#.. .#...", "?": ".###. #...# ....# ...#. ..#.. ..... ..#..",
    "!": "..#.. ..#.. ..#.. ..#.. ..#.. ..... ..#..", "'": "..#.. ..#.. .#... ..... ..... ..... .....",
    '"': ".#.#. .#.#. ..... ..... ..... ..... .....", "[": ".###. .#... .#... .#... .#... .#... .###.",
    "]": ".###. ...#. ...#. ...#. ...#. ...#. .###.", "|": "..#.. ..#.. ..#.. ..#.. ..#.. ..#.. ..#..",
}
# each glyph as the (x, y) of its lit dots
FONT = {ch: [(x, y) for y, row in enumerate(rows.split()) for x, c in enumerate(row) if c == "#"]
        for ch, rows in _GLYPHS.items()}


def text_width(s, scale=1):
    return max(0, len(s) * 6 * scale - scale)


# ---- a picture -----------------------------------------------------------------------------------------------------

class Canvas:
    """An image as packed 0xRRGGBB ints, rows top first. Drawing is clipped to its edges."""

    def __init__(self, w, h, colour):
        self.w, self.h = w, h
        self.px = [colour] * (w * h)

    def rect(self, x, y, w, h, colour):
        x0, y0, x1, y1 = max(0, x), max(0, y), min(self.w, x + w), min(self.h, y + h)
        if x1 <= x0:
            return
        run = [colour] * (x1 - x0)
        for yy in range(y0, y1):
            o = yy * self.w
            self.px[o + x0:o + x1] = run

    def frame(self, x, y, w, h, colour):
        self.rect(x, y, w, 1, colour)
        self.rect(x, y + h - 1, w, 1, colour)
        self.rect(x, y, 1, h, colour)
        self.rect(x + w - 1, y, 1, h, colour)

    def dot(self, x, y, colour):
        if 0 <= x < self.w and 0 <= y < self.h:
            self.px[y * self.w + x] = colour

    def line(self, x0, y0, x1, y1, colour):
        n = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
        for i in range(n + 1):
            f = i / n
            self.dot(int(round(x0 + (x1 - x0) * f)), int(round(y0 + (y1 - y0) * f)), colour)

    def disc(self, cx, cy, r, colour, ring=None):
        """A filled circle; with ring, its rim in that colour."""
        ir = int(math.ceil(r))
        for dy in range(-ir, ir + 1):
            for dx in range(-ir, ir + 1):
                d = math.sqrt(dx * dx + dy * dy)
                if d <= r:
                    self.dot(cx + dx, cy + dy, ring if ring is not None and d > r - 1.2 else colour)

    def circle(self, cx, cy, r, colour):
        n = max(12, int(r * 7))
        for i in range(n):
            a = 2 * math.pi * i / n
            self.dot(int(round(cx + r * math.cos(a))), int(round(cy + r * math.sin(a))), colour)

    def text(self, x, y, s, colour, scale=1, halo=None):
        """Text from its top-left corner (7 * scale tall); with halo, ringed in that colour. Returns its width."""
        if halo is not None:
            for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, 1), (-1, 1), (1, -1)):
                self.text(x + ox, y + oy, s, halo, scale)
        cx = x
        for ch in s.upper():
            for gx, gy in FONT.get(ch, FONT["?"]):
                if scale == 1:
                    self.dot(cx + gx, y + gy, colour)
                else:
                    self.rect(cx + gx * scale, y + gy * scale, scale, scale, colour)
            cx += 6 * scale
        return text_width(s, scale)

    def blit(self, other, x, y):
        """Another canvas, its top-left corner at (x, y) (wholly inside this one)."""
        for yy in range(other.h):
            o = (y + yy) * self.w + x
            self.px[o:o + other.w] = other.px[yy * other.w:(yy + 1) * other.w]

    def save(self, path):
        words = array("I", self.px)
        if sys.byteorder == "big":
            words.byteswap()
        raw = words.tobytes()                       # B, G, R, 0 per pixel
        out = bytearray(self.w * self.h * 3)
        out[0::3], out[1::3], out[2::3] = raw[2::4], raw[1::4], raw[0::4]
        write_png(path, self.w, self.h, bytes(out))


# ---- views ---------------------------------------------------------------------------------------------------------

class View:
    """An orthographic view: the model's directions to the picture's right (r) and up (u), and toward the viewer
    (d; a larger dot with d is nearer)."""

    def __init__(self, name, note, r, d):
        self.name, self.note = name, note
        self.r, self.d = unit(r), unit(d)
        self.u = unit(cross(self.r, self.d))


def _three_quarter(az=38.0, el=26.0):
    """From front-right-above: az degrees round from the front toward the right, el up."""
    a, e = math.radians(az), math.radians(el)
    return View("3/4", "FROM FRONT-RIGHT-ABOVE", (-math.cos(a), 0.0, math.sin(a)),
                (math.sin(a) * math.cos(e), math.sin(e), math.cos(a) * math.cos(e)))


FRONT = View("FRONT", "FROM +Z, LOOKING BACK", (-1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
RIGHT = View("RIGHT", "FROM +X, NOSE RIGHT", (0.0, 0.0, 1.0), (1.0, 0.0, 0.0))
TOP = View("TOP", "FROM +Y, NOSE UP", (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
THREE_Q = _three_quarter()
SHEET_VIEWS = (FRONT, RIGHT, TOP, THREE_Q)


def fit(points, views, size, margin=10):
    """One scale (pixels a metre) for every view so the points fit each picture, and each view's centre (its
    picture-right, picture-up coordinates)."""
    s, centres = None, []
    for v in views:
        rs = [dot(p, v.r) for p in points] or [0.0]
        us = [dot(p, v.u) for p in points] or [0.0]
        centres.append(((min(rs) + max(rs)) / 2, (min(us) + max(us)) / 2))
        for ext in (max(rs) - min(rs), max(us) - min(us)):
            if ext > 1e-9:
                k = (size - 2 * margin) / ext
                s = k if s is None else min(s, k)
    return s or 1.0, centres


# ---- the renderer ------------------------------------------------------------------------------------------------

def palettes(materials):
    """Each material's colours by shading step (PAD entries of slack each end), whether it's lit, its alpha,
    whether it's two-sided."""
    out = []
    for m in materials:
        r, g, b = m.rgb
        lit = not (m.flags & (F_GLOW | F_UNLIT))
        if m.flags & F_GLOW:                            # glowing: brighter than its colour, as if lit from within
            r, g, b = (c + (255 - c) * 0.25 for c in (r, g, b))
        steps = []
        for k in range(SHADES):
            f = k / (SHADES - 1) * SHADE_MAX if lit else 1.0
            steps.append(rgb(min(255, r * f), min(255, g * f), min(255, b * f)))
        out.append(([steps[0]] * PAD + steps + [steps[-1]] * PAD, lit, m.alpha, bool(m.flags & F_TWO_SIDED), m))
    return out


# ---- the games' looks (--look NAME): each game's own lighting of a corner (dgk_model_colour's curves, 2026-12-15),
# from the preview's light (LIGHT) so every side still reads; the file's colours, the model's own paint ---------------

def _look_echoes(n, m, v):
    """Echoes' shipmesh: ambient 0.46, sun 0.54 wrapped 0.35; a white highlight toward the eye by the shine."""
    if m.flags & (F_GLOW | F_UNLIT):
        return m.rgb
    nd = dot(n, LIGHT)
    w = nd * 0.65 + 0.35
    shade = 0.46 + 0.54 * min(1.0, max(0.0, w))
    add = 0.0
    if m.glint > 0 and nd > 0:
        h = unit((LIGHT[0] + v[0], LIGHT[1] + v[1], LIGHT[2] + v[2]))
        add = m.glint * 0.6 * max(0.0, dot(n, h)) ** 32
    return tuple(max(0, min(255, int((c / 255.0 * shade + add) * 255))) for c in m.rgb)


_PI_H = unit((LIGHT[0], LIGHT[1] + 1.0, LIGHT[2]))


def _look_pi(n, m, v=None):
    """Pilot Islands' craft.c: ambient 0.45, sun 0.7 (its terrain's day), a white glint between the sun and up."""
    if m.flags & (F_GLOW | F_UNLIT):
        return m.rgb
    d = max(0.0, dot(n, LIGHT))
    h = max(0.0, dot(n, _PI_H)) ** 16 * 0.35 * (2.1 / 1.35)
    return tuple(255 if cc >= 1 else int(cc * 255) for cc in (c / 255.0 * (0.45 + 0.7 * d) + h for c in m.rgb))


_FW_H = (-0.257, 0.935, -0.24)                 # (Fifth Wheel's overhead glint, in the models' frame)


def _look_fw(n, m, v=None):
    """Fifth Wheel's mesh.c: 0.58 + 0.42 of the sun, a fixed overhead glint, truncated."""
    if m.flags & (F_GLOW | F_UNLIT):
        return m.rgb
    light = 0.58 + 0.42 * max(0.0, dot(n, LIGHT))
    g = int(255 * 0.5 * max(0.0, dot(n, _FW_H)) ** 16)
    return tuple(min(255, int(min(255.0, c * light)) + g) for c in m.rgb)


LOOKS = {"echoes": _look_echoes, "pi": _look_pi, "fw": _look_fw}
_look = None                                    # render()'s look, while it draws


def shade_index(n, view, lit, ao=255):
    """A corner's shading step (with the palette's slack) from its normal and its baked shading."""
    if not lit:
        return PAD + SHADES - 1.0
    i = (AMBIENT + DIFFUSE * max(0.0, dot(n, LIGHT)) + FILL * max(0.0, dot(n, view.d))) * ao / 255.0
    return PAD + min(1.0, i / SHADE_MAX) * (SHADES - 1)


class Picture:
    """One view of some triangles: a canvas and its depth (pixels toward the viewer; None where empty)."""

    def __init__(self, size, view, s, centre):
        self.size, self.view, self.s = size, view, s
        self.cu, self.cv = centre
        self.canvas = Canvas(size, size, CELL_BG)
        self.depth = [None] * (size * size)

    def project(self, p):
        """A point's picture x, y and depth (all in pixels)."""
        v, h = self.view, self.size / 2
        return (h + (dot(p, v.r) - self.cu) * self.s, h - (dot(p, v.u) - self.cv) * self.s, dot(p, v.d) * self.s)

    def draw(self, tris, pals):
        """The triangles [(corners, normals, material)]: opaque ones z-buffered, then the outline, then the
        see-through ones (alpha below 255) back to front, blended."""
        clear = []
        for t in tris:
            if pals[t[2]][2] < 255:
                clear.append(t)
            else:
                self._tri(t, pals, None)
        self._outline()
        clear.sort(key=lambda t: sum(dot(q, self.view.d) for q in t[0]))
        for t in clear:
            self._tri(t, pals, pals[t[2]][2] / 255.0)

    def _tri(self, tri, pals, alpha):
        p, n, mi, ao = tri
        pal, lit, _, two_sided, mat = pals[mi]
        ao = ao or (255, 255, 255)
        view, size = self.view, self.size
        (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) = (self.project(q) for q in p)
        area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
        if abs(area) < 1e-9:
            return                                      # edge-on
        if two_sided and dot(cross(sub(p[1], p[0]), sub(p[2], p[0])), view.d) < 0:
            n = tuple((-q[0], -q[1], -q[2]) for q in n)   # its back seen: lit as its front
        if _look:
            return self._tri_rgb(p, n, mat, alpha, ao)
        i0, i1, i2 = (shade_index(q, view, lit, a) for q, a in zip(n, ao))
        # depth and shade are planes over the picture: their steps a pixel across and down
        dzdx = ((z1 - z0) * (y2 - y0) - (z2 - z0) * (y1 - y0)) / area
        dzdy = ((x1 - x0) * (z2 - z0) - (x2 - x0) * (z1 - z0)) / area
        didx = ((i1 - i0) * (y2 - y0) - (i2 - i0) * (y1 - y0)) / area
        didy = ((x1 - x0) * (i2 - i0) - (x2 - x0) * (i1 - i0)) / area
        # the corners top to bottom, for each row's span between the long edge and a short one
        (ax, ay), (bx, by), (cx, cy) = sorted(((x0, y0), (x1, y1), (x2, y2)), key=lambda c: c[1])
        ya, yb = max(0, math.ceil(ay - 0.5)), min(size - 1, math.floor(cy - 0.5))
        px, zb = self.canvas.px, self.depth
        for y in range(ya, yb + 1):
            yc = y + 0.5
            xl = ax + (yc - ay) * (cx - ax) / (cy - ay)
            if yc < by:
                xr = ax + (yc - ay) * (bx - ax) / (by - ay)
            elif cy > by:
                xr = bx + (yc - by) * (cx - bx) / (cy - by)
            else:
                xr = bx
            if xl > xr:
                xl, xr = xr, xl
            xa, xb = max(0, math.ceil(xl - 0.5 - 1e-7)), min(size - 1, math.floor(xr - 0.5 + 1e-7))
            if xa > xb:
                continue
            fx, fy = xa + 0.5 - x0, yc - y0
            z = z0 + dzdx * fx + dzdy * fy
            i = i0 + didx * fx + didy * fy
            row = y * size
            for o in range(row + xa, row + xb + 1):
                d = zb[o]
                if d is None or z > d:
                    if alpha is None:
                        zb[o] = z
                        px[o] = pal[int(i)]
                    else:
                        px[o] = _blend(pal[int(i)], px[o], alpha)
                z += dzdx
                i += didx

    def _tri_rgb(self, p, n, mat, alpha, ao):
        """A triangle in a game's look: each corner's colour by the game's lighting, blended across (Gouraud)."""
        size = self.size
        (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) = (self.project(q) for q in p)
        area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
        c0, c1, c2 = (tuple(c * a / 255.0 for c in LOOKS[_look](q, mat, self.view.d)) for q, a in zip(n, ao))
        dzdx = ((z1 - z0) * (y2 - y0) - (z2 - z0) * (y1 - y0)) / area
        dzdy = ((x1 - x0) * (z2 - z0) - (x2 - x0) * (z1 - z0)) / area
        dc = [(((c1[k] - c0[k]) * (y2 - y0) - (c2[k] - c0[k]) * (y1 - y0)) / area,
               ((x1 - x0) * (c2[k] - c0[k]) - (x2 - x0) * (c1[k] - c0[k])) / area) for k in range(3)]
        (ax, ay), (bx, by), (cx, cy) = sorted(((x0, y0), (x1, y1), (x2, y2)), key=lambda c: c[1])
        ya, yb = max(0, math.ceil(ay - 0.5)), min(size - 1, math.floor(cy - 0.5))
        px, zb = self.canvas.px, self.depth
        for y in range(ya, yb + 1):
            yc = y + 0.5
            xl = ax + (yc - ay) * (cx - ax) / (cy - ay)
            if yc < by:
                xr = ax + (yc - ay) * (bx - ax) / (by - ay)
            elif cy > by:
                xr = bx + (yc - by) * (cx - bx) / (cy - by)
            else:
                xr = bx
            if xl > xr:
                xl, xr = xr, xl
            xa, xb = max(0, math.ceil(xl - 0.5 - 1e-7)), min(size - 1, math.floor(xr - 0.5 + 1e-7))
            if xa > xb:
                continue
            fx, fy = xa + 0.5 - x0, yc - y0
            z = z0 + dzdx * fx + dzdy * fy
            col = [c0[k] + dc[k][0] * fx + dc[k][1] * fy for k in range(3)]
            row = y * size
            for o in range(row + xa, row + xb + 1):
                d = zb[o]
                if d is None or z > d:
                    c = rgb(*(max(0, min(255, int(v))) for v in col))
                    if alpha is None:
                        zb[o] = z
                        px[o] = c
                    else:
                        px[o] = _blend(c, px[o], alpha)
                z += dzdx
                for k in range(3):
                    col[k] += dc[k][0]

    def _outline(self):
        """A dark line inside the model's edge against the background, and a darker one where a nearer part
        overlaps a farther one (a jump in depth no flat or curved surface makes)."""
        size, zb, px = self.size, self.depth, self.canvas.px
        edge, crease = [], []
        for y in range(size):
            row = y * size
            for x in range(size):
                o = row + x
                z = zb[o]
                if z is None:
                    continue
                if (x == 0 or x == size - 1 or y == 0 or y == size - 1 or zb[o - 1] is None or
                        zb[o + 1] is None or zb[o - size] is None or zb[o + size] is None):
                    edge.append(o)
                elif (zb[o - 1] + zb[o + 1] - 2 * z < -CREASE_PX or
                      zb[o - size] + zb[o + size] - 2 * z < -CREASE_PX):
                    crease.append(o)                    # (only the nearer side of the jump: a one-pixel line)
        for o in edge:
            px[o] = EDGE
        for o in crease:
            c = px[o]
            px[o] = (c >> 1) & 0x7F7F7F

    def marks(self, places, names=True):
        """Named points: a dot (a ring when a surface hides it), a tick along its direction, its name beside it
        where it overlaps no other name or dot. places: [(name, position, direction, size, colour)]."""
        cv, s, v, size = self.canvas, self.s, self.view, self.size
        dots = []
        for name, pos, d, radius, colour in places:
            x, y, z = self.project(pos)
            ix, iy = int(math.floor(x)), int(math.floor(y))
            behind = False
            if 0 <= ix < size and 0 <= iy < size:
                dz = self.depth[iy * size + ix]
                behind = dz is not None and z < dz - OCCLUDE_PX
            if radius * s >= 4:
                cv.circle(x, y, radius * s, colour)
            tx, ty = dot(d, v.r) * 11, -dot(d, v.u) * 11
            if tx * tx + ty * ty > 4:
                cv.line(x, y, x + tx, y + ty, colour)
            if behind:
                cv.disc(ix, iy, 3.2, CELL_BG, ring=colour)
            else:
                cv.disc(ix, iy, 3.2, colour, ring=INK)
            dots.append((ix, iy))
        if not names:
            return
        taken = [(x - 4, y - 4, 9, 9) for x, y in dots]           # rectangles (x, y, w, h) a name mustn't cover
        for (name, _, _, _, colour), (ix, iy) in zip(places, dots):
            w, h = text_width(name), 7
            best = None
            for lx, ly in ((ix + 6, iy - 3), (ix - 6 - w, iy - 3), (ix + 6, iy + 6), (ix + 6, iy - 12),
                           (ix - 6 - w, iy + 6), (ix - 6 - w, iy - 12), (ix - w // 2, iy + 7),
                           (ix - w // 2, iy - 15), (ix + 6, iy + 15), (ix + 6, iy - 21), (ix - 6 - w, iy + 15),
                           (ix - 6 - w, iy - 21)):
                lx, ly = min(max(lx, 1), size - w - 1), min(max(ly, 1), size - h - 1)
                if not any(lx < a + c + 1 and a < lx + w + 1 and ly < b + e + 1 and b < ly + h + 1
                           for a, b, c, e in taken):
                    best = (lx, ly)
                    break
                best = best or (lx, ly)
            taken.append((best[0], best[1], w, h))
            cv.text(best[0], best[1], name, colour, 1, halo=HALO)


def _blend(src, dst, a):
    out = 0
    for sh in (16, 8, 0):
        out |= int(((src >> sh) & 255) * a + ((dst >> sh) & 255) * (1 - a)) << sh
    return out


# ---- the model's pieces ------------------------------------------------------------------------------------------

def level_rows(model):
    """The levels that differ from the one before: [(level, [it and the levels after it equal to it])]."""
    rows, prev = [], None
    for lv in range(LEVELS):
        key = tuple(tuple((t.p, t.n, t.uv, t.mat) for t in n.levels[lv]) for n in model.nodes)
        if rows and key == prev:
            rows[-1][1].append(lv)
        else:
            rows.append((lv, [lv]))
        prev = key
    return rows


def point_places(model, pose):
    """The named points posed: [(name, position, direction, size, colour)] (those of hidden nodes left out)."""
    out = []
    for i, p in enumerate(model.points):
        m, t, vis = pose[p.node]
        if vis:
            out.append((p.name, add(apply3(m, p.pos), t), apply3(m, p.dir), p.size, POINT_RGB[i % len(POINT_RGB)]))
    return out


def corners(tris):
    return [q for t in tris for q in t[0]]


def nice_length(max_m):
    """The longest 1, 2 or 5 times a power of ten no longer than max_m."""
    if max_m <= 0:
        return 1.0
    e = 10.0 ** math.floor(math.log10(max_m))
    for k in (5, 2, 1):
        if k * e <= max_m:
            return k * e
    return e


def fmt_m(x):
    return ("%.2f" % x) if x < 10 else ("%.1f" % x) if x < 100 else ("%.0f" % x)


def draw_axes(cv, x, y, view):
    """The model's axes as a view sees them, from (x, y): x red, y green, z blue; one pointing at the viewer a ring
    with a dot, one pointing away a ring with a cross."""
    for k, axis in enumerate(((1.0, 0, 0), (0, 1.0, 0), (0, 0, 1.0))):
        colour, ch = AXIS_RGB[k], "XYZ"[k]
        dx, dy = dot(axis, view.r) * 13, -dot(axis, view.u) * 13
        if dx * dx + dy * dy < 9:
            toward = dot(axis, view.d) > 0
            cv.circle(x, y, 4, colour)
            if toward:
                cv.disc(x, y, 1.2, colour)
            else:
                cv.line(x - 2, y - 2, x + 2, y + 2, colour)
                cv.line(x - 2, y + 2, x + 2, y - 2, colour)
            cv.text(x + 6, y + 2, ("+" if toward else "-") + ch, colour)
            continue
        cv.line(x, y, x + dx, y + dy, colour)
        cv.disc(int(round(x + dx)), int(round(y + dy)), 1.0, colour)
        lx = x + dx * 1.35 - 2
        ly = y + dy * 1.35 - 3
        cv.text(int(round(lx)), int(round(ly)), ch, colour)


# ---- the sheets ----------------------------------------------------------------------------------------------------

def render(model, outdir, size=192, look=None):
    """The model's contact sheet and its clips' strips into outdir: the paths written. look: a game's lighting
    (LOOKS: echoes, pi, fw), else the clearest."""
    global _look
    if look and look not in LOOKS:
        raise ValueError("--look: one of %s" % ", ".join(sorted(LOOKS)))
    _look = look
    try:
        paths = [os.path.join(outdir, model.name + ".png")]
        contact_sheet(model, size).save(paths[0])
        for clip in model.clips:
            paths.append(os.path.join(outdir, "%s-%s.png" % (model.name, clip.name)))
            clip_strip(model, clip, size).save(paths[-1])
    finally:
        _look = None
    return paths


def contact_sheet(model, size=192):
    """The model at rest: a row a level that differs (and one with its hidden nodes shown, if it has any), a column
    a view, every picture size x size pixels at one scale; a heading with its size, a scale bar, its materials."""
    pals = palettes(model.materials)
    rest = pose_world(model)
    budget = model.budget
    # the rows: each level that differs, and the highest again with the hidden nodes shown when there are any
    rows = []
    for lv, same in level_rows(model):
        label = " = ".join(LEVEL_NAMES[k] for k in same)
        count = "%d%s TRIANGLES" % (model.tris(lv), "/%d" % budget[lv] if budget else "")
        rows.append((label + "   " + count, world_tris(model, lv, rest), point_places(model, rest)))
    hidden = [n.name for n in model.nodes if n.hidden]
    if hidden:
        shown = pose_world(model, visible=[True] * len(model.nodes))
        rows.append(("%s WITH THE HIDDEN NODES (%s)" % (LEVEL_NAMES[LEVELS - 1], ", ".join(hidden)),
                     world_tris(model, LEVELS - 1, shown), point_places(model, shown)))
    allp = [q for _, tris, places in rows for q in corners(tris)] + [p[1] for _, _, pl in rows for p in pl]
    s, centres = fit(allp, SHEET_VIEWS, size)

    lo, hi, _, reach = getattr(model, "box", None) or bounds(model)
    ncol = len(SHEET_VIEWS)
    width = PAD + ncol * (size + PAD)
    # the heading: the name and size; counts and the scale bar; the materials' colours
    mats = [(m.name + (" (GLOW)" if m.flags & F_GLOW else ""), m.rgb) for m in model.materials]
    mat_lines = flow([text_width(n, 2) + 36 for n, _ in mats], width - 2 * PAD - text_width("MATERIALS ", 2))
    head_h = PAD + 21 + 6 + 14 + 8 + max(1, len(mat_lines)) * 20 + 4
    col_h = 34
    row_h = 20 + size + PAD
    cv = Canvas(width, head_h + col_h + len(rows) * row_h, SHEET_BG)

    y = PAD
    x = PAD + cv.text(PAD, y, model.name, INK, 3) + 18
    cv.text(x, y + 7, "W %s  H %s  L %s M   REACH %s M" % (
        fmt_m(hi[0] - lo[0]), fmt_m(hi[1] - lo[1]), fmt_m(hi[2] - lo[2]), fmt_m(reach)), INK, 2)
    y += 27
    cv.text(PAD, y, "NODES %d  POINTS %d  CLIPS %d%s" % (
        len(model.nodes), len(model.points), len(model.clips),
        ("  (" + ", ".join(c.name for c in model.clips) + ")") if model.clips else ""), INK, 2)
    bar = nice_length(150 / s)
    label = "%s M" % ("%g" % bar)
    bx = width - PAD - text_width(label, 2) - 8 - int(round(bar * s))
    cv.rect(bx, y + 5, int(round(bar * s)), 4, INK)
    cv.rect(bx, y, 2, 14, INK)
    cv.rect(bx + int(round(bar * s)) - 2, y, 2, 14, INK)
    cv.text(bx + int(round(bar * s)) + 8, y, label, INK, 2)
    y += 22
    cv.text(PAD, y, "MATERIALS", INK, 2)
    x0 = PAD + text_width("MATERIALS ", 2)
    k = 0
    for line in mat_lines:
        x = x0
        for _ in line:
            name, col = mats[k]
            cv.rect(x, y, 14, 14, INK)
            cv.rect(x + 1, y + 1, 12, 12, rgb(*col))
            x += 20 + cv.text(x + 20, y, name, INK, 2) + 16
            k += 1
        y += 20

    # the columns' headings: the view, where from, the axes as it sees them
    y = head_h
    for c, v in enumerate(SHEET_VIEWS):
        x = PAD + c * (size + PAD)
        cv.text(x, y + 2, v.name, INK, 2)
        cv.text(x, y + 22, v.note, INK, 1)
        draw_axes(cv, x + size - 34, y + 16, v)
    # the rows
    for r, (label, tris, places) in enumerate(rows):
        y = head_h + col_h + r * row_h
        cv.text(PAD, y + 3, label, INK, 2)
        for c, v in enumerate(SHEET_VIEWS):
            pic = Picture(size, v, s, centres[c])
            pic.draw(tris, pals)
            pic.marks(places)
            cv.blit(pic.canvas, PAD + c * (size + PAD), y + 20)
    return cv


def flow(widths, room):
    """Items of these widths in lines no wider than room: [[indices]]."""
    lines, x = [], room + 1
    for i, w in enumerate(widths):
        if x + w > room and (not lines or lines[-1]):
            lines.append([])
            x = 0
        lines[-1].append(i)
        x += w
    return lines


def clip_strip(model, clip, size=192, frames=8):
    """A clip's frames left to right over its length (a looping clip's last frame one step short of its first
    again; a clip played once ends on its last), in the three-quarter view above the right view."""
    fs = max(64, size * 3 // 4)
    pals = palettes(model.materials)
    level = max([lv for lv in range(LEVELS) if model.tris(lv)] or [LEVELS - 1])
    step = clip.length / (frames if clip.loop else max(1, frames - 1))
    shots = []
    for f in range(frames):
        t = f * step
        angles, root = clip_angles(model, clip, t)
        pose = pose_world(model, angles, root=root)
        shots.append((t, world_tris(model, level, pose), point_places(model, pose)))
    views = (THREE_Q, RIGHT)
    s, centres = fit([q for _, tris, pl in shots for q in corners(tris)] + [p[1] for _, _, pl in shots for p in pl],
                     views, fs)

    width = PAD + frames * (fs + PAD)
    row_h = 20 + fs + PAD
    head_h = PAD + 21 + 8
    cv = Canvas(width, head_h + len(views) * row_h, SHEET_BG)
    x = PAD + cv.text(PAD, PAD, "%s - %s" % (model.name, clip.name), INK, 3) + 18
    cv.text(x, PAD + 7, "%s S, %s%s, %s, %d FRAMES" % (
        "%g" % clip.length, "LOOPING" if clip.loop else "ONCE", ", SMOOTH" if clip.smooth else "",
        LEVEL_NAMES[level], frames), INK, 2)
    for r, v in enumerate(views):
        y = head_h + r * row_h
        cv.text(PAD, y + 3, "%s (%s)" % (v.name, v.note), INK, 2)
        draw_axes(cv, width - PAD - 40, y + 9, v)
        for f, (t, tris, places) in enumerate(shots):
            pic = Picture(fs, v, s, centres[r])
            pic.draw(tris, pals)
            pic.marks(places, names=False)
            pic.canvas.text(3, 3, "T %.2f" % t, INK, 1, halo=HALO)
            cv.blit(pic.canvas, PAD + f * (fs + PAD), y + 20)
    return cv
