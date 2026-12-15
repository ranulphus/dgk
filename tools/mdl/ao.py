"""ao.py - shading baked into a model (docs/models.md's `ao`): how open each corner is to the sky around it.

From each corner, RAYS rays go out over its side of the surface (cosine-weighted, in fixed directions: a golden-angle
spiral), as far as the model's `ao` radius; the share that meet nothing of the model at that level is the corner's
openness. Stored as the light it keeps, 255 * (1 - strength * (1 - openness)), a byte a vertex (the pack's MVAO,
format 1.1). float64 throughout and no randomness, so a build gives the same bytes anywhere. The model at rest, its
hidden nodes left out (as a game first shows it); glowing, unlit and see-through parts neither shaded nor shading.
"""
import math

from .model import LEVELS, F_GLOW, F_UNLIT, pose_world, apply3, add, sub, dot, cross, unit, normal_matrix, bounds

RAYS = 48


def _dirs(k):
    """k directions over the hemisphere about +z, cosine-weighted (equal-area on the disc, lifted)."""
    out, ga = [], math.pi * (3.0 - math.sqrt(5.0))
    for i in range(k):
        u = (i + 0.5) / k
        r, phi = math.sqrt(u), i * ga
        out.append((r * math.cos(phi), r * math.sin(phi), math.sqrt(max(0.0, 1.0 - u))))
    return out


DIRS = _dirs(RAYS)


def _frame(n):
    a = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)
    t = unit(cross(a, n))
    return t, cross(n, t)


class _BVH:
    """Triangles in a tree of boxes (median splits on the longest axis), for rays that only ask 'anything?'."""

    def __init__(self, tris):
        self.tris = tris                                # [(a, b, c)] world corners
        self.nodes = []                                 # (lo, hi, left, right, first, count)
        self.order = list(range(len(tris)))
        self.cent = [tuple((a[k] + b[k] + c[k]) / 3.0 for k in range(3)) for a, b, c in tris]
        if tris:
            self._build(0, len(tris))

    def _build(self, first, count):
        idx = self.order[first:first + count]
        lo = [min(min(self.tris[i][j][k] for j in range(3)) for i in idx) for k in range(3)]
        hi = [max(max(self.tris[i][j][k] for j in range(3)) for i in idx) for k in range(3)]
        me = len(self.nodes)
        self.nodes.append(None)
        if count <= 4:
            self.nodes[me] = (lo, hi, -1, -1, first, count)
            return me
        axis = max(range(3), key=lambda k: hi[k] - lo[k])
        idx.sort(key=lambda i: (self.cent[i][axis], i))
        self.order[first:first + count] = idx
        half = count // 2
        left = self._build(first, half)
        right = self._build(first + half, count - half)
        self.nodes[me] = (lo, hi, left, right, first, count)
        return me

    def hit(self, o, d, tmax):
        """Whether the ray o + t d meets a triangle for 0 < t < tmax."""
        if not self.nodes:
            return False
        inv = tuple(1.0 / c if c != 0.0 else 1e30 for c in d)
        stack = [0]
        tris, order, nodes = self.tris, self.order, self.nodes
        while stack:
            lo, hi, left, right, first, count = nodes[stack.pop()]
            t0, t1 = 0.0, tmax
            for k in range(3):
                a, b = (lo[k] - o[k]) * inv[k], (hi[k] - o[k]) * inv[k]
                if a > b:
                    a, b = b, a
                t0, t1 = max(t0, a), min(t1, b)
                if t0 > t1:
                    break
            else:
                if left < 0:
                    for i in order[first:first + count]:
                        if _ray_tri(o, d, tris[i], tmax):
                            return True
                else:
                    stack.append(left)
                    stack.append(right)
        return False


def _ray_tri(o, d, tri, tmax):
    a, b, c = tri
    e1, e2 = sub(b, a), sub(c, a)
    p = cross(d, e2)
    det = dot(e1, p)
    if -1e-12 < det < 1e-12:
        return False
    inv = 1.0 / det
    s = sub(o, a)
    u = dot(s, p) * inv
    if u < 0.0 or u > 1.0:
        return False
    q = cross(s, e1)
    v = dot(d, q) * inv
    if v < 0.0 or u + v > 1.0:
        return False
    t = dot(e2, q) * inv
    return 1e-9 < t < tmax


def strength(model, mat):
    s = mat.ao if getattr(mat, "ao", None) is not None else model.ao
    return 0.0 if mat.flags & (F_GLOW | F_UNLIT) or mat.alpha < 255 else max(0.0, min(1.0, s))


def bake(model):
    """Each triangle's corners' kept light (tri.ao, three bytes) where its material has a strength; else None."""
    mats = model.materials
    if not any(strength(model, mt) > 0 for mt in mats):
        return
    lo, hi, _, reach = bounds(model)
    radius = model.ao_radius if model.ao_radius else max(0.25, min(6.0, 0.15 * reach))
    eps = max(1e-4, 0.002 * reach)
    pose = pose_world(model)
    done = {}                                           # (level's occluders' key) -> per-corner cache
    for level in range(LEVELS):
        occ = []
        for i, nd in enumerate(model.nodes):
            m3, t3, vis = pose[i]
            if not vis:
                continue
            for tri in nd.levels[level]:
                if strength(model, mats[tri.mat]) == 0 and mats[tri.mat].flags & (F_GLOW | F_UNLIT):
                    continue
                if mats[tri.mat].alpha < 255:
                    continue
                occ.append(tuple(add(apply3(m3, q), t3) for q in tri.p))
        key = tuple(occ)
        if key not in done:
            done[key] = (_BVH(occ), {})
        bvh, cache = done[key]
        for i, nd in enumerate(model.nodes):
            m3, t3, _ = pose[i]
            nm = normal_matrix(m3)
            for tri in nd.levels[level]:
                s = strength(model, mats[tri.mat])
                if s == 0:
                    tri.ao = None
                    continue
                out = []
                for q, n in zip(tri.p, tri.n):
                    p = add(apply3(m3, q), t3)
                    w = unit(apply3(nm, n))
                    ck = (p, w, s)
                    if ck not in cache:
                        t, b = _frame(w)
                        o = add(p, tuple(c * eps for c in w))
                        free = 0
                        for x, y, z in DIRS:
                            d = (t[0] * x + b[0] * y + w[0] * z, t[1] * x + b[1] * y + w[1] * z,
                                 t[2] * x + b[2] * y + w[2] * z)
                            if not bvh.hit(o, d, radius):
                                free += 1
                        openness = free / float(RAYS)
                        cache[ck] = int(round(255.0 * (1.0 - s * (1.0 - openness))))
                    out.append(cache[ck])
                tri.ao = tuple(out)
