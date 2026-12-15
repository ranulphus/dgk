"""model.py - the in-memory model (what the text builds, what packs, previews and glTF exports are made from).

The frame (docs/models.md): metres; x the model's right, y up, z forward. Every node's geometry is in the node's own
frame, whose origin is the node's pivot. Matrices are row-major 3x3 tuples; affine transforms are (m3, t3).

Angles are degrees, by their effect (the same in the C loader, src/model.c):
  yaw   +  turns the front (+z) toward the right (+x)
  pitch +  raises the front (+z toward +y); a limb hanging down (-y) swings forward
  roll  +  lowers the right side (+x toward -y)
  spin about x + : the top (+y) moves forward (a wheel rolling forward); about y: as yaw; about z: as roll
A node's rotation is yaw . pitch . roll (roll applied first).
"""
import math

LEVELS = 4                                  # Low, Medium, High, Ultra
LEVEL_NAMES = ("Low", "Medium", "High", "Ultra")

# material flags (MMAT), as in docs/models.md
F_PAINT, F_GLASS, F_METAL, F_GLOW, F_DECAL, F_UNLIT, F_TWO_SIDED = 1, 2, 4, 8, 16, 32, 64
HINT_NONE, HINT_SPIN, HINT_STEER, HINT_SCALE = 0, 1, 2, 3
AXES = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}


class ModelError(Exception):
    """An error in a model's source: where (file, line) and what."""

    def __init__(self, where, msg):
        Exception.__init__(self, "%s: %s" % (where, msg) if where else msg)
        self.where, self.msg = where, msg


class Material:
    def __init__(self, name):
        self.name = name
        self.rgb = (200, 200, 200)
        self.alpha = 255
        self.flags = 0
        self.paint = 0                      # the paint slot (with F_PAINT)
        self.glow = ""                      # the glow's channel (with F_GLOW)
        self.glint = 0.0
        self.texture = ""                   # a texture's name (the game's own, or one in the pack)
        self.ao = None                      # the baked shading's strength here (None: the model's)
        self.project = None                 # ("box", texels a metre) or ("fixed", u, v) or None


class Tri:
    """A triangle in its node's frame: corners p, their normals n, their texture coordinates uv, its material."""
    __slots__ = ("p", "n", "uv", "mat", "ao")

    def __init__(self, p, n, uv, mat, ao=None):
        self.p, self.n, self.uv, self.mat, self.ao = p, n, uv, mat, ao    # ao: corners' kept light (ao.py), or None


class Node:
    def __init__(self, name, parent):
        self.name = name
        self.parent = parent                # index, -1 for the root
        self.pivot = (0.0, 0.0, 0.0)        # in the parent's frame
        self.rot = ident()                  # the rest rotation, in the parent's frame
        self.hint = HINT_NONE
        self.hint_axis = (1.0, 0.0, 0.0)    # in the node's frame
        self.channel = ""
        self.hidden = False
        self.far_m = 0.0                    # beyond this the node isn't drawn (0: always)
        self.levels = [[] for _ in range(LEVELS)]   # triangles a level
        self.boxes = []                     # (kind 0 shadow / 1 collision, centre, half sizes)


class Point:
    def __init__(self, name, node, pos, dir_, size):
        self.name, self.node, self.pos, self.dir, self.size = name, node, pos, dir_, size


class Track:
    """One node's keys in a clip (node -1: the root's offset): [(time, (a, b, c))]."""

    def __init__(self, node):
        self.node, self.keys = node, []


class Clip:
    def __init__(self, name):
        self.name = name
        self.length = 1.0
        self.loop = True
        self.smooth = False
        self.tracks = []


class Texture:
    def __init__(self, name, w, h, rgba):
        self.name, self.w, self.h, self.rgba = name, w, h, rgba


class Model:
    def __init__(self, name, where):
        self.name = name
        self.where = where
        self.materials = []                 # used materials, in order of definition
        self.nodes = [Node("root", -1)]
        self.points = []
        self.clips = []
        self.textures = []
        self.budget = None                  # triangles a level, or None
        self.ao, self.ao_radius = 0.0, 0.0  # baked shading (ao.py): its strength, how far it looks (0: by size)
        self.split = [0] * LEVELS           # each level's triangles split into four this many times (finer shading)
        self.warnings = []

    def node_index(self, name):
        for i, n in enumerate(self.nodes):
            if n.name == name:
                return i
        return -1

    def tris(self, level):
        return sum(len(n.levels[level]) for n in self.nodes)


# ---- small vector maths (float64 throughout; packs round to float32 once) ---------------------------------------

def ident():
    return (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)


def mul3(a, b):
    return tuple(sum(a[r * 3 + k] * b[k * 3 + c] for k in range(3)) for r in range(3) for c in range(3))


def apply3(m, v):
    return (m[0] * v[0] + m[1] * v[1] + m[2] * v[2], m[3] * v[0] + m[4] * v[1] + m[5] * v[2],
            m[6] * v[0] + m[7] * v[1] + m[8] * v[2])


def transpose3(m):
    return (m[0], m[3], m[6], m[1], m[4], m[7], m[2], m[5], m[8])


def det3(m):
    return (m[0] * (m[4] * m[8] - m[5] * m[7]) - m[1] * (m[3] * m[8] - m[5] * m[6]) +
            m[2] * (m[3] * m[7] - m[4] * m[6]))


def add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def scale(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def unit(a):
    l = math.sqrt(dot(a, a))
    return (a[0] / l, a[1] / l, a[2] / l) if l > 0 else a


def rot_yaw(deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return (c, 0.0, s, 0.0, 1.0, 0.0, -s, 0.0, c)


def rot_pitch(deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return (1.0, 0.0, 0.0, 0.0, c, s, 0.0, -s, c)


def rot_roll(deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return (c, s, 0.0, -s, c, 0.0, 0.0, 0.0, 1.0)


def rot_ypr(yaw, pitch, roll):
    return mul3(rot_yaw(yaw), mul3(rot_pitch(pitch), rot_roll(roll)))


def rot_hint(axis, deg):
    """A spin or steer of deg about a node's axis, by the rules above (x: top forward; y: as yaw; z: as roll)."""
    if axis == AXES["x"]:
        return rot_pitch(-deg)
    if axis == AXES["y"]:
        return rot_yaw(deg)
    if axis == AXES["z"]:
        return rot_roll(deg)
    raise ModelError("", "a hint's axis is x, y or z")


# ---- posing (the same as src/model.c's dgk_model_pose) -------------------------------------------------------------

def sample_track(track, t, length, loop, smooth):
    keys = track.keys
    if not keys:
        return (0.0, 0.0, 0.0)
    if len(keys) == 1:
        return keys[0][1]
    if loop:
        t = t % length if length > 0 else 0.0
    else:
        t = min(max(t, 0.0), length)
    # the keys around t (wrapping past the last into the first when looping)
    i = 0
    while i < len(keys) and keys[i][0] <= t:
        i += 1
    if i == 0:
        if not loop:
            return keys[0][1]
        k0, k1 = keys[-1], keys[0]
        t0, t1 = k0[0] - length, k1[0]
    elif i == len(keys):
        if not loop:
            return keys[-1][1]
        k0, k1 = keys[-1], keys[0]
        t0, t1 = k0[0], k1[0] + length
    else:
        k0, k1 = keys[i - 1], keys[i]
        t0, t1 = k0[0], k1[0]
    f = 0.0 if t1 <= t0 else (t - t0) / (t1 - t0)
    if smooth:
        f = f * f * (3 - 2 * f)
    return tuple(k0[1][j] + (k1[1][j] - k0[1][j]) * f for j in range(3))


def clip_angles(model, clip, t):
    """Per node (yaw, pitch, roll) and the root's offset of a clip at time t."""
    ang = [None] * len(model.nodes)
    root = (0.0, 0.0, 0.0)
    for tr in clip.tracks:
        v = sample_track(tr, t, clip.length, clip.loop, clip.smooth)
        if tr.node < 0:
            root = v
        else:
            ang[tr.node] = v
    return ang, root


def pose_world(model, angles=None, hints=None, root=(0.0, 0.0, 0.0), visible=None):
    """Each node's world transform (m3, t3, visible): angles per node (yaw, pitch, roll) or None, hints per node
    (degrees for spin/steer, a factor for scale) or None."""
    out = []
    for i, n in enumerate(model.nodes):
        r = n.rot
        if angles and angles[i] is not None:
            r = mul3(r, rot_ypr(*angles[i]))
        if hints and hints[i] is not None:
            if n.hint in (HINT_SPIN, HINT_STEER):
                r = mul3(r, rot_hint(n.hint_axis, hints[i]))
            elif n.hint == HINT_SCALE:
                s = [1.0, 1.0, 1.0]
                s[n.hint_axis.index(1.0)] = hints[i]
                r = mul3(r, (s[0], 0, 0, 0, s[1], 0, 0, 0, s[2]))
        t = n.pivot if i else add(n.pivot, root)
        vis = (not n.hidden) if visible is None else visible[i]
        if n.parent >= 0:
            pm, pt, pv = out[n.parent]
            out.append((mul3(pm, r), add(apply3(pm, t), pt), vis and pv))
        else:
            out.append((r, t, vis))
    return out


def normal_matrix(m):
    """Normals' turn under m: its inverse's transpose (its cofactors), right under a scale hint's stretch too."""
    return (m[4] * m[8] - m[5] * m[7], m[5] * m[6] - m[3] * m[8], m[3] * m[7] - m[4] * m[6],
            m[2] * m[7] - m[1] * m[8], m[0] * m[8] - m[2] * m[6], m[1] * m[6] - m[0] * m[7],
            m[1] * m[5] - m[2] * m[4], m[2] * m[3] - m[0] * m[5], m[0] * m[4] - m[1] * m[3])


def world_tris(model, level, pose=None):
    """The model's triangles in its frame, posed (pose_world's output, or the rest pose): [(p3, n3, mat, ao)], ao
    the corners' baked shading (ao.py) or None."""
    pose = pose or pose_world(model)
    out = []
    for i, n in enumerate(model.nodes):
        m, t, vis = pose[i]
        if not vis:
            continue
        nm = normal_matrix(m)
        for tri in n.levels[level]:
            p = tuple(add(apply3(m, q), t) for q in tri.p)
            nn = tuple(unit(apply3(nm, q)) for q in tri.n)
            out.append((p, nn, tri.mat, tri.ao))
    return out


def bounds(model):
    """The rest pose's box over every level, hidden nodes too (a game may show them), and its sphere."""
    shown = pose_world(model, visible=[True] * len(model.nodes))
    lo, hi = [1e30] * 3, [-1e30] * 3
    for level in range(LEVELS):
        for p, _, _, _ in world_tris(model, level, shown):
            for q in p:
                for k in range(3):
                    lo[k] = min(lo[k], q[k])
                    hi[k] = max(hi[k], q[k])
    if lo[0] > hi[0]:
        lo, hi = [0.0] * 3, [0.0] * 3
    c = tuple((lo[k] + hi[k]) / 2 for k in range(3))
    r = 0.0
    for level in range(LEVELS):
        for p, _, _, _ in world_tris(model, level, shown):
            for q in p:
                r = max(r, math.sqrt(dot(sub(q, c), sub(q, c))))
    return tuple(lo), tuple(hi), c, r
