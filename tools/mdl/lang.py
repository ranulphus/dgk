"""lang.py - the text format (docs/models.md): parsed into statements, then evaluated into models.

One statement a line; `#` starts a comment; blocks (node, mirror, repeat, clip, mesh, loft, lathe, extrude) close
with `end`. Numbers may be expressions without spaces (`-span/2`, `2*r+0.1`, `sin(30)`); a value with commas
outside brackets is per level (Low,Medium,High,Ultra; fewer repeat the last).
"""
import math
import os
from . import shapes
from .model import (Model, Node, Point, Material, Tri, Track, Clip, Texture, ModelError, LEVELS, AXES,
                    F_PAINT, F_GLASS, F_METAL, F_GLOW, F_DECAL, F_UNLIT, F_TWO_SIDED,
                    HINT_SPIN, HINT_STEER, HINT_SCALE, ident, mul3, apply3, det3, add, scale, dot, unit, cross, sub,
                    rot_ypr, bounds)

BLOCKS = ("node", "mirror", "repeat", "clip", "mesh", "loft", "lathe", "extrude")
MIRROR = {"x": (-1.0, 0, 0, 0, 1.0, 0, 0, 0, 1.0), "y": (1.0, 0, 0, 0, -1.0, 0, 0, 0, 1.0),
          "z": (1.0, 0, 0, 0, 1.0, 0, 0, 0, -1.0)}
SIDES = {"x": ("l", "r"), "y": ("d", "u"), "z": ("b", "f")}


class Stmt:
    __slots__ = ("kw", "args", "where", "children")

    def __init__(self, kw, args, where):
        self.kw, self.args, self.where, self.children = kw, args, where, None


# ---- parsing --------------------------------------------------------------------------------------------------------

def parse(path, text=None, _stack=()):
    """A file's statements, blocks nested, `use` files read in place."""
    if text is None:
        with open(path) as f:
            text = f.read()
    if os.path.abspath(path) in _stack:
        raise ModelError(path, "uses itself (by way of %s)" % " -> ".join(_stack))
    stack = _stack + (os.path.abspath(path),)
    top = []
    open_blocks = [top]
    starts = []
    for no, line in enumerate(text.splitlines(), 1):
        where = "%s:%d" % (path, no)
        toks = line.split("#", 1)[0].split()
        if not toks:
            continue
        kw = toks[0].lower()
        if kw == "end":
            if len(open_blocks) == 1:
                raise ModelError(where, "`end` without a block to close")
            open_blocks.pop()
            starts.pop()
            continue
        if kw == "use":
            if len(toks) != 2:
                raise ModelError(where, "use FILE")
            sub_path = os.path.join(os.path.dirname(path), toks[1])
            if not os.path.exists(sub_path):
                raise ModelError(where, "no file %s to use" % toks[1])
            open_blocks[-1].extend(parse(sub_path, None, stack))
            continue
        st = Stmt(kw, toks[1:], where)
        open_blocks[-1].append(st)
        if kw in BLOCKS:
            st.children = []
            open_blocks.append(st.children)
            starts.append(st)
    if starts:
        raise ModelError(starts[-1].where, "`%s` never closed with `end`" % starts[-1].kw)
    return top


# ---- expressions ----------------------------------------------------------------------------------------------------

FUNCS = {"sin": lambda a: math.sin(math.radians(a)), "cos": lambda a: math.cos(math.radians(a)),
         "tan": lambda a: math.tan(math.radians(a)), "asin": lambda a: math.degrees(math.asin(a)),
         "acos": lambda a: math.degrees(math.acos(a)), "atan": lambda a: math.degrees(math.atan(a)),
         "sqrt": math.sqrt, "abs": abs, "min": min, "max": max, "floor": math.floor, "round": round}


def split_top(s, sep=","):
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == sep and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return out


def evaluate(expr, env, where):
    """A number from an expression: + - * / ( ), numbers, names (variables, pi), functions (degrees for trig)."""
    s = expr.replace(" ", "")
    pos = [0]

    def peek():
        return s[pos[0]] if pos[0] < len(s) else ""

    def fail(msg):
        raise ModelError(where, "in `%s`: %s" % (expr, msg))

    def atom():
        c = peek()
        if c == "(":
            pos[0] += 1
            v = add_()
            if peek() != ")":
                fail("a `)` missing")
            pos[0] += 1
            return v
        if c in "+-":
            pos[0] += 1
            v = atom()
            return -v if c == "-" else v
        start = pos[0]
        if c.isdigit() or c == ".":
            while peek() and (peek().isdigit() or peek() == "." or peek() in "eE" or
                              (peek() in "+-" and s[pos[0] - 1] in "eE")):
                pos[0] += 1
            try:
                return float(s[start:pos[0]])
            except ValueError:
                fail("`%s` isn't a number" % s[start:pos[0]])
        if c.isalpha() or c == "_":
            while peek() and (peek().isalnum() or peek() == "_"):
                pos[0] += 1
            name = s[start:pos[0]]
            if peek() == "(":
                if name not in FUNCS:
                    fail("no function `%s` (there are %s)" % (name, ", ".join(sorted(FUNCS))))
                pos[0] += 1
                args = [add_()]
                while peek() == ",":
                    pos[0] += 1
                    args.append(add_())
                if peek() != ")":
                    fail("a `)` missing")
                pos[0] += 1
                try:
                    return float(FUNCS[name](*args))
                except (TypeError, ValueError) as e:
                    fail("%s(): %s" % (name, e))
            if name not in env:
                fail("no variable `%s` (define it with `let %s = ...`)" % (name, name))
            return env[name]
        fail("unexpected `%s`" % (c or "end"))

    def mul_():
        v = atom()
        while peek() in ("*", "/"):
            op = s[pos[0]]
            pos[0] += 1
            w = atom()
            if op == "/" and w == 0:
                fail("division by zero")
            v = v * w if op == "*" else v / w
        return v

    def add_():
        v = mul_()
        while peek() in ("+", "-"):
            op = s[pos[0]]
            pos[0] += 1
            w = mul_()
            v = v + w if op == "+" else v - w
        return v

    v = add_()
    if pos[0] != len(s):
        fail("unexpected `%s`" % s[pos[0]:])
    return v


RESERVED = set(BLOCKS) | {"key", "end", "use", "let", "model", "material", "texture", "budget", "ao", "split", "point",
                          "shadow",
                          "collide", "ring", "p", "v", "f", "box", "wedge", "fin", "cyl", "cone", "ellipsoid", "rbox",
                          "wing", "root"}
BOOLS = {"yes": 1.0, "no": 0.0, "on": 1.0, "off": 0.0, "true": 1.0, "false": 0.0}


def levels_of(tok, env, where, words=()):
    """A per-level value: four values (fewer repeat the last); words (e.g. 'auto') pass through."""
    vals = []
    for part in split_top(tok):
        p = part.strip().lower()
        if p in words:
            vals.append(p)
        elif p in BOOLS:
            vals.append(BOOLS[p])
        else:
            vals.append(evaluate(part, env, where))
    if not vals or len(vals) > LEVELS:
        raise ModelError(where, "`%s`: 1 to %d values (Low,Medium,High,Ultra)" % (tok, LEVELS))
    while len(vals) < LEVELS:
        vals.append(vals[-1])
    return vals


# ---- the statements' parameters --------------------------------------------------------------------------------------
# each: name -> (count of values, kind): n number (per level), w word, f flag (no values)

PART = {"at": (3, "n"), "yaw": (1, "n"), "pitch": (1, "n"), "roll": (1, "n"), "mat": (1, "w"), "levels": (1, "w"),
        "crease": (1, "n")}
LEVEL_WORDS = {"low": 0, "medium": 1, "high": 2, "ultra": 3, "0": 0, "1": 1, "2": 2, "3": 3}
SPECS = {
    "box": dict(PART, size=(3, "n"), bevel=(1, "n")),
    "wedge": dict(PART, size=(3, "n"), bevel=(1, "n"), front=(2, "n")),
    "fin": dict(PART, size=(3, "n")),
    "cyl": dict(PART, size=(3, "n"), sides=(1, "n"), smooth=(1, "n"), top=(1, "n"), axis=(1, "w"), fw=(1, "n"),
                ends=(1, "w"), caps=(1, "w")),
    "cone": dict(PART, size=(3, "n"), sides=(1, "n"), smooth=(1, "n"), top=(1, "n"), axis=(1, "w")),
    "ellipsoid": dict(PART, size=(3, "n"), segments=(1, "n"), smooth=(1, "n")),
    "rbox": dict(PART, size=(3, "n"), round=(1, "n"), steps=(1, "n"), bottom=(1, "n")),
    "wing": dict(PART, span=(1, "n"), chord=(1, "n"), thick=(1, "n"), taper=(1, "n"), sweep=(1, "n"),
                 dihedral=(1, "n"), sides=(1, "n")),
    "mesh": dict(PART, smooth=(1, "n")),
    "loft": dict(PART, sides=(1, "n"), smooth=(1, "n"), cap=(1, "n")),
    "lathe": dict(PART, sides=(1, "n"), smooth=(1, "n")),
    "extrude": dict(PART, depth=(1, "n")),
    "node": {"at": (3, "n"), "yaw": (1, "n"), "pitch": (1, "n"), "roll": (1, "n"), "spin": (1, "w"),
             "steer": (1, "w"), "scale": (2, "w"), "hidden": (0, "f"), "far": (1, "n")},
    "point": {"at": (3, "n"), "dir": (3, "n"), "size": (1, "n")},
    "shadow": {"at": (3, "n"), "size": (3, "n")},
    "collide": {"at": (3, "n"), "size": (3, "n")},
    "material": {"rgb": (3, "n"), "alpha": (1, "n"), "paint": (1, "n"), "glass": (0, "f"), "metal": (0, "f"),
                 "glow": (1, "w"), "decal": (0, "f"), "unlit": (0, "f"), "two_sided": (0, "f"),
                 "glint": (1, "n"), "shine": (1, "n"), "texture": (1, "w"), "project": (-1, "w"), "ao": (1, "n")},
    "repeat": {"step": (3, "n"), "yaw": (1, "n"), "pitch": (1, "n"), "roll": (1, "n")},
    "clip": {"length": (1, "n"), "once": (0, "f"), "smooth": (0, "f"), "symmetric": (0, "f")},
    "key": {"root": (3, "n")},
    "ring": {"dx": (1, "n"), "dy": (1, "n")},
    "v": {"n": (3, "n"), "uv": (2, "n")},
    "f": {"mat": (1, "w")},
}
DEFAULTS = {
    "wedge": {"front": ["0.25", "0.35"]},
    "cone": {"top": ["0"]},
}


def params(st, kw, toks, env, per_level=True):
    """A statement's named parameters: {name: [values]} (numbers per level as lists of LEVELS values)."""
    spec = SPECS[kw]
    out = {}
    i = 0
    for k, v in DEFAULTS.get(kw, {}).items():
        out[k] = [levels_of(x, env, st.where) for x in v]
    while i < len(toks):
        name = toks[i].lower()
        if name not in spec:
            raise ModelError(st.where, "`%s` takes no `%s` (it takes: %s)" % (kw, toks[i], ", ".join(sorted(spec))))
        count, kind = spec[name]
        i += 1
        if kind == "f":
            out[name] = True
            continue
        if count < 0:                       # project: box S | fixed U V
            if i >= len(toks):
                raise ModelError(st.where, "project box SCALE | project fixed U V")
            mode = toks[i].lower()
            n = {"box": 1, "fixed": 2}.get(mode)
            if n is None or i + n >= len(toks):
                raise ModelError(st.where, "project box SCALE | project fixed U V")
            out[name] = (mode,) + tuple(evaluate(t, env, st.where) for t in toks[i + 1:i + 1 + n])
            i += 1 + n
            continue
        vals = toks[i:i + count]
        if len(vals) < count:
            raise ModelError(st.where, "`%s` needs %d value%s" % (name, count, "s" if count > 1 else ""))
        i += count
        if kind == "w":
            out[name] = vals if count > 1 else vals[0]
        else:
            out[name] = [levels_of(v, env, st.where, ("auto",)) for v in vals]
    return out


def at_level(p, name, level, default):
    """A numeric parameter at a level: a number, or a tuple of them."""
    if name not in p:
        return default
    vals = [v[level] for v in p[name]]
    return vals[0] if len(vals) == 1 else tuple(vals)


# ---- evaluation ---------------------------------------------------------------------------------------------------

class Ctx:
    """Where statements land: a node, and the transform from the statements' space to the node's frame."""

    def __init__(self, node, m, t, mirror_axis=None, index=None, mirrored=False, up=None):
        self.node, self.m, self.t, self.mirror_axis, self.index = node, m, t, mirror_axis, index
        self.mirrored = mirrored            # (the second, mirrored pass of a `mirror` block)
        # this node's frame into the frame that holds the innermost `mirror` block (where `{side}` is read)
        self.up = up or (ident(), (0.0, 0.0, 0.0))

    def to_mirror(self, p):
        return add(apply3(self.up[0], p), self.up[1])

    def apply(self, p):
        return add(apply3(self.m, p), self.t)

    def then(self, m, t):
        """This context with (m, t) applied first (inside it)."""
        return Ctx(self.node, mul3(self.m, m), add(apply3(self.m, t), self.t), self.mirror_axis, self.index,
                   self.mirrored, self.up)


def split4(tris):
    """Each triangle as four (its edges' midpoints): the same shape, more corners for baked shading to vary across.
    Every edge is halved, so neighbours meet without cracks. Normals and texture coordinates go between their
    corners'; the winding stays."""
    def mid(a, b):
        return tuple((x + y) / 2.0 for x, y in zip(a, b))

    def mid_n(a, b):
        s = add(a, b)
        return unit(s) if dot(s, s) > 1e-24 else a

    out = []
    for t in tris:
        p, n, uv = t.p, t.n, t.uv
        mp = [mid(p[i], p[(i + 1) % 3]) for i in range(3)]
        mn = [mid_n(n[i], n[(i + 1) % 3]) for i in range(3)]
        mu = [mid(uv[i], uv[(i + 1) % 3]) for i in range(3)] if uv else None
        for a, b, c in ((("p", 0), ("m", 0), ("m", 2)), (("m", 0), ("p", 1), ("m", 1)),
                        (("m", 2), ("m", 1), ("p", 2)), (("m", 0), ("m", 1), ("m", 2))):
            pick = lambda k: ((p, n, uv) if k[0] == "p" else (mp, mn, mu))
            ps, ns, us = zip(*[(pick(k)[0][k[1]], pick(k)[1][k[1]], pick(k)[2][k[1]] if pick(k)[2] else None)
                               for k in (a, b, c)])
            out.append(Tri(ps, ns, us if uv else uv, t.mat))
    return out


def crease(tris, angle):
    """A part's corner normals made again: smooth across faces meeting at under `angle` degrees, a hard edge where
    they meet at more (each corner the mean of the face normals around its point within the angle, each weighted by
    its angle there, so a panel split into two triangles counts as one)."""
    lim = math.cos(math.radians(max(0.0, min(180.0, angle))))
    key = lambda c: tuple(round(x, 9) for x in c)
    faces = [unit(cross(sub(cs[1], cs[0]), sub(cs[2], cs[0]))) for cs, _, _, _ in tris]
    around = {}
    for i, (corners, _, _, _) in enumerate(tris):
        for k, c in enumerate(corners):
            a, b = sub(corners[(k + 1) % 3], c), sub(corners[(k + 2) % 3], c)
            la, lb = math.sqrt(dot(a, a)), math.sqrt(dot(b, b))
            w = math.acos(max(-1.0, min(1.0, dot(a, b) / (la * lb)))) if la > 0 and lb > 0 else 0.0
            around.setdefault(key(c), []).append((i, w))
    out = []
    for i, (corners, normals, mat, uv) in enumerate(tris):
        mine, ns = faces[i], []
        for c in corners:
            acc = (0.0, 0.0, 0.0)
            for j, w in around[key(c)]:
                if dot(faces[j], mine) >= lim - 1e-12:
                    acc = add(acc, tuple(x * w for x in faces[j]))
            ns.append(unit(acc) if dot(acc, acc) > 0 else mine)
        out.append((corners, tuple(ns), mat, uv))
    return out


class Builder:
    def __init__(self):
        self.env = {"pi": math.pi}           # (trigonometry takes degrees: sin(90) is 1)
        self.materials = {}
        self.textures = {}
        self.models = []
        self.model = None

    # -- names
    def name(self, raw, ctx, where, pos=None):
        out = raw
        if "{side}" in out:
            if ctx.mirror_axis is None:
                raise ModelError(where, "`{side}` outside a `mirror` block")
            if pos is None:
                raise ModelError(where, "`{side}` needs a position")
            k = "xyz".index(ctx.mirror_axis)
            q = ctx.to_mirror(pos)
            if abs(q[k]) < 1e-9:
                raise ModelError(where, "`%s` lies on the mirror's plane: its side is neither" % raw)
            out = out.replace("{side}", SIDES[ctx.mirror_axis][1 if q[k] > 0 else 0])
        if "{i}" in out:
            if ctx.index is None:
                raise ModelError(where, "`{i}` outside a `repeat` block")
            out = out.replace("{i}", str(ctx.index))
        return out

    # -- the file
    def run(self, stmts):
        for st in stmts:
            self.top(st)
        self.finish_model()
        return self.models

    def top(self, st):
        kw = st.kw
        if kw == "model":
            if len(st.args) != 1:
                raise ModelError(st.where, "model NAME")
            self.finish_model()
            self.model = Model(st.args[0], st.where)
            self.model_env = dict(self.env)
            self.clip_stmts = []
            return
        if kw == "let":
            self.let(st, self.env if self.model is None else self.model_env)
            return
        if kw == "material":
            self.material(st)
            return
        if kw == "texture":
            self.texture(st)
            return
        if self.model is None:
            raise ModelError(st.where, "`%s` before any `model NAME`" % kw)
        if kw == "ao":
            if not 1 <= len(st.args) <= 2:
                raise ModelError(st.where, "ao STRENGTH [RADIUS]: 0 to 1, metres")
            self.model.ao = evaluate(st.args[0], self.model_env, st.where)
            if len(st.args) == 2:
                self.model.ao_radius = evaluate(st.args[1], self.model_env, st.where)
            if not 0 <= self.model.ao <= 1 or self.model.ao_radius < 0:
                raise ModelError(st.where, "ao: a strength 0 to 1, a radius of 0 or more")
            return
        if kw == "split":
            if len(st.args) != 1:
                raise ModelError(st.where, "split L,M,H,U: each level's triangles split into four this many times "
                                           "(0 to 3)")
            vals = [int(v) for v in levels_of(st.args[0], self.model_env, st.where)]
            if any(not 0 <= v <= 3 for v in vals):
                raise ModelError(st.where, "split: 0 to 3 a level (each one makes four triangles of one)")
            self.model.split = vals
            return
        if kw == "budget":
            if len(st.args) != 1:
                raise ModelError(st.where, "budget LOW,MEDIUM,HIGH,ULTRA (triangles)")
            self.model.budget = [int(v) for v in levels_of(st.args[0], self.model_env, st.where)]
            return
        if kw == "clip":
            self.clip_stmts.append(st)
            return
        self.stmt(st, Ctx(0, ident(), (0.0, 0.0, 0.0)), self.model_env)

    def let(self, st, env):
        if len(st.args) < 3 or st.args[1] != "=":
            raise ModelError(st.where, "let NAME = EXPRESSION")
        name = st.args[0]
        if not (name[0].isalpha() or name[0] == "_") or not all(c.isalnum() or c == "_" for c in name):
            raise ModelError(st.where, "`%s` isn't a name" % name)
        if name in FUNCS:
            raise ModelError(st.where, "`%s` is a function's name" % name)
        env[name] = evaluate("".join(st.args[2:]), env, st.where)

    def material(self, st):
        if not st.args:
            raise ModelError(st.where, "material NAME ...")
        m = Material(st.args[0])
        self.serial = getattr(self, "serial", 0) + 1
        m.serial = self.serial
        p = params(st, "material", st.args[1:], self.env)
        if "rgb" in p:
            m.rgb = tuple(int(max(0, min(255, round(v[0])))) for v in p["rgb"])
        if "alpha" in p:
            m.alpha = int(max(0, min(255, round(p["alpha"][0][0]))))
        if "paint" in p:
            m.flags |= F_PAINT
            m.paint = int(p["paint"][0][0])
        for flag, bit in (("glass", F_GLASS), ("metal", F_METAL), ("decal", F_DECAL), ("unlit", F_UNLIT),
                          ("two_sided", F_TWO_SIDED)):
            if p.get(flag):
                m.flags |= bit
        if "glow" in p:
            m.flags |= F_GLOW
            m.glow = p["glow"]
        if "glint" in p or "shine" in p:                # (shine: a highlight's strength; glint its old name)
            m.glint = max(0.0, min(1.0, (p.get("shine") or p["glint"])[0][0]))
        if "ao" in p:
            m.ao = max(0.0, min(1.0, p["ao"][0][0]))
        if "texture" in p:
            m.texture = p["texture"]
        if "project" in p:
            m.project = p["project"]
        self.materials[m.name] = m

    def texture(self, st):
        if len(st.args) != 3 or st.args[1].lower() != "file":
            raise ModelError(st.where, "texture NAME file IMAGE.png")
        from .png import read_png
        path = os.path.join(os.path.dirname(st.where.rsplit(":", 1)[0]), st.args[2])
        try:
            w, h, rgba = read_png(path)
        except (OSError, ValueError) as e:
            raise ModelError(st.where, "texture %s: %s" % (st.args[2], e))
        if w > 256 or h > 256 or w & (w - 1) or h & (h - 1):
            raise ModelError(st.where, "texture %s: %dx%d; a power of two each way, at most 256" % (st.args[2], w, h))
        self.textures[st.args[0]] = Texture(st.args[0], w, h, rgba)

    def stmt(self, st, ctx, env):
        kw = st.kw
        if kw == "let":
            self.let(st, env)
        elif kw == "node":
            self.node(st, ctx, env)
        elif kw == "mirror":
            if len(st.args) != 1 or st.args[0] not in MIRROR:
                raise ModelError(st.where, "mirror x|y|z")
            for side in (0, 1):
                c = ctx if side == 0 else ctx.then(MIRROR[st.args[0]], (0.0, 0.0, 0.0))
                c = Ctx(c.node, c.m, c.t, st.args[0], c.index, side == 1, None)
                for s in st.children:
                    self.stmt(s, c, env)
        elif kw == "repeat":
            self.repeat(st, ctx, env)
        elif kw == "point":
            self.point(st, ctx, env)
        elif kw in ("shadow", "collide"):
            p = params(st, kw, st.args, env)
            c = ctx.apply(at_level(p, "at", 0, (0.0, 0.0, 0.0)))
            h = tuple(abs(x) / 2 for x in at_level(p, "size", 0, (1.0, 1.0, 1.0)))
            h = tuple(sum(abs(ctx.m[r * 3 + k]) * h[k] for k in range(3)) for r in range(3))
            self.model.nodes[ctx.node].boxes.append((0 if kw == "shadow" else 1, c, h))
        elif kw in SPECS and kw in ("box", "wedge", "fin", "cyl", "cone", "ellipsoid", "rbox", "wing", "mesh",
                                    "loft", "lathe", "extrude"):
            self.part(st, ctx, env)
        elif kw in ("model", "material", "texture", "budget", "ao", "split", "clip"):
            raise ModelError(st.where, "`%s` belongs at the top of a model, not inside a block" % kw)
        else:
            raise ModelError(st.where, "unknown statement `%s`" % kw)

    def repeat(self, st, ctx, env):
        if not st.args:
            raise ModelError(st.where, "repeat COUNT [step DX DY DZ] [yaw A] [pitch A] [roll A]")
        count = int(round(evaluate(st.args[0], env, st.where)))
        if count < 1 or count > 1000:
            raise ModelError(st.where, "repeat: 1 to 1000 copies")
        p = params(st, "repeat", st.args[1:], env)
        step = at_level(p, "step", 0, (0.0, 0.0, 0.0))
        yaw, pitch, roll = (at_level(p, k, 0, 0.0) for k in ("yaw", "pitch", "roll"))
        saved = env.get("i")
        for i in range(count):
            env["i"] = float(i)
            c = ctx.then(rot_ypr(yaw * i, pitch * i, roll * i), scale(step, i))
            c = Ctx(c.node, c.m, c.t, ctx.mirror_axis, i, ctx.mirrored, ctx.up)
            for s in st.children:
                self.stmt(s, c, env)
        if saved is None:
            env.pop("i", None)
        else:
            env["i"] = saved

    def node(self, st, ctx, env):
        if not st.args:
            raise ModelError(st.where, "node NAME [at X Y Z] [yaw A] [pitch A] [roll A] [spin|steer x|y|z] ...")
        p = params(st, "node", st.args[1:], env)
        pivot = ctx.apply(at_level(p, "at", 0, (0.0, 0.0, 0.0)))
        name = self.name(st.args[0], ctx, st.where, pivot)
        if name.lower() in RESERVED:
            raise ModelError(st.where, "a node can't be named `%s` (a statement's word; clips name nodes)" % name)
        m = self.model
        if m.node_index(name) >= 0:
            raise ModelError(st.where, "a second node named `%s`" % name)
        n = Node(name, ctx.node)
        n.pivot = pivot
        r = mul3(ctx.m, rot_ypr(*(at_level(p, k, 0, 0.0) for k in ("yaw", "pitch", "roll"))))
        if det3(ctx.m) < 0:                 # a mirrored node: a proper rotation, its contents mirrored in x
            r = mul3(r, MIRROR["x"])
        up = (mul3(ctx.up[0], r), ctx.to_mirror(pivot))
        inner = Ctx(len(m.nodes), MIRROR["x"] if det3(ctx.m) < 0 else ident(), (0.0, 0.0, 0.0), ctx.mirror_axis,
                    ctx.index, ctx.mirrored, up)
        n.rot = r
        for hk, kind in (("spin", HINT_SPIN), ("steer", HINT_STEER)):
            if hk in p:
                if p[hk] not in AXES:
                    raise ModelError(st.where, "%s x|y|z" % hk)
                n.hint, n.hint_axis = kind, AXES[p[hk]]
        if "scale" in p:
            axis, channel = p["scale"]
            if axis not in AXES:
                raise ModelError(st.where, "scale x|y|z CHANNEL")
            n.hint, n.hint_axis, n.channel = HINT_SCALE, AXES[axis], channel
        n.hidden = bool(p.get("hidden"))
        n.far_m = at_level(p, "far", 0, 0.0)
        m.nodes.append(n)
        for s in st.children:
            self.stmt(s, inner, env)

    def point(self, st, ctx, env):
        if not st.args:
            raise ModelError(st.where, "point NAME at X Y Z [dir DX DY DZ] [size S]")
        p = params(st, "point", st.args[1:], env)
        pos = ctx.apply(at_level(p, "at", 0, (0.0, 0.0, 0.0)))
        d = at_level(p, "dir", 0, (0.0, 0.0, 1.0))
        name = self.name(st.args[0], ctx, st.where, pos)
        if any(q.name == name for q in self.model.points):
            raise ModelError(st.where, "a second point named `%s`" % name)
        self.model.points.append(Point(name, ctx.node, pos, unit(apply3(ctx.m, d)), at_level(p, "size", 0, 0.0)))

    # -- parts
    def part(self, st, ctx, env):
        kw = st.kw
        p = params(st, kw, st.args, env)
        if "mat" not in p and kw != "mesh":
            raise ModelError(st.where, "`%s` needs `mat NAME`" % kw)
        if "mat" in p and p["mat"] not in self.materials:
            raise ModelError(st.where, "no material `%s` (define it with `material %s ...`)" % (p["mat"], p["mat"]))
        node = self.model.nodes[ctx.node]
        centre = at_level(p, "at", 0, (0.0, 0.0, 0.0))
        if ctx.mirror_axis and ctx.mirrored:
            k = "xyz".index(ctx.mirror_axis)
            if abs(ctx.to_mirror(ctx.apply(centre))[k]) < 1e-9 and kw not in ("wing",):
                self.model.warnings.append("%s: `%s` centred on the mirror's plane: drawn twice" % (st.where, kw))
        only = range(LEVELS)
        if "levels" in p:                   # (a part at some levels only: `levels low,medium`)
            try:
                only = sorted({LEVEL_WORDS[w.strip().lower()] for w in p["levels"].split(",")})
            except KeyError:
                raise ModelError(st.where, "levels: some of low, medium, high, ultra (e.g. `levels low,medium`)")
        for level in only:
            tris = self.shape(st, kw, p, level, env)          # [(corners, normals, material or None, uv or None)]
            if "crease" in p:
                tris = crease(tris, at_level(p, "crease", level, 30.0))
            rot = rot_ypr(*(at_level(p, k, level, 0.0) for k in ("yaw", "pitch", "roll")))
            at = at_level(p, "at", level, (0.0, 0.0, 0.0))
            m3 = mul3(ctx.m, rot)
            flip = det3(m3) < 0
            for corners, normals, mat, uv in tris:
                q = tuple(ctx.apply(add(apply3(rot, c), at)) for c in corners)
                n = tuple(unit(apply3(m3, v)) for v in normals)
                uvs = uv
                if flip:
                    q, n = (q[0], q[2], q[1]), (n[0], n[2], n[1])
                    if uvs:
                        uvs = (uvs[0], uvs[2], uvs[1])
                mat = self.materials[mat or p["mat"]]
                node.levels[level].append(Tri(q, n, self.project(mat, q, uvs), mat))

    def project(self, m, q, uv):
        if m.project and m.project[0] == "fixed":
            return ((m.project[1], m.project[2]),) * 3
        if m.project and m.project[0] == "box":
            s = m.project[1]
            fn = cross(sub(q[1], q[0]), sub(q[2], q[0]))
            ax, ay, az = abs(fn[0]), abs(fn[1]), abs(fn[2])
            if ax >= ay and ax >= az:
                return tuple((v[2] * s, v[1] * s) for v in q)
            if ay >= az:
                return tuple((v[0] * s, v[2] * s) for v in q)
            return tuple((v[0] * s, v[1] * s) for v in q)
        return uv or ((0.0, 0.0),) * 3

    def shape(self, st, kw, p, level, env):
        def g(name, default):
            return at_level(p, name, level, default)
        size = g("size", (1.0, 1.0, 1.0))
        # (a Fifth Wheel barrel may be a flat disc: no length along its axis, its caps alone)
        disc = kw == "cyl" and bool(g("fw", 0)) and isinstance(size, tuple)
        flat_ok = ["xyz".index(p.get("axis", "z"))] if disc and p.get("axis", "z") in AXES else []
        bad = isinstance(size, tuple) and any(v < 0 or (v == 0 and i not in flat_ok) for i, v in enumerate(size))
        if bad:
            raise ModelError(st.where, "`%s` size must be positive (full sizes, in metres)" % kw)
        tris = None
        if kw in ("box", "wedge"):
            bevel = g("bevel", 0.0)
            front = g("front", (1.0, 1.0)) if kw == "wedge" else (1.0, 1.0)
            tris = shapes.box(size, bevel, front)
        elif kw == "fin":
            tris = shapes.fin(size)
        elif kw in ("cyl", "cone"):
            axis = p.get("axis", "z")
            if axis not in AXES:
                raise ModelError(st.where, "axis x|y|z")
            sides = int(g("sides", 6))
            if sides < 3:
                raise ModelError(st.where, "sides: at least 3")
            if kw == "cyl" and bool(g("fw", 0)):         # (Fifth Wheel's ring, its ends' material and caps)
                across = [size[i] for i in range(3) if i != "xyz".index(axis)]
                if abs(across[0] - across[1]) > 1e-9:
                    raise ModelError(st.where, "cyl fw: round (its two sizes across the axis the same)")
                caps = p.get("caps", "both")
                if caps not in ("both", "pos", "neg", "none"):
                    raise ModelError(st.where, "caps both|pos|neg|none (the + end, along the axis, is pos)")
                ends = p.get("ends")
                if ends is not None and ends not in self.materials:
                    raise ModelError(st.where, "no material `%s` (define it with `material %s ...`)" % (ends, ends))
                return [(c, n, ends if w == "end" else None, None)
                        for c, n, w in shapes.cyl_fw(size, axis, sides, caps)]
            if "ends" in p or "caps" in p:
                raise ModelError(st.where, "`ends` and `caps` go with `fw yes`")
            local = {"z": size, "x": (size[2], size[1], size[0]), "y": (size[0], size[2], size[1])}[axis]
            tris = shapes.cyl(local, sides, bool(g("smooth", 0)), g("top", 1.0 if kw == "cyl" else 0.0))
            if axis != "z":
                r = rot_ypr(90, 0, 0) if axis == "x" else rot_ypr(0, 90, 0)
                tris = [(tuple(apply3(r, c) for c in pc), tuple(apply3(r, v) for v in nn)) for pc, nn in tris]
        elif kw == "ellipsoid":
            tris = shapes.ellipsoid(size, int(g("segments", 8)), bool(g("smooth", 1)))
        elif kw == "rbox":
            tris = shapes.rbox(size, g("round", 0.0), int(g("steps", 1)), bool(g("bottom", 1)))
        elif kw == "wing":
            for need in ("span", "chord", "thick"):
                if need not in p:
                    raise ModelError(st.where, "wing needs `%s`" % need)
            tris = shapes.wing(g("span", 1.0), g("chord", 1.0), g("thick", 0.1), g("taper", 1.0), g("sweep", 0.0),
                               g("dihedral", 0.0), int(g("sides", 8)))
        elif kw == "loft":
            rings = []
            for c in st.children:
                if c.kw != "ring" or len(c.args) < 3:
                    raise ModelError(c.where, "in a loft: ring Z WIDTH HEIGHT [dx DX] [dy DY]")
                q = params(c, "ring", c.args[3:], env)
                rings.append(tuple(levels_of(a, env, c.where)[level] for a in c.args[:3]) +
                             (at_level(q, "dx", level, 0.0), at_level(q, "dy", level, 0.0)))
            tris = shapes.loft(rings, int(g("sides", 8)), bool(g("smooth", 1)), bool(g("cap", 1)))
        elif kw == "lathe":
            prof = []
            for c in st.children:
                if c.kw != "p" or len(c.args) != 2:
                    raise ModelError(c.where, "in a lathe: p RADIUS Y")
                prof.append(tuple(levels_of(a, env, c.where)[level] for a in c.args))
            tris = shapes.lathe(prof, int(g("sides", 8)), bool(g("smooth", 1)))
        elif kw == "extrude":
            poly = []
            for c in st.children:
                if c.kw != "p" or len(c.args) != 2:
                    raise ModelError(c.where, "in an extrude: p X Y")
                poly.append(tuple(levels_of(a, env, c.where)[level] for a in c.args))
            if len(poly) < 3:
                raise ModelError(st.where, "an extrude needs 3 points or more")
            tris = shapes.extrude(poly, g("depth", 1.0))
        elif kw == "mesh":
            return self.raw_mesh(st, p, level, env)
        return [(c, n, None, None) for c, n in tris]

    def raw_mesh(self, st, p, level, env):
        verts, faces = [], []
        for c in st.children:
            if c.kw == "v":
                if len(c.args) < 3:
                    raise ModelError(c.where, "v X Y Z [n NX NY NZ] [uv U V]")
                pos = tuple(evaluate(a, env, c.where) for a in c.args[:3])
                q = params(c, "v", c.args[3:], env)
                verts.append((pos, at_level(q, "n", 0, None), at_level(q, "uv", 0, None)))
            elif c.kw == "f":
                if len(c.args) < 3:
                    raise ModelError(c.where, "f A B C [mat M] (vertices counted from 1)")
                idx = []
                for a in c.args[:3]:
                    try:
                        k = int(a)
                    except ValueError:
                        raise ModelError(c.where, "`%s`: a vertex's number" % a)
                    if k < 1 or k > len(verts):
                        raise ModelError(c.where, "vertex %d: there are %d so far" % (k, len(verts)))
                    idx.append(k - 1)
                q = params(c, "f", c.args[3:], env)
                mat = q.get("mat", p.get("mat"))
                if mat is None:
                    raise ModelError(c.where, "a face needs a material (`mat` on the mesh or the face)")
                if mat not in self.materials:
                    raise ModelError(c.where, "no material `%s`" % mat)
                faces.append((idx, mat))
            else:
                raise ModelError(c.where, "in a mesh: v ... or f ...")
        smooth = bool(at_level(p, "smooth", level, 0))
        acc = [(0.0, 0.0, 0.0)] * len(verts)
        if smooth:
            for idx, _ in faces:
                fn = cross(sub(verts[idx[1]][0], verts[idx[0]][0]), sub(verts[idx[2]][0], verts[idx[0]][0]))
                for k in idx:
                    acc[k] = add(acc[k], fn)
        out = []
        for idx, mat in faces:
            corners = tuple(verts[k][0] for k in idx)
            fn = unit(cross(sub(corners[1], corners[0]), sub(corners[2], corners[0])))
            if dot(fn, fn) == 0:
                continue
            ns = tuple(unit(verts[k][1]) if verts[k][1] else (unit(acc[k]) if smooth else fn) for k in idx)
            uvs = tuple(verts[k][2] or (0.0, 0.0) for k in idx)
            out.append((corners, ns, mat, uvs))
        return out

    # -- clips, and the model's end
    def clips(self):
        m = self.model
        for st in self.clip_stmts:
            if not st.args:
                raise ModelError(st.where, "clip NAME [length SECONDS] [once] [smooth] [symmetric]")
            p = params(st, "clip", st.args[1:], self.model_env)
            c = Clip(st.args[0])
            c.length = at_level(p, "length", 0, 1.0)
            c.loop = not p.get("once")
            c.smooth = bool(p.get("smooth"))
            if c.length <= 0:
                raise ModelError(st.where, "a clip's length is in seconds, above 0")
            tracks = {}
            t = None
            for s in st.children:
                if s.kw == "key":
                    if not s.args:
                        raise ModelError(s.where, "key TIME [root X Y Z]")
                    t = evaluate(s.args[0], self.model_env, s.where)
                    if t < 0 or t > c.length:
                        raise ModelError(s.where, "key %g: outside the clip's 0 to %g" % (t, c.length))
                    q = params(s, "key", s.args[1:], self.model_env)
                    if "root" in q:
                        tracks.setdefault(-1, {})[t] = at_level(q, "root", 0, (0.0, 0.0, 0.0))
                    continue
                if t is None:
                    raise ModelError(s.where, "a joint's angles before any `key TIME`")
                ni = next((i for i, n in enumerate(m.nodes) if n.name.lower() == s.kw), -1)
                if ni < 0:
                    raise ModelError(s.where, "no node `%s` in model %s" % (s.kw, m.name))
                ang = [0.0, 0.0, 0.0]
                toks, i = s.args, 0
                while i < len(toks):
                    k = toks[i].lower()
                    if k not in ("yaw", "pitch", "roll") or i + 1 >= len(toks):
                        raise ModelError(s.where, "NODE [yaw A] [pitch A] [roll A]")
                    ang[("yaw", "pitch", "roll").index(k)] = evaluate(toks[i + 1], self.model_env, s.where)
                    i += 2
                tracks.setdefault(ni, {})[t] = tuple(ang)
            given = set(tracks)
            if p.get("symmetric"):
                if not c.loop:
                    raise ModelError(st.where, "`symmetric` needs a looping clip")
                for ni in list(tracks):
                    if ni < 0:
                        continue
                    name = m.nodes[ni].name
                    for a, b in (("_l", "_r"), ("_r", "_l")):
                        if name.endswith(a):
                            other = m.node_index(name[:-2] + b)
                            if other < 0:
                                raise ModelError(st.where, "symmetric: `%s` has no `%s`" % (name, name[:-2] + b))
                            if other in given and a == "_l":
                                raise ModelError(st.where, "symmetric: both `%s` and `%s` given; give one side"
                                                 % (name, m.nodes[other].name))
                            if other not in tracks:
                                half = c.length / 2
                                src = dict(tracks[ni])
                                if 0.0 in src and c.length in src:   # (a loop's end is its start: one key)
                                    del src[c.length]
                                tracks[other] = {round((tt + half) % c.length, 9): (-v[0], v[1], -v[2])
                                                 for tt, v in src.items()}
            for ni in sorted(tracks, key=lambda k: (k >= 0, k)):
                tr = Track(ni)
                tr.keys = sorted(tracks[ni].items())
                c.tracks.append(tr)
            if any(x.name == c.name for x in m.clips):
                raise ModelError(st.where, "a second clip named `%s`" % c.name)
            m.clips.append(c)

    def finish_model(self):
        m = self.model
        if m is None:
            return
        self.clips()
        for n in m.nodes:                   # (split: finer triangles where a level asks, before the shading's bake)
            for level in range(LEVELS):
                for _ in range(m.split[level]):
                    n.levels[level] = split4(n.levels[level])
        used = []                           # (the Material objects the parts took when they were made)
        for n in m.nodes:
            for lv in n.levels:
                for t in lv:
                    if all(t.mat is not u for u in used):
                        used.append(t.mat)
        used.sort(key=lambda u: u.serial)   # in the order they were defined
        m.materials = used
        for n in m.nodes:
            for lv in n.levels:
                for t in lv:
                    t.mat = next(i for i, u in enumerate(used) if u is t.mat)
        if len(m.nodes) > 64:
            raise ModelError(m.where, "model %s has %d nodes (64 at most: dgk_model's pose)" % (m.name, len(m.nodes)))
        from .pack import _mesh             # (the vertices a level as the pack will share them)
        for n in m.nodes:
            for level, lv in enumerate(n.levels):
                if lv and len(lv) * 3 > 65535 and len(_mesh(lv, m.materials)[0]) > 65535:
                    raise ModelError(m.where, "model %s node %s: over 65,535 vertices at %s" %
                                     (m.name, n.name, ("Low", "Medium", "High", "Ultra")[level]))
        tex = {mt.texture for mt in m.materials if mt.texture}
        m.textures = [self.textures[t] for t in sorted(tex) if t in self.textures]
        if m.budget:
            over = [(i, m.tris(i), m.budget[i]) for i in range(LEVELS) if m.tris(i) > m.budget[i]]
            if over:
                raise ModelError(m.where, "model %s over its budget: %s" % (m.name, ", ".join(
                    "%s %d of %d" % (("Low", "Medium", "High", "Ultra")[i], n, b) for i, n, b in over)))
        if m.tris(0) == 0 and all(m.tris(i) == 0 for i in range(LEVELS)):
            raise ModelError(m.where, "model %s has no triangles" % m.name)
        m.box = bounds(m)
        from . import ao
        ao.bake(m)
        self.models.append(m)
        self.model = None


def build(paths):
    """Every model in the files, in order."""
    b = Builder()
    stmts = []
    for path in paths:
        stmts.extend(parse(path))
    return b.run(stmts)
