"""importer.py - glTF 2.0 (.gltf, .glb) and OBJ (its MTL too) made into the text format (docs/models.md).

The text is the source from then on: an import is a start the author edits, not a link to the file it came from.
  a source material        material NAME rgb R G B [alpha A glass] [metal] [glow light] [two_sided] [unlit]
  a glTF node with a mesh  node NAME [at X Y Z] [yaw A] [pitch A] [roll A], nested as in the file; its scale baked
                           into its vertices (our nodes have none); nodes without meshes are folded away
  a glTF empty (a leaf)    point NAME at X Y Z [dir DX DY DZ]
  an OBJ group (o, g)      node NAME, at the origin
  a node's triangles       mesh mat M ... end: v X Y Z [n NX NY NZ] [uv U V] (to the millimetre; the source's
                           normals, so smooth and flat stay as they were), f A B C [mat M]
  a skinned glTF mesh      jointed: each triangle to the joint weighing most on its corners; each joint a node
  a glTF animation         clip NAME length L [once]: key T [root X Y Z], NODE [yaw A] [pitch A] [roll A]
With a budget, a level over it gets meshes reduced by vertex clustering (`mesh ... levels low`); levels that come
out the same share one mesh. The same input makes the same text: no dates, no absolute paths.

Frames. Ours: x the model's right, y up, z forward. glTF's: +y up, +z forward, +x the model's LEFT: x negated,
the winding turned, rotations R -> M R M (M = diag(-1, 1, 1)). OBJ's is taken as +y up, -z forward (Blender's
export default): turned 180 degrees about y (x and z negated: a rotation, the winding kept).
uv: v from the image's top row down (glTF's way); OBJ's v (from the bottom up) becomes 1 - v.
Colours: glTF's factors are linear (made sRGB here); OBJ's Kd is taken as shown.
"""
import base64
import bisect
import json
import math
import os
import re
import struct
import tempfile
import textwrap
import urllib.parse
import zlib

from .model import ModelError, LEVELS, ident, mul3, apply3, transpose3, det3, add, sub, dot, cross, unit, rot_ypr
from .png import read_png

LEVEL_WORDS = ("low", "medium", "high", "ultra")
MAX_NODES = 64                      # dgk's loader (DGK_MODEL_NODES_MAX), the root included
MAX_KEYS = 32                       # keys a clip; more are resampled evenly
GLOW_MIN = 0.5                      # an emissive channel at least this (linear): `glow light`
GLASS_BELOW = 0.9                   # alpha under this: `alpha A glass`
MX = (-1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
# words a name can't be: statements (a clip's line starts with its node's name), the root node's name
RESERVED = {"model", "material", "texture", "budget", "let", "use", "end", "node", "point", "mirror", "repeat",
            "clip", "mesh", "loft", "lathe", "extrude", "box", "wedge", "fin", "cyl", "cone", "ellipsoid", "rbox",
            "wing", "shadow", "collide", "key", "ring", "v", "f", "p", "root"}


# ---- small maths -----------------------------------------------------------------------------------------------------

def inv3(m):
    d = det3(m)
    if abs(d) < 1e-300:
        return None
    return ((m[4] * m[8] - m[5] * m[7]) / d, (m[2] * m[7] - m[1] * m[8]) / d, (m[1] * m[5] - m[2] * m[4]) / d,
            (m[5] * m[6] - m[3] * m[8]) / d, (m[0] * m[8] - m[2] * m[6]) / d, (m[2] * m[3] - m[0] * m[5]) / d,
            (m[3] * m[7] - m[4] * m[6]) / d, (m[1] * m[6] - m[0] * m[7]) / d, (m[0] * m[4] - m[1] * m[3]) / d)


def normal_matrix(a):
    i = inv3(a)
    return transpose3(i) if i else a


def polar(a):
    """a = r s: r the nearest rotation (a proper one: a mirror stays in s), s the rest (scale, shear, mirror)."""
    q = a
    if abs(det3(a)) > 1e-18:
        for _ in range(100):                # Newton: q <- (q + q^-T) / 2
            qi = inv3(q)
            n = tuple(0.5 * (q[i] + qi[3 * (i % 3) + i // 3]) for i in range(9))
            delta = max(abs(n[i] - q[i]) for i in range(9))
            q = n
            if delta < 1e-13:
                break
    else:
        q = ident()
    if det3(q) < 0:
        q = mul3(q, MX)
    return q, mul3(transpose3(q), a)


def ypr_of(r):
    """(yaw, pitch, roll), degrees, with model.rot_ypr(yaw, pitch, roll) == r (a rotation): pitch within -90..90;
    at pitch +-90 roll is 0 and yaw takes the turn."""
    cp = math.hypot(r[3], r[4])
    pitch = math.degrees(math.atan2(r[5], cp))
    if cp > 1e-7:
        return math.degrees(math.atan2(r[2], r[8])), pitch, math.degrees(math.atan2(-r[3], r[4]))
    return math.degrees(math.atan2(-r[6], r[0])), pitch, 0.0


def wrap180(a):
    a = math.fmod(a, 360.0)
    if a > 180.0:
        a -= 360.0
    elif a <= -180.0:
        a += 360.0
    return a


def ypr_near(r, prev):
    """ypr_of(r), the one of its two forms (and turns of 360) nearest prev: keys that interpolate the short way."""
    y, p, ro = ypr_of(r)
    if prev is None:
        return wrap180(y), p, wrap180(ro)
    best = None
    for c in ((y, p, ro), (y + 180.0, 180.0 - p, ro + 180.0)):
        c = tuple(v + 360.0 * round((pv - v) / 360.0) for v, pv in zip(c, prev))
        d = sum((v - pv) ** 2 for v, pv in zip(c, prev))
        if best is None or d < best[0]:
            best = (d, c)
    return best[1]


def quat_m3(q):
    x, y, z, w = q
    n = x * x + y * y + z * z + w * w
    if n < 1e-20:
        return ident()
    s = 2.0 / n
    return (1 - s * (y * y + z * z), s * (x * y - z * w), s * (x * z + y * w),
            s * (x * y + z * w), 1 - s * (x * x + z * z), s * (y * z - x * w),
            s * (x * z - y * w), s * (y * z + x * w), 1 - s * (x * x + y * y))


def compose(a, b):
    """Affine (m3, t3) a after b."""
    return mul3(a[0], b[0]), add(apply3(a[0], b[1]), a[1])


def to_ours(aff, s):
    """A glTF-frame affine in ours (x negated both sides: M A M), its translation scaled."""
    m, t = aff
    return ((m[0], -m[1], -m[2], -m[3], m[4], m[5], -m[6], m[7], m[8]), (-t[0] * s, t[1] * s, t[2] * s))


def num(x, places):
    s = "%.*f" % (places, x)
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def rnd(x, places):
    """x to places decimals: the number num() writes (both round the exact value half to even), never -0."""
    return round(x, places) + 0.0


def nums(v, places):
    return " ".join(num(x, places) for x in v)


def clean(raw, fallback):
    """A name for the text: [a-z0-9_], a namespace (`ns:`) off, no statement's word, not starting with a digit."""
    s = raw or ""
    if ":" in s:
        s = s.rsplit(":", 1)[1]
    s = re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:32].rstrip("_")
    if not s:
        s = fallback
    if s[0].isdigit():
        s = "n" + s
    if s in RESERVED:
        s += "_n"
    return s


def unique(name, used):
    out, k = name, 2
    while out in used:
        out = "%s_%d" % (name, k)
        k += 1
    used.add(out)
    return out


# ---- colours ---------------------------------------------------------------------------------------------------------

def srgb_to_lin(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def lin_to_srgb8(x):
    x = min(max(x, 0.0), 1.0)
    v = x * 12.92 if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055
    return int(round(v * 255))


LIN8 = [srgb_to_lin(i / 255.0) for i in range(256)]


def png_average(data):
    """A PNG's average colour (linear RGB, weighted by alpha) and alpha, or (None, why not)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None, "not a PNG"
    if len(data) >= 24 and data[12:16] == b"IHDR":
        w, h = struct.unpack(">II", data[16:24])
        if w * h > 1 << 20:
            return None, "%dx%d: too big to average here" % (w, h)
    fd, tmp = tempfile.mkstemp(suffix=".png")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        w, h, rgba = read_png(tmp)
    except (ValueError, OSError, zlib.error, struct.error, IndexError, TypeError) as e:
        return None, str(e) or type(e).__name__
    finally:
        os.unlink(tmp)
    step = max(1, int(math.ceil(math.sqrt(w * h / 65536.0))))
    acc, wsum, asum, n = [0.0, 0.0, 0.0], 0.0, 0.0, 0
    for y in range(0, h, step):
        row = y * w * 4
        for x in range(0, w, step):
            o = row + x * 4
            a = rgba[o + 3] / 255.0
            for k in range(3):
                acc[k] += LIN8[rgba[o + k]] * a
            wsum += a
            asum += a
            n += 1
    if wsum <= 0:
        return (0.0, 0.0, 0.0, 0.0), ""
    return (acc[0] / wsum, acc[1] / wsum, acc[2] / wsum, asum / n), ""


class Mat:
    """A source material, as ours will have it (rgb display 0..255)."""

    def __init__(self, name):
        self.name = name
        self.rgb = (200, 200, 200)
        self.alpha = 1.0
        self.glass = self.metal = self.glow = self.two_sided = self.unlit = False

    def statement(self, name):
        s = "material %s rgb %d %d %d" % ((name,) + tuple(self.rgb))
        if self.alpha < GLASS_BELOW:
            s += " alpha %d glass" % int(round(max(0.0, self.alpha) * 255))
        elif self.glass:
            s += " glass"
        for flag in ("metal", "two_sided", "unlit"):
            if getattr(self, flag):
                s += " " + flag
        if self.glow:
            s += " glow light"
        return s


# ---- the scene both readers make: nodes' rest frames, their triangles in the model's frame, materials, clips ---------

class SNode:
    def __init__(self, name, parent, r, t, src=None):
        self.name, self.parent, self.r, self.t, self.src = name, parent, r, t, src
        self.tris = []                      # (p3, n3 or None, uv3 or None, material index), the model's frame at rest
        self.animated = False               # turned by some clip
        self.joint = False
        self.point = False                  # a glTF empty: a point
        self.dir = (0.0, 0.0, 1.0)
        self.keep = False


class Scene:
    def __init__(self, kind, frame):
        self.kind, self.frame = kind, frame
        self.nodes = [SNode("root", -1, ident(), (0.0, 0.0, 0.0))]
        self.mats = []
        self.anims = []                     # Anim
        self.src_parent = {}                # a source node's parent (for the root's motion)
        self.notes = []
        self.done = []                      # what was converted, for the header
        self.degenerate = 0


class Anim:
    def __init__(self, name, times, pose, moved):
        self.name = name
        self.times = times                  # sample times (the source's seconds)
        self.pose = pose                    # pose(t, srcs) -> {src: (rotation, translation)} in our frame
        self.moved = moved                  # [(src, how far its own translation strays from rest, m)]


# ---- glTF ------------------------------------------------------------------------------------------------------------

COMP = {5120: ("b", 1, 127.0), 5121: ("B", 1, 255.0), 5122: ("h", 2, 32767.0), 5123: ("H", 2, 65535.0),
        5125: ("I", 4, None), 5126: ("f", 4, None)}
NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}
UNDECODABLE = ("KHR_draco_mesh_compression", "EXT_meshopt_compression")


class Gltf:
    def __init__(self, path):
        self.path = path
        self.dir = os.path.dirname(os.path.abspath(path))
        with open(path, "rb") as f:
            data = f.read()
        binchunk, js = None, None
        if data[:4] == b"glTF":
            _, version, length = struct.unpack_from("<III", data, 0)
            if version != 2:
                raise ModelError(path, "a version %d .glb; this reads glTF 2.0" % version)
            pos = 12
            while pos + 8 <= min(length, len(data)):
                clen, ctype = struct.unpack_from("<II", data, pos)
                if ctype == 0x4E4F534A and js is None:
                    js = data[pos + 8:pos + 8 + clen]
                elif ctype == 0x004E4942 and binchunk is None:
                    binchunk = data[pos + 8:pos + 8 + clen]
                pos += 8 + clen
            if js is None:
                raise ModelError(path, "a .glb without its JSON")
        else:
            js = data
        try:
            self.doc = json.loads(js.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError) as e:
            raise ModelError(path, "not glTF's JSON (%s)" % e)
        ver = str(self.doc.get("asset", {}).get("version", ""))
        if not ver.startswith("2"):
            raise ModelError(path, "glTF version %s; this reads 2.0" % (ver or "unknown"))
        self.bufs = []
        for i, b in enumerate(self.doc.get("buffers", [])):
            if b.get("uri") is None:
                if binchunk is None:
                    raise ModelError(path, "buffer %d has no data" % i)
                self.bufs.append(binchunk)
            else:
                self.bufs.append(self.uri_bytes(b["uri"], "buffer %d" % i))
        self.nodes = self.doc.get("nodes", [])
        self.parent = {}
        for i, nd in enumerate(self.nodes):
            for c in nd.get("children", []):
                self.parent[c] = i

    def uri_bytes(self, uri, what):
        if uri.startswith("data:"):
            head, _, body = uri.partition(",")
            return base64.b64decode(body) if head.endswith(";base64") else urllib.parse.unquote_to_bytes(body)
        p = os.path.join(self.dir, urllib.parse.unquote(uri))
        try:
            with open(p, "rb") as f:
                return f.read()
        except OSError as e:
            raise ModelError(self.path, "%s: %s: %s" % (what, uri, e.strerror))

    def _packed(self, ref, count, nc, ctype):
        ch = COMP[ctype][0]
        bv = self.doc["bufferViews"][ref["bufferView"]]
        off = bv.get("byteOffset", 0) + ref.get("byteOffset", 0)
        return list(struct.unpack_from("<%d%s" % (count * nc, ch), self.bufs[bv["buffer"]], off))

    def accessor(self, i):
        """An accessor's elements: numbers (SCALAR) or tuples; normalized integers as -1..1 or 0..1."""
        acc = self.doc["accessors"][i]
        ch, size, norm = COMP[acc["componentType"]]
        nc = NCOMP[acc["type"]]
        count = acc["count"]
        if "bufferView" in acc:
            bv = self.doc["bufferViews"][acc["bufferView"]]
            data = self.bufs[bv["buffer"]]
            off = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
            elem = size * nc
            stride = bv.get("byteStride") or elem
            if stride == elem:
                flat = list(struct.unpack_from("<%d%s" % (count * nc, ch), data, off))
            else:
                one = struct.Struct("<%d%s" % (nc, ch))
                flat = []
                for k in range(count):
                    flat.extend(one.unpack_from(data, off + k * stride))
        else:
            flat = [0] * (count * nc)
        sp = acc.get("sparse")
        if sp:
            idx = self._packed(sp["indices"], sp["count"], 1, sp["indices"]["componentType"])
            vals = self._packed(sp["values"], sp["count"], nc, acc["componentType"])
            for k, j in enumerate(idx):
                flat[j * nc:(j + 1) * nc] = vals[k * nc:(k + 1) * nc]
        if acc.get("normalized") and norm:
            flat = [max(v / norm, -1.0) for v in flat]
        if nc == 1:
            return flat
        return [tuple(flat[k * nc:(k + 1) * nc]) for k in range(count)]

    def local(self, i, over=None):
        nd = self.nodes[i]
        if "matrix" in nd:
            m = nd["matrix"]
            return (m[0], m[4], m[8], m[1], m[5], m[9], m[2], m[6], m[10]), (m[12], m[13], m[14])
        t = tuple(nd.get("translation", (0.0, 0.0, 0.0)))
        q = nd.get("rotation", (0.0, 0.0, 0.0, 1.0))
        s = nd.get("scale", (1.0, 1.0, 1.0))
        if over:
            t = tuple(over.get("translation", t))
            q = over.get("rotation", q)
        r = quat_m3(q)
        return tuple(r[k] * s[k % 3] for k in range(9)), t

    def world(self, i, over=None, memo=None):
        """A node's affine in the file's frame (over: {node: {path: value}} from a clip)."""
        if memo is None:
            memo = {}
        if i in memo:
            return memo[i]
        chain = []
        x = i
        while x >= 0 and x not in memo:
            chain.append(x)
            x = self.parent.get(x, -1)
        w = memo[x] if x >= 0 else None
        for x in reversed(chain):
            loc = self.local(x, over.get(x) if over else None)
            w = loc if w is None else compose(w, loc)
            memo[x] = w
        return memo[i]

    def image(self, ti):
        """(name, bytes or None) of a texture's image."""
        tex = self.doc["textures"][ti]
        src = tex.get("source")
        if src is None:
            for e in tex.get("extensions", {}).values():
                if isinstance(e, dict) and "source" in e:
                    src = e["source"]
                    break
        if src is None:
            return "texture %d" % ti, None
        img = self.doc["images"][src]
        name = img.get("name") or (os.path.basename(urllib.parse.unquote(img["uri"]))
                                   if "uri" in img and not img["uri"].startswith("data:") else "image %d" % src)
        try:
            if "uri" in img:
                return name, self.uri_bytes(img["uri"], "image %d" % src)
            bv = self.doc["bufferViews"][img["bufferView"]]
            off = bv.get("byteOffset", 0)
            return name, self.bufs[bv["buffer"]][off:off + bv["byteLength"]]
        except ModelError:
            return name, None


class Chan:
    def __init__(self, node, path, times, vals, interp):
        self.node, self.path, self.times, self.interp = node, path, times, interp
        if interp == "CUBICSPLINE":        # (in-tangent, value, out-tangent) a key
            self.vals = vals[1::3]
            self.tin, self.tout = vals[0::3], vals[2::3]
        else:
            self.vals = vals

    def at(self, t):
        ts, vs = self.times, self.vals
        if t <= ts[0] or len(ts) == 1:
            return vs[0]
        if t >= ts[-1]:
            return vs[-1]
        k = bisect.bisect_right(ts, t) - 1
        t0, t1 = ts[k], ts[k + 1]
        f = (t - t0) / (t1 - t0) if t1 > t0 else 0.0
        a, b = vs[k], vs[k + 1]
        if self.interp == "STEP":
            return a
        if self.interp == "CUBICSPLINE":
            dt = t1 - t0
            f2, f3 = f * f, f * f * f
            h = (2 * f3 - 3 * f2 + 1, (f3 - 2 * f2 + f) * dt, -2 * f3 + 3 * f2, (f3 - f2) * dt)
            v = tuple(h[0] * a[j] + h[1] * self.tout[k][j] + h[2] * b[j] + h[3] * self.tin[k + 1][j]
                      for j in range(len(a)))
        elif self.path == "rotation":
            return slerp(a, b, f)
        else:
            v = tuple(a[j] + (b[j] - a[j]) * f for j in range(len(a)))
        if self.path == "rotation":
            n = math.sqrt(sum(c * c for c in v)) or 1.0
            v = tuple(c / n for c in v)
        return v


def slerp(a, b, f):
    d = sum(a[j] * b[j] for j in range(4))
    if d < 0:
        b, d = tuple(-c for c in b), -d
    if d > 0.9995:
        v = tuple(a[j] + (b[j] - a[j]) * f for j in range(4))
    else:
        th = math.acos(d)
        s = math.sin(th)
        wa, wb = math.sin((1 - f) * th) / s, math.sin(f * th) / s
        v = tuple(wa * a[j] + wb * b[j] for j in range(4))
    n = math.sqrt(sum(c * c for c in v)) or 1.0
    return tuple(c / n for c in v)


def quat_angle(a, b):
    d = abs(sum(a[j] * b[j] for j in range(4)))
    na = math.sqrt(sum(c * c for c in a)) * math.sqrt(sum(c * c for c in b)) or 1.0
    return math.degrees(2 * math.acos(min(1.0, d / na)))


def read_gltf(path, s):
    g = Gltf(path)
    doc = g.doc
    sc = Scene("glTF 2.0", "glTF's frame to ours: x negated (glTF's +x is the model's left), the winding turned")
    notes = sc.notes
    for e in doc.get("extensionsRequired", []):
        if e in UNDECODABLE:
            raise ModelError(path, "needs %s, which this importer can't decode: export it uncompressed" % e)
    unknown = [e for e in doc.get("extensionsRequired", []) if e not in ("KHR_mesh_quantization",
                                                                        "KHR_texture_transform",
                                                                        "KHR_materials_unlit")]
    if unknown:
        notes.append("required extensions ignored: %s" % ", ".join(unknown))
    if "KHR_texture_transform" in doc.get("extensionsUsed", []):
        notes.append("KHR_texture_transform not applied: uv as the file has them")
    nodes = g.nodes
    scenes = doc.get("scenes", [])
    if scenes:
        si = doc.get("scene", 0)
        roots = scenes[si].get("nodes", [])
        if len(scenes) > 1:
            notes.append("scene %d (%s) of %d imported" % (si, scenes[si].get("name", "unnamed"), len(scenes)))
    else:
        roots = [i for i in range(len(nodes)) if i not in g.parent]
    order, seen, stack = [], set(), list(reversed(roots))
    while stack:
        i = stack.pop()
        if i in seen:
            continue
        seen.add(i)
        order.append(i)
        stack.extend(reversed(nodes[i].get("children", [])))
    sc.src_parent = dict(g.parent)

    # materials: each of the file's, then the default (primitives without one)
    texnotes, othermaps = [], set()
    for i, m in enumerate(doc.get("materials", [])):
        sc.mats.append(gltf_material(g, i, m, texnotes, othermaps))
    sc.mats.append(Mat("default"))
    default_mat = len(sc.mats) - 1

    # nodes: every one in the scene, folded later (prune) to those with triangles or turning ones above them
    snode = {}
    joints_of = {}                          # skin -> [its joints' glTF nodes]
    cams = lights = 0

    def add_node(i):
        nd = nodes[i]
        name = nd.get("name") or (doc["meshes"][nd["mesh"]].get("name") if "mesh" in nd else None)
        a, t = to_ours(g.world(i), s)
        r, _ = polar(a)
        p = snode.get(g.parent.get(i, -1), 0)
        sc.nodes.append(SNode(name or "node%d" % i, p, r, t, i))
        snode[i] = len(sc.nodes) - 1
        return sc.nodes[-1]

    for i in order:
        add_node(i)
    used_skins = sorted({nodes[i]["skin"] for i in order if "mesh" in nodes[i] and "skin" in nodes[i]})
    for k in used_skins:
        joints_of[k] = doc["skins"][k]["joints"]
        for j in joints_of[k]:
            if j not in snode:
                add_node(j)
            sc.nodes[snode[j]].joint = True
    for i in order:
        nd = nodes[i]
        sn = sc.nodes[snode[i]]
        if "camera" in nd:
            cams += 1
        if "KHR_lights_punctual" in nd.get("extensions", {}):
            lights += 1
        if (not nd.get("children") and "mesh" not in nd and "camera" not in nd and not sn.joint and
                "KHR_lights_punctual" not in nd.get("extensions", {})):
            sn.point = True
            sn.dir = apply3(sn.r, (0.0, 0.0, 1.0))

    # meshes
    dropped_modes, colours, morphs, skinned, binds, unweighted = 0, 0, 0, 0, [], 0
    for i in order:
        nd = nodes[i]
        if "mesh" not in nd:
            continue
        mesh = doc["meshes"][nd["mesh"]]
        skin = nd.get("skin")
        ibm = None
        if skin is not None:
            sk = doc["skins"][skin]
            ibm = g.accessor(sk["inverseBindMatrices"]) if "inverseBindMatrices" in sk else None
        for prim in mesh.get("primitives", []):
            mode = prim.get("mode", 4)
            attrs = prim.get("attributes", {})
            if mode not in (4, 5, 6) or "POSITION" not in attrs:
                dropped_modes += 1
                continue
            P = g.accessor(attrs["POSITION"])
            N = g.accessor(attrs["NORMAL"]) if "NORMAL" in attrs else None
            UV = g.accessor(attrs["TEXCOORD_0"]) if "TEXCOORD_0" in attrs else None
            colours += "COLOR_0" in attrs
            morphs += bool(prim.get("targets"))
            idx = g.accessor(prim["indices"]) if "indices" in prim else list(range(len(P)))
            if mode == 4:
                tris = [(idx[k], idx[k + 1], idx[k + 2]) for k in range(0, len(idx) - 2, 3)]
            elif mode == 5:
                tris = [(idx[k], idx[k + 1], idx[k + 2]) if k % 2 == 0 else (idx[k + 1], idx[k], idx[k + 2])
                        for k in range(len(idx) - 2)]
            else:
                tris = [(idx[0], idx[k + 1], idx[k + 2]) for k in range(len(idx) - 2)]
            mat = prim.get("material", default_mat)
            jw = None
            if skin is not None and "JOINTS_0" in attrs and "WEIGHTS_0" in attrs:
                J = g.accessor(attrs["JOINTS_0"])
                W = g.accessor(attrs["WEIGHTS_0"])
                if "JOINTS_1" in attrs and "WEIGHTS_1" in attrs:
                    J1, W1 = g.accessor(attrs["JOINTS_1"]), g.accessor(attrs["WEIGHTS_1"])
                    J = [a + b for a, b in zip(J, J1)]
                    W = [a + b for a, b in zip(W, W1)]
                jw = (J, W)
                skinned += 1
            xf = {}                         # transforms: node -> (A, t, normal matrix, flip)

            def xform(key, aff):
                if key not in xf:
                    a, t = to_ours(aff, s)
                    xf[key] = (a, t, normal_matrix(a), det3(a) > 0)
                return xf[key]

            cache = {}
            for tri in tris:
                if jw:
                    sums = {}
                    for c in tri:
                        for j, w in zip(jw[0][c], jw[1][c]):
                            if w > 0:
                                sums[int(j)] = sums.get(int(j), 0.0) + w
                    if sums:
                        best = max(sorted(sums), key=lambda j: sums[j])
                    else:
                        best = 0
                        unweighted += 1
                    jn = joints_of[skin][best]
                    target = snode[jn]
                    key = ("j", best)
                    if key not in xf:
                        inv = ibm[best] if ibm else None
                        bm = ((inv[0], inv[4], inv[8], inv[1], inv[5], inv[9], inv[2], inv[6], inv[10]),
                              (inv[12], inv[13], inv[14])) if inv else (ident(), (0.0, 0.0, 0.0))
                        gm = compose(g.world(jn), bm)
                        binds.append(gm)            # (all alike when the rest pose is the bind pose)
                        xform(key, gm)
                else:
                    target, key = snode[i], ("n", i)
                    xform(key, g.world(i))
                a, t, nm, flip = xf[key]
                corners = []
                for c in tri:
                    ck = (key, c)
                    v = cache.get(ck)
                    if v is None:
                        p = P[c]
                        pw = add(apply3(a, (-p[0] * s, p[1] * s, p[2] * s)), t)
                        nw = unit(apply3(nm, (-N[c][0], N[c][1], N[c][2]))) if N else None
                        v = cache[ck] = (pw, nw, (UV[c][0], UV[c][1]) if UV else None)
                    corners.append(v)
                if flip:
                    corners = [corners[0], corners[2], corners[1]]
                sc.nodes[target].tris.append((tuple(c[0] for c in corners),
                                              tuple(c[1] for c in corners) if N else None,
                                              tuple(c[2] for c in corners) if UV else None, mat))
    if skinned:
        notes.append("skinned mesh made jointed (%d skin%s): each triangle goes with the joint weighing most on its "
                     "corners; each joint a node" % (len(used_skins), "s" if len(used_skins) > 1 else ""))
        if any(max(abs(a - b) for a, b in zip(gm[0] + gm[1], binds[0][0] + binds[0][1])) > 1e-4
               for gm in binds):
            notes.append("the skeleton's rest pose isn't its bind pose: imported as posed at rest (as glTF viewers "
                         "show it unanimated)")
        if unweighted:
            notes.append("%d skinned triangles without weights went with the skin's first joint" % unweighted)
    if dropped_modes:
        notes.append("%d primitives of points or lines dropped" % dropped_modes)
    if colours:
        notes.append("vertex colours (COLOR_0) dropped: materials carry colour here")
    if morphs:
        notes.append("morph targets dropped (%d primitives had them)" % morphs)
    if cams:
        notes.append("%d camera%s dropped" % (cams, "s" if cams > 1 else ""))
    if lights:
        notes.append("%d light%s dropped (KHR_lights_punctual)" % (lights, "s" if lights > 1 else ""))
    notes.extend(texnotes)
    if othermaps:
        notes.append("other texture maps dropped: %s" % ", ".join(sorted(othermaps)))

    # animations (named here, as the text will name them, so the notes do too)
    cused = set()
    for ai, an in enumerate(doc.get("animations", [])):
        chans, weights, scales, steps = [], False, [], False
        for ch in an.get("channels", []):
            tgt = ch.get("target", {})
            node, path_ = tgt.get("node"), tgt.get("path")
            if node is None or node not in snode:
                continue
            smp = an["samplers"][ch["sampler"]]
            interp = smp.get("interpolation", "LINEAR")
            c = Chan(node, path_, g.accessor(smp["input"]), g.accessor(smp["output"]), interp)
            if not c.times:
                continue
            steps |= interp == "STEP"
            if path_ == "weights":
                weights = True
                continue
            if path_ == "scale":
                rest = nodes[node].get("scale", (1.0, 1.0, 1.0))
                if any(abs(v[k] - rest[k]) > 1e-3 for v in c.vals for k in range(3)):
                    scales.append(clean(sc.nodes[snode[node]].name, "node"))
                continue
            chans.append(c)
            if path_ == "rotation":
                rest = nodes[node].get("rotation", (0.0, 0.0, 0.0, 1.0))
                if any(quat_angle(v, rest) > 0.01 for v in c.vals):
                    sc.nodes[snode[node]].animated = True
        name = unique(clean(an.get("name"), "clip%d" % ai), cused)
        if weights:
            notes.append("clip %s: morph target weights dropped" % name)
        if scales:
            notes.append("clip %s: scale keys dropped (%s)" % (name, ", ".join(scales[:6])))
        if steps:
            notes.append("clip %s: STEP keys interpolated as linear" % name)
        if not chans:
            notes.append("clip %s: nothing left to move: dropped" % name)
            continue
        moved = []
        for c in chans:
            if c.path == "translation":
                rest = nodes[c.node].get("translation", (0.0, 0.0, 0.0))
                far = max(math.sqrt(sum((v[k] - rest[k]) ** 2 for k in range(3))) for v in c.vals) * s
                moved.append((c.node, far))
        sc.anims.append(Anim(name, sample_times(chans), make_pose(g, chans, s), moved))
    sc.snode = snode
    sc.src_rest = lambda src: to_ours(g.world(src), s)
    return sc


def make_pose(g, chans, s):
    def pose(t, srcs):
        over = {}
        for c in chans:
            over.setdefault(c.node, {})[c.path] = c.at(t)
        memo, out = {}, {}
        for src in srcs:
            a, tt = to_ours(g.world(src, over, memo), s)
            out[src] = (polar(a)[0], tt)
        return out
    return pose


def sample_times(chans):
    ts = sorted({round(t, 6) for c in chans for t in c.times})
    if any(c.interp == "CUBICSPLINE" for c in chans) and len(ts) * 2 - 1 <= MAX_KEYS:
        ts = sorted(set(ts) | {round((a + b) / 2, 6) for a, b in zip(ts, ts[1:])})
    if len(ts) > MAX_KEYS:
        t0, t1 = ts[0], ts[-1]
        ts = [t0 + (t1 - t0) * k / (MAX_KEYS - 1) for k in range(MAX_KEYS)]
    return ts


def gltf_material(g, i, m, texnotes, othermaps):
    mt = Mat(m.get("name") or "mat%d" % i)
    label = mt.name
    pbr = m.get("pbrMetallicRoughness", {})
    f = list(pbr.get("baseColorFactor", (1.0, 1.0, 1.0, 1.0)))
    lin, alpha = f[:3], f[3]
    tex = pbr.get("baseColorTexture")
    if tex is not None:
        name, data = g.image(tex["index"])
        avg, why = png_average(data) if data else (None, "can't find it")
        if avg:
            lin = [lin[k] * avg[k] for k in range(3)]
            alpha *= avg[3]
            texnotes.append("material %s: texture %s dropped (version 1 keeps textures only as small PNGs added by "
                            "hand); its colour the texture's average" % (label, name))
        else:
            texnotes.append("material %s: texture %s dropped (version 1 keeps textures only as small PNGs added by "
                            "hand); unread (%s): its colour the base colour" % (label, name, why))
    for key in ("metallicRoughnessTexture",):
        if key in pbr:
            othermaps.add(key)
    for key in ("normalTexture", "occlusionTexture", "emissiveTexture"):
        if key in m:
            othermaps.add(key)
    mt.rgb = tuple(lin_to_srgb8(c) for c in lin)
    mode = m.get("alphaMode", "OPAQUE")
    mt.alpha = alpha if mode == "BLEND" else 1.0
    if mode == "MASK":
        texnotes.append("material %s: alpha mask (cutout) dropped" % label)
    mt.metal = pbr.get("metallicFactor", 0.0) > 0.5     # (absent: not metal, though glTF's default is 1)
    ext = m.get("extensions", {})
    e = [c * ext.get("KHR_materials_emissive_strength", {}).get("emissiveStrength", 1.0)
         for c in m.get("emissiveFactor", (0.0, 0.0, 0.0))]
    if max(e) >= GLOW_MIN:
        mt.glow = True
        mt.rgb = tuple(lin_to_srgb8(c / max(e) if max(e) > 1 else c) for c in e)
    mt.unlit = "KHR_materials_unlit" in ext
    mt.glass = ext.get("KHR_materials_transmission", {}).get("transmissionFactor", 0.0) > 0.5
    mt.two_sided = bool(m.get("doubleSided"))
    return mt


# ---- OBJ -------------------------------------------------------------------------------------------------------------

def read_obj(path, s, model):
    sc = Scene("OBJ", "OBJ taken as +y up, -z forward (Blender's export default): turned 180 degrees about y so "
                      "its front is our +z (x and z negated)")
    notes = sc.notes
    notes.append("OBJ has no front: taken as +y up, -z forward (Blender's export default) and turned 180 degrees "
                 "about y so the front is our +z; a model facing backward wants `yaw 180` on its nodes")
    base = os.path.dirname(os.path.abspath(path))
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.read().replace("\\\n", " ").splitlines()
    pos, tex, nrm = [], [], []
    groups = {}                             # name -> [(corners, material name, smoothing group)]
    cur_o = cur_g = cur_mat = None
    sgroup = 0
    libs, skipped = [], {}
    for no, line in enumerate(lines, 1):
        toks = line.split("#", 1)[0].split()
        if not toks:
            continue
        k = toks[0]
        where = "%s:%d" % (path, no)
        try:
            if k == "v":
                x, y, z = (float(t) for t in toks[1:4])
                pos.append((-x * s, y * s, -z * s))
            elif k == "vt":
                tex.append((float(toks[1]), 1.0 - float(toks[2]) if len(toks) > 2 else 1.0))
            elif k == "vn":
                x, y, z = (float(t) for t in toks[1:4])
                nrm.append((-x, y, -z))
            elif k in ("f", "fo"):
                corners = []
                for c in toks[1:]:
                    parts = c.split("/")
                    corners.append((obj_index(parts[0], len(pos), where),
                                    obj_index(parts[1], len(tex), where) if len(parts) > 1 and parts[1] else None,
                                    obj_index(parts[2], len(nrm), where) if len(parts) > 2 and parts[2] else None))
                if len(corners) >= 3:
                    gname = cur_g if cur_g is not None else cur_o
                    groups.setdefault(gname, []).append((corners, cur_mat, sgroup))
            elif k == "o":
                cur_o, cur_g = " ".join(toks[1:]) or None, None
            elif k == "g":
                cur_g = "_".join(toks[1:]) or None
            elif k == "usemtl":
                cur_mat = " ".join(toks[1:]) or None
            elif k == "mtllib":
                libs.append(" ".join(toks[1:]))
            elif k == "s":
                sgroup = 0 if len(toks) < 2 or toks[1].lower() in ("off", "0") else toks[1]
            elif k in ("vp", "l", "p", "curv", "curv2", "surf", "cstype", "deg", "bmat", "step", "parm", "trim",
                       "hole", "scrv", "sp", "con"):
                skipped[k] = skipped.get(k, 0) + 1
        except (ValueError, IndexError):
            raise ModelError(where, "`%s`: not a line OBJ has" % line.strip()[:60])
    if skipped:
        notes.append("dropped: %s" % ", ".join("%d `%s`" % (n, k) for k, n in sorted(skipped.items())))

    # materials (the MTL's, in its order; then ones used but not in it)
    defs = {}
    for lib in libs:
        cands = [lib] + (lib.split() if " " in lib else [])
        found = False
        for c in cands:
            p = os.path.join(base, c)
            if os.path.isfile(p):
                read_mtl(p, defs, notes)
                found = True
                if c == lib:
                    break
        if not found:
            notes.append("mtllib %s not found: its materials grey" % lib)
    used = []
    for faces in groups.values():
        for _, mname, _ in faces:
            if mname not in used:
                used.append(mname)
    index = {}
    for name, mt in defs.items():
        index[name] = len(sc.mats)
        sc.mats.append(mt)
    missing = [n for n in used if n not in defs and n is not None]
    for name in missing + ([None] if None in used else []):
        index[name] = len(sc.mats)
        sc.mats.append(Mat(name or "default"))
    if missing:
        notes.append("materials not in the MTL, grey: %s" % ", ".join(missing[:8]))

    # smooth normals where a face has none of its own and a smoothing group: by position and group, each face's
    # (Newell's: its area, its whole polygon's) added to its corners
    acc = {}
    for faces in groups.values():
        for corners, _, sg in faces:
            if not sg or all(c[2] is not None for c in corners):
                continue
            fn = newell([pos[c[0]] for c in corners])
            for c in corners:
                key = (c[0], sg)
                acc[key] = add(acc.get(key, (0.0, 0.0, 0.0)), fn)
    if acc:
        sc.done.append("normals from the smoothing groups (s) where the OBJ gives none")
    for gname, faces in groups.items():
        sn = SNode(gname or model, 0, ident(), (0.0, 0.0, 0.0))
        for corners, mname, sg in faces:
            for k in range(1, len(corners) - 1):
                cs = (corners[0], corners[k], corners[k + 1])
                ns = tuple(nrm[c[2]] if c[2] is not None else (unit(acc[(c[0], sg)]) if sg else None) for c in cs)
                uvs = tuple(tex[c[1]] if c[1] is not None else None for c in cs)
                sn.tris.append((tuple(pos[c[0]] for c in cs), ns if any(ns) else None,
                                uvs if any(uvs) else None, index[mname]))
        sc.nodes.append(sn)
    return sc


def newell(poly):
    """A polygon's normal times twice its area (any polygon, planar or nearly)."""
    n = [0.0, 0.0, 0.0]
    for k, a in enumerate(poly):
        b = poly[(k + 1) % len(poly)]
        n[0] += (a[1] - b[1]) * (a[2] + b[2])
        n[1] += (a[2] - b[2]) * (a[0] + b[0])
        n[2] += (a[0] - b[0]) * (a[1] + b[1])
    return tuple(n)


def obj_index(tok, n, where):
    i = int(tok)
    j = i - 1 if i > 0 else n + i
    if i == 0 or j < 0 or j >= n:
        raise ModelError(where, "index %d: there are %d so far" % (i, n))
    return j


def read_mtl(path, defs, notes):
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    cur, others = None, set()
    got = {}                                # material -> {kd, ke, d, tr, tex: (name, average or None, why)}
    base = os.path.dirname(path)

    def colour(toks):
        return tuple(float(t) for t in toks[1:4]) if len(toks) >= 4 else (float(toks[1]),) * 3

    for line in lines:
        toks = line.split("#", 1)[0].split()
        if not toks:
            continue
        k = toks[0].lower()
        try:
            if k == "newmtl":
                cur = Mat(" ".join(toks[1:]) or "unnamed")
                defs[cur.name] = cur
                got[cur.name] = {}
            elif cur is None:
                continue
            elif k in ("kd", "ke"):
                got[cur.name][k] = colour(toks)
            elif k == "d":
                got[cur.name]["d"] = float(toks[-1])
            elif k == "tr":
                got[cur.name]["tr"] = float(toks[-1])
            elif k == "pm":
                cur.metal = float(toks[1]) > 0.5
            elif k == "map_kd":
                tname = toks[-1]
                try:
                    with open(os.path.join(base, tname), "rb") as f:
                        avg, why = png_average(f.read())
                except OSError as e:
                    avg, why = None, e.strerror
                got[cur.name]["tex"] = (tname, avg, why)
            elif k.startswith("map_") or k in ("bump", "disp", "decal", "refl", "norm"):
                others.add(k)
        except (ValueError, IndexError):
            raise ModelError(path, "`%s`: not a line MTL has" % line.strip()[:60])
    for mname, g in got.items():
        mt = defs[mname]
        if "kd" in g:
            mt.rgb = tuple(int(round(min(max(c, 0.0), 1.0) * 255)) for c in g["kd"])
        if "tex" in g:
            tname, avg, why = g["tex"]
            if avg:
                mt.rgb = tuple(lin_to_srgb8(c) for c in avg[:3])
                notes.append("material %s: texture %s dropped (version 1 keeps textures only as small PNGs added by "
                             "hand); its colour the texture's average" % (mname, tname))
            else:
                notes.append("material %s: texture %s dropped (version 1 keeps textures only as small PNGs added by "
                             "hand); unread (%s): its colour Kd" % (mname, tname, why))
        if "d" in g:
            mt.alpha = g["d"]
        elif "tr" in g:
            mt.alpha = 1.0 - g["tr"]
        e = g.get("ke", (0.0, 0.0, 0.0))
        if max(e) >= GLOW_MIN:
            mt.glow = True
            mt.rgb = tuple(int(round(min(c / max(e) if max(e) > 1 else c, 1.0) * 255)) for c in e)
    if others:
        notes.append("%s: texture maps dropped: %s" % (os.path.basename(path), ", ".join(sorted(others))))


# ---- triangles in a node's frame, and fewer of them ------------------------------------------------------------------

def finish(tris):
    """Corners to the millimetre; triangles of no area at that dropped. (Returns the kept, the dropped count.)"""
    out, dropped = [], 0
    for p, n, uv, mat in tris:
        q = tuple(tuple(rnd(c, 3) for c in x) for x in p)
        fn = cross(sub(q[1], q[0]), sub(q[2], q[0]))
        if dot(fn, fn) < 1e-18:
            dropped += 1
            continue
        out.append((q, n, uv, mat))
    return out, dropped


def to_frame(tris, r, t):
    rt = transpose3(r)
    out = []
    for p, n, uv, mat in tris:
        q = tuple(apply3(rt, sub(x, t)) for x in p)
        nn = tuple(tuple(rnd(c, 3) for c in unit(apply3(rt, v))) if v else None for v in n) if n else None
        out.append((q, nn, uv, mat))
    return finish(out)


def clustered(tris, cell, lo):
    """Vertex clustering: corners snapped to a grid of cells, each cell's corners merged at their middle; triangles
    with two corners in one cell dropped, as are repeats. Normals and uv stay the triangles' own."""
    key, acc = {}, {}
    for t in tris:
        for p in t[0]:
            if p in key:
                continue
            k = (int(math.floor((p[0] - lo[0]) / cell)), int(math.floor((p[1] - lo[1]) / cell)),
                 int(math.floor((p[2] - lo[2]) / cell)))
            key[p] = k
            a = acc.get(k)
            if a is None:
                acc[k] = [p[0], p[1], p[2], 1]
            else:
                a[0] += p[0]
                a[1] += p[1]
                a[2] += p[2]
                a[3] += 1
    rep = {k: (round(a[0] / a[3], 3) + 0.0, round(a[1] / a[3], 3) + 0.0, round(a[2] / a[3], 3) + 0.0)
           for k, a in acc.items()}                         # (to the millimetre, as finish() would)
    out, seen = [], set()
    for p, n, uv, mat in tris:
        ka, kb, kc = key[p[0]], key[p[1]], key[p[2]]
        if ka == kb or kb == kc or ka == kc:
            continue
        sig = min((ka, kb, kc), (kb, kc, ka), (kc, ka, kb)) + (mat,)
        if sig in seen:
            continue
        seen.add(sig)
        q = (rep[ka], rep[kb], rep[kc])
        fn = cross(sub(q[1], q[0]), sub(q[2], q[0]))
        if dot(fn, fn) >= 1e-18:
            out.append((q, n, uv, mat))
    return out


def reduce_node(tris, target):
    """At most target triangles by vertex clustering: the finest grid that fits (the most triangles under it)."""
    if len(tris) <= target:
        return tris
    if target <= 0:
        return []
    lo = [min(p[k] for t in tris for p in t[0]) for k in range(3)]
    hi = [max(p[k] for t in tris for p in t[0]) for k in range(3)]
    diag = math.sqrt(sum((hi[k] - lo[k]) ** 2 for k in range(3)))
    if diag <= 0:
        return []
    c = diag / (2.0 * math.sqrt(target) + 1.0)
    o = clustered(tris, c, lo)
    best = None
    if len(o) <= target:
        fit, over, best = c, None, o
        for _ in range(24):
            c /= 1.5
            o = clustered(tris, c, lo)
            if len(o) > target:
                over = c
                break
            fit = c
            if len(o) > len(best):
                best = o
        if over is None:
            return best
    else:
        over, fit = c, None
        for _ in range(40):
            c *= 1.5
            o = clustered(tris, c, lo)
            if len(o) <= target:
                fit, best = c, o
                break
            over = c
        if fit is None:
            return []
    for _ in range(8):
        mid = (over + fit) / 2
        o = clustered(tris, mid, lo)
        if len(o) <= target:
            fit = mid
            if len(o) > len(best):
                best = o
        else:
            over = mid
    return best


def reduce_model(geoms, budget):
    """Each node's triangles cut to its share of budget, in proportion to what it has. Clustering can't cut a node
    to any count (a box is 12 triangles or a flattened few), so: small nodes it only deleted (2% of the budget or
    less, all of them together at most a quarter of it) are kept whole and the rest shared again; slack is shared
    out again, and what's still left taken by the biggest nodes."""
    if sum(len(g) for g in geoms) <= budget:
        return list(geoms)
    whole = set()
    while True:
        out = shares(geoms, budget, whole)
        room = budget // 4 - sum(len(geoms[k]) for k in whole)
        add = []
        for k in sorted((k for k, g in enumerate(geoms) if g and not out[k] and k not in whole and
                         len(g) * 50 <= budget), key=lambda k: (len(geoms[k]), k)):
            if len(geoms[k]) <= room:
                add.append(k)
                room -= len(geoms[k])
        if not add:
            return out
        whole.update(add)


def shares(geoms, budget, whole):
    b = budget - sum(len(geoms[k]) for k in whole)
    rest = sum(len(g) for k, g in enumerate(geoms) if k not in whole)
    tried = [len(g) if k in whole else len(g) * b // rest if rest else 0 for k, g in enumerate(geoms)]
    out = [g if k in whole else reduce_node(g, tried[k]) for k, g in enumerate(geoms)]
    for _ in range(3):
        slack = budget - sum(len(o) for o in out)
        short = [k for k, g in enumerate(geoms) if len(out[k]) < len(g)]
        weight = sum(len(geoms[k]) for k in short)
        if slack <= 0 or not weight:
            break
        grew = False
        for k in short:
            extra = slack * len(geoms[k]) // weight
            if len(out[k]) + extra > tried[k]:          # (a target no higher finds what it found before)
                tried[k] = len(out[k]) + extra
                o = reduce_node(geoms[k], tried[k])
                if len(o) > len(out[k]):
                    out[k], grew = o, True
        if not grew:
            break
    for k in sorted(range(len(geoms)), key=lambda k: (-len(geoms[k]), k)):    # then the biggest take what's left
        slack = budget - sum(len(o) for o in out)
        if slack <= 0:
            break
        if len(out[k]) < len(geoms[k]) and len(out[k]) + slack > tried[k]:
            tried[k] = len(out[k]) + slack
            o = reduce_node(geoms[k], tried[k])
            if len(o) > len(out[k]):
                out[k] = o
    return out


# ---- the scene as text -----------------------------------------------------------------------------------------------

def prune(sc):
    """Nodes kept: those with triangles, and turning ones with such below them; the rest folded into their
    children (their frames go, nothing else: the triangles are in the model's frame). Over MAX_NODES, the leaves
    with the fewest triangles (still ones first) are merged into their parents."""
    nodes = sc.nodes
    sub_ = [bool(nd.tris) for nd in nodes]
    for i in range(len(nodes) - 1, 0, -1):
        if sub_[i]:
            sub_[nodes[i].parent] = True
    for i, nd in enumerate(nodes):
        nd.keep = i == 0 or bool(nd.tris) or (nd.animated and sub_[i] and not nd.point)
    merged = []
    while True:
        kept = [i for i, nd in enumerate(nodes) if nd.keep]
        if len(kept) <= MAX_NODES:
            break
        parents = {kept_parent(sc, i) for i in kept[1:]}
        leaves = [i for i in kept[1:] if i not in parents]
        pick = min(leaves, key=lambda i: (nodes[i].animated, len(nodes[i].tris), -i))
        p = kept_parent(sc, pick)
        nodes[p].tris.extend(nodes[pick].tris)
        nodes[pick].tris, nodes[pick].keep = [], False
        merged.append(clean(nodes[pick].name, "node"))
    if merged:
        sc.notes.append("%d nodes merged into their parents (dgk's loader takes %d nodes, the root one of them): %s"
                        % (len(merged), MAX_NODES, ", ".join(merged[:8]) + (" ..." if len(merged) > 8 else "")))
    return [i for i, nd in enumerate(nodes) if nd.keep]


def kept_parent(sc, i):
    p = sc.nodes[i].parent
    while p > 0 and not sc.nodes[p].keep:
        p = sc.nodes[p].parent
    return max(p, 0)


def lca(srcs, parent):
    chains = []
    for x in srcs:
        c = []
        while x is not None and x >= 0:
            c.append(x)
            x = parent.get(x, -1)
        chains.append(c[::-1])
    best = None
    for k in range(min(len(c) for c in chains) if chains else 0):
        if all(c[k] == chains[0][k] for c in chains):
            best = chains[0][k]
        else:
            break
    return best


def mesh_block(tris, names, ind, levels):
    counts = {}
    for t in tris:
        counts[t[3]] = counts.get(t[3], 0) + 1
    main = max(sorted(counts), key=lambda m: counts[m])
    out = [ind + "mesh mat %s%s" % (names[main], " levels " + levels if levels else "")]
    verts, faces = {}, []
    for p, n, uv, mat in tris:
        idx = []
        for k in range(3):
            v = nums(p[k], 3)
            if n and n[k]:
                v += " n " + nums(n[k], 3)
            if uv and uv[k]:
                v += " uv " + nums(uv[k], 4)
            if v not in verts:
                verts[v] = len(verts) + 1
                out.append(ind + "  v " + v)
            idx.append(verts[v])
        faces.append(ind + "  f %d %d %d" % tuple(idx) + ("" if mat == main else " mat %s" % names[mat]))
    if len(verts) > 65535:
        raise ModelError("", "a mesh of %d vertices: dgk's packs take 65,535 a node and level" % len(verts))
    return out + faces + [ind + "end"]


def write_text(sc, model, budget, source):
    notes = sc.notes
    kept = prune(sc)
    nodes = sc.nodes
    kp = {i: kept_parent(sc, i) for i in kept[1:]}
    children = {i: [] for i in kept}
    for i in kept[1:]:
        children[kp[i]].append(i)

    # names
    used = {"root"}
    name = {0: "root"}
    for i in kept[1:]:
        name[i] = unique(clean(nodes[i].name, "node"), used)

    # frames: rotations to the hundredth of a degree, pivots to the millimetre; the triangles then go into
    # those frames exactly, so what's drawn is the source to the millimetre
    frame = {0: (ident(), (0.0, 0.0, 0.0))}
    rest_local, angles, pivot = {}, {}, {}
    scaled = []
    for i in kept[1:]:
        nd = nodes[i]
        rp, tp = frame[kp[i]]
        y, p, r = (rnd(a, 2) for a in ypr_of(mul3(transpose3(rp), nd.r)))
        y, r = rnd(wrap180(y), 2), rnd(wrap180(r), 2)
        rl = rot_ypr(y, p, r)
        piv = tuple(rnd(c, 3) for c in apply3(transpose3(rp), sub(nd.t, tp)))
        frame[i] = (mul3(rp, rl), add(tp, apply3(rp, piv)))
        rest_local[i], angles[i], pivot[i] = rl, (y, p, r), piv
        if nd.src is not None and hasattr(sc, "src_rest"):
            a, _ = sc.src_rest(nd.src)
            _, srest = polar(a)
            if max(abs(srest[k] - ident()[k]) for k in range(9)) > 1e-4:
                scaled.append(name[i])
    if scaled:
        notes.append("scale baked into the vertices (our nodes have none): %s" %
                     (", ".join(scaled[:8]) + (" ..." if len(scaled) > 8 else "")))

    # points: glTF empties, in the nearest kept node's frame
    points = {i: [] for i in kept}
    pused = set()
    for j, nd in enumerate(nodes):
        if not nd.point:
            continue
        at = j
        while not nodes[at].keep:
            at = nodes[at].parent
        r, t = frame[at]
        rt = transpose3(r)
        pos = tuple(rnd(c, 3) for c in apply3(rt, sub(nd.t, t)))
        d = tuple(rnd(c, 3) for c in unit(apply3(rt, nd.dir)))
        points[at].append((unique(clean(nd.name, "point"), pused), pos, d))

    # geometry, full and per level
    full = {}
    for i in kept:
        full[i], dropped = to_frame(nodes[i].tris, *frame[i])
        sc.degenerate += dropped
    if sc.degenerate:
        notes.append("%d triangles of no area (at a millimetre) dropped" % sc.degenerate)
    total = sum(len(full[i]) for i in kept)
    if total == 0:
        raise ModelError(source, "no triangles to import")
    per_level = [full] * LEVELS
    if budget:
        cache = {}
        said = []
        for lv in range(LEVELS):
            b = budget[lv]
            if total <= b:
                continue
            if b not in cache:
                red = reduce_model([full[i] for i in kept], b)
                cache[b] = dict(zip(kept, red))
            per_level[lv] = cache[b]
            got = sum(len(v) for v in cache[b].values())
            said.append("%s %d of %d" % (LEVEL_WORDS[lv].capitalize(), got, b))
        if said:
            notes.append("budget: %d triangles in all; reduced by vertex clustering (each node's share in "
                         "proportion; small nodes whole or not at all) to %s; the other levels have them all" %
                         (total, ", ".join(said)))

    # materials: those used, in the source's order
    used_m = sorted({t[3] for lvl in per_level for i in kept for t in lvl[i]})
    mused = set()
    mname = {m: unique(clean(sc.mats[m].name, "mat%d" % m), mused) for m in used_m}
    skipped = len([m for m in range(len(sc.mats)) if m not in mname and sc.mats[m].name != "default"])
    if skipped:
        notes.append("%d materials not used by any triangle: left out" % skipped)

    body = ["model %s" % model]
    if budget:
        body.append("budget %s" % ",".join(str(b) for b in budget))
    body.append("")
    for m in used_m:
        body.append(sc.mats[m].statement(mname[m]))

    def node_lines(i, depth):
        ind = "  " * depth
        out = []
        if i:
            head = ind + "node " + name[i]
            if any(pivot[i]):
                head += " at " + nums(pivot[i], 3)
            for word, a in zip(("yaw", "pitch", "roll"), angles[i]):
                if a:
                    head += " %s %s" % (word, num(a, 2))
            out.append(head)
            ind += "  "
        groups = []                         # [(triangles, [levels])], one a distinct geometry
        for lv in range(LEVELS):
            g = per_level[lv][i]
            for gr in groups:
                if gr[0] == g:
                    gr[1].append(lv)
                    break
            else:
                groups.append((g, [lv]))
        for g, lvs in groups:
            if g:
                out.extend(mesh_block(g, mname, ind, None if len(lvs) == LEVELS else
                                      ",".join(LEVEL_WORDS[lv] for lv in lvs)))
        for pname, pos, d in points[i]:
            out.append(ind + "point %s at %s%s" % (pname, nums(pos, 3),
                                                  "" if d == (0.0, 0.0, 1.0) else " dir " + nums(d, 3)))
        for c in children[i]:
            out.extend(node_lines(c, depth + 1 if i else depth))
        if i:
            out.append("  " * depth + "end")
        return out

    body.append("")
    body.extend(node_lines(0, 0))

    # clips
    nclips = 0
    if sc.anims:
        anchor = lca([nodes[i].src for i in kept[1:] if nodes[i].src is not None], sc.src_parent)
        up = set()
        x = anchor
        while x is not None and x >= 0:
            up.add(x)
            x = sc.src_parent.get(x, -1)
        need = sorted({nodes[i].src for i in kept[1:]} | ({anchor} if anchor is not None else set()))
        rest_anchor = sc.src_rest(anchor)[1] if anchor is not None else None
        for an in sc.anims:
            lost = [clean(nodes[sc.snode[src]].name, "node") for src, far in an.moved if far > 0.001 and src not in up]
            if lost:
                notes.append("clip %s: translation of %s dropped (only the root's moves: `key T root X Y Z`)" %
                             (an.name, ", ".join(lost[:6])))
            t0 = an.times[0]
            keys = []
            for t in an.times:
                rt = rnd(t - t0, 3)
                if keys and rt <= keys[-1][0]:
                    continue
                keys.append((rt, an.pose(t, need)))
            tracks, prev = {}, {}
            for i in kept[1:]:
                src = nodes[i].src
                vals = []
                for _, pose in keys:
                    rk = pose[src][0]
                    rp = pose[nodes[kp[i]].src][0] if kp[i] else ident()
                    rel = mul3(transpose3(rest_local[i]), mul3(transpose3(rp), rk))
                    a = ypr_near(rel, prev.get(i))
                    prev[i] = a
                    vals.append(tuple(rnd(c, 2) for c in a))
                if any(any(v) for v in vals):
                    tracks[i] = vals
            root = None
            if anchor is not None:
                root = [tuple(rnd(c, 3) for c in sub(pose[anchor][1], rest_anchor)) for _, pose in keys]
                if not any(any(v) for v in root):
                    root = None
            if not tracks and root is None:
                notes.append("clip %s turns no node kept here: dropped" % an.name)
                continue
            length = keys[-1][0] if keys[-1][0] > 0 else 1.0
            same = all(abs(wrap180(a - b)) <= 0.5 for v in tracks.values() for a, b in zip(v[0], v[-1]))
            if root:
                same = same and max(abs(a - b) for a, b in zip(root[0], root[-1])) <= 0.001
            cname = an.name
            body.append("")
            body.append("clip %s length %s%s" % (cname, num(length, 3), "" if same else " once"))
            for k, (t, _) in enumerate(keys):
                body.append("  key %s%s" % (num(t, 3), " root " + nums(root[k], 3) if root else ""))
                for i in kept[1:]:
                    if i in tracks:
                        v = tracks[i][k]
                        body.append("    %s%s" % (name[i], "".join(" %s %s" % (w, num(a, 2)) for w, a in
                                                                zip(("yaw", "pitch", "roll"), v) if a)))
            body.append("end")
            nclips += 1
            if not same:
                notes.append("clip %s: its last key isn't its first: played once (`once`)" % cname)

    # the header
    head = ["# %s: imported from %s (%s) by tools/mdl.py import. The text is the source now: edit it freely." %
            (model, os.path.basename(source), sc.kind)]
    done = ["%s" % sc.frame,
            "%d node%s, %d triangles, %d material%s, %d clip%s; positions to the millimetre, normals as given" %
            (len(kept) - 1, "" if len(kept) == 2 else "s", total, len(used_m), "" if len(used_m) == 1 else "s",
             nclips, "" if nclips == 1 else "s")] + sc.done
    head += textwrap.wrap("converted: " + "; ".join(done), 116, initial_indent="# ", subsequent_indent="#   ")
    if notes:
        head.append("# notes:")
        for n in notes:
            head += textwrap.wrap(n, 116, initial_indent="#   - ", subsequent_indent="#     ")
    return "\n".join(head + [""] + body) + "\n"


def import_file(path, name=None, budget=None, scale=1.0):
    """A glTF 2.0 (.gltf, .glb) or OBJ file as the text format: (text, notes: what was dropped, reduced, guessed).
    name: the model's (None: the file's); budget: triangles a level (Low, Medium, High, Ultra) or None; scale: a
    factor on positions (0.01 for centimetres)."""
    if not os.path.isfile(path):
        raise ModelError(path, "no such file")
    if not scale > 0:
        raise ModelError(path, "scale: a factor above 0")
    if name and re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
        model = name
    else:
        model = clean(name or os.path.splitext(os.path.basename(path))[0], "model")
    if budget is not None:
        budget = [int(b) for b in budget][:LEVELS] or None
        if budget:
            if any(b < 0 for b in budget):
                raise ModelError(path, "budget: triangles, 0 or more")
            budget += [budget[-1]] * (LEVELS - len(budget))
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext in (".gltf", ".glb"):
            sc = read_gltf(path, scale)
        elif ext == ".obj":
            sc = read_obj(path, scale, model)
        else:
            raise ModelError(path, "import reads .gltf, .glb and .obj")
    except (KeyError, IndexError, TypeError, ValueError, struct.error) as e:
        raise ModelError(path, "can't read it (%s: %s)" % (type(e).__name__, e))
    if scale != 1:
        sc.done.append("positions times %g" % scale)
    text = write_text(sc, model, budget, path)
    return text, list(sc.notes)
