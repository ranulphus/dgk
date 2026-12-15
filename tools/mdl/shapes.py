"""shapes.py - the primitives, each made in its own frame about its centre: lists of (p, n) triangles, p three
corners and n three corner normals (None for flat: the face's). Convex shapes are wound by convex() afterwards.

box, wedge, fin and cyl are Echoes' (game/src/render/shipmesh.c, 2026-11-20), corner for corner, so its ships
convert pixel-equal; rbox and cyl's `fw` ring are Fifth Wheel's (game/src/mesh.c, 2026-12-14), the same way; the
rest serve the other games and new models.
"""
import math
from .model import add, sub, scale, dot, cross, unit


def _tri(out, a, b, c, n=None):
    out.append(((a, b, c), n))


def _quad(out, a, b, c, d):
    _tri(out, a, b, c)
    _tri(out, a, c, d)


def face_normal(p):
    return cross(sub(p[1], p[0]), sub(p[2], p[0]))


def convex(tris, mid=(0.0, 0.0, 0.0)):
    """Shipmesh's rule: each face of a convex part faces away from its middle; corners' normals on the face's side.
    Faces wound inward are turned (their second and third corners swapped); zero-area faces dropped."""
    out = []
    for p, n in tris:
        fn = face_normal(p)
        l = math.sqrt(dot(fn, fn))
        if l <= 0:
            continue
        fn = scale(fn, 1 / l)
        cen = scale(add(add(p[0], p[1]), p[2]), 1.0 / 3)
        if dot(sub(cen, mid), fn) < 0:
            p = (p[0], p[2], p[1])
            if n:
                n = (n[0], n[2], n[1])
            fn = scale(fn, -1)
        if n is None:
            n = (fn, fn, fn)
        else:
            n = tuple(q if dot(q, fn) >= 0 else scale(q, -1) for q in n)
        out.append((p, n))
    return out


def flat(tris):
    """Faces' own normals where none were given; zero-area faces dropped (winding kept)."""
    out = []
    for p, n in tris:
        fn = face_normal(p)
        l = math.sqrt(dot(fn, fn))
        if l <= 0:
            continue
        fn = scale(fn, 1 / l)
        out.append((p, n if n else (fn, fn, fn)))
    return out


# ---- Echoes' kit --------------------------------------------------------------------------------------------------

def _hexa(out, c):
    _quad(out, c[0], c[1], c[2], c[3])          # back (z-)
    _quad(out, c[7], c[6], c[5], c[4])          # front (z+)
    _quad(out, c[0], c[4], c[5], c[1])          # bottom
    _quad(out, c[3], c[2], c[6], c[7])          # top
    _quad(out, c[1], c[5], c[6], c[2])          # right
    _quad(out, c[0], c[3], c[7], c[4])          # left


def _hexa_bevel(out, c, b):
    """Each face inset by b, a strip along each edge (its two faces' normals), a triangle at each corner (its three
    faces' normal): shipmesh.c's hexa_bevel."""
    face = ((0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (3, 2, 6, 7), (1, 5, 6, 2), (0, 3, 7, 4))
    mid = scale(tuple(sum(c[i][k] for i in range(8)) for k in range(3)), 1.0 / 8)
    inset, fn = [], []
    for f in range(6):
        fc = scale(tuple(sum(c[face[f][i]][k] for i in range(4)) for k in range(3)), 0.25)
        n = unit(cross(sub(c[face[f][1]], c[face[f][0]]), sub(c[face[f][2]], c[face[f][0]])))
        if dot(sub(fc, mid), n) < 0:
            n = scale(n, -1)
        fn.append(n)
        row = []
        for i in range(4):
            p, a, q = c[face[f][i]], c[face[f][(i + 3) % 4]], c[face[f][(i + 1) % 4]]
            da, dq = unit(sub(a, p)), unit(sub(q, p))
            row.append(add(p, scale(add(da, dq), b)))
        inset.append(row)
        _tri(out, row[0], row[1], row[2], (n, n, n))
        _tri(out, row[0], row[2], row[3], (n, n, n))
    for f in range(6):
        for e in range(4):
            a, q = face[f][e], face[f][(e + 1) % 4]
            g, ga, gq = f + 1, -1, -1
            while g < 6:
                ga = face[g].index(a) if a in face[g] else -1
                gq = face[g].index(q) if q in face[g] else -1
                if ga >= 0 and gq >= 0:
                    break
                g += 1
            if g >= 6:
                continue
            _tri(out, inset[f][e], inset[g][gq], inset[f][(e + 1) % 4], (fn[f], fn[g], fn[f]))
            _tri(out, inset[f][e], inset[g][ga], inset[g][gq], (fn[f], fn[g], fn[g]))
    for i in range(8):
        fs = [(f, face[f].index(i)) for f in range(6) if i in face[f]][:3]
        if len(fs) < 3:
            continue
        cn = unit(add(add(fn[fs[0][0]], fn[fs[1][0]]), fn[fs[2][0]]))
        _tri(out, inset[fs[0][0]][fs[0][1]], inset[fs[1][0]][fs[1][1]], inset[fs[2][0]][fs[2][1]], (cn, cn, cn))


def box(size, bevel=0.0, front=(1.0, 1.0)):
    """A box (front: the +z face's width and height as fractions: a wedge narrows to (0.25, 0.35)); bevel: its
    edges' bevel in metres ('auto': 0.22 of its smallest half size, at most 0.6, none under 0.04)."""
    hx, hy, hz = size[0] / 2, size[1] / 2, size[2] / 2
    fx, fy = hx * front[0], hy * front[1]
    c = ((-hx, -hy, -hz), (hx, -hy, -hz), (hx, hy, -hz), (-hx, hy, -hz),
         (-fx, -fy, hz), (fx, -fy, hz), (fx, fy, hz), (-fx, fy, hz))
    if bevel == "auto":
        mn = min(hx, hy, hz)
        bevel = min(mn * 0.22, 0.6) if mn > 0.04 else 0.0
    out = []
    if bevel and bevel > 0:
        _hexa_bevel(out, c, bevel)
    else:
        _hexa(out, c)
    return convex(out)


def fin(size):
    """A triangle standing on its base along z, its peak up at the back (-z), size[0] thick."""
    hx, hy, hz = size[0] / 2, size[1] / 2, size[2] / 2
    a0, a1, a2 = (-hx, -hy, hz), (-hx, -hy, -hz), (-hx, hy, -hz)
    b0, b1, b2 = (hx, -hy, hz), (hx, -hy, -hz), (hx, hy, -hz)
    out = []
    _tri(out, a0, a1, a2)
    _tri(out, b0, b2, b1)
    _quad(out, a0, a2, b2, b0)
    _quad(out, a1, b1, b2, a2)
    # judged from the solid's centroid: the slanted face passes through the box's centre, where "away from the
    # middle" is a coin toss (shipmesh.c's float32 rounding called it, right more often than not)
    return convex(out, (0.0, -hy / 3, -hz / 3))


def cyl(size, sides=6, smooth=False, top=1.0):
    """A barrel along z (size[0] and size[1] its ellipse's widths, size[2] its length); smooth: its sides' corner
    normals round; top: the front (+z) end's size as a fraction (a cone at 0)."""
    hx, hy, hz = size[0] / 2, size[1] / 2, size[2] / 2
    ring, rn = [[], []], []
    for k in range(sides):
        a = k * 6.2831853 / sides
        ca, sa = math.cos(a), math.sin(a)
        ring[0].append((ca * hx, sa * hy, -hz))
        ring[1].append((ca * hx * top, sa * hy * top, hz))
        n = unit((ca / max(hx, 1e-6), sa / max(hy, 1e-6), 0.0))
        if top != 1.0:                          # a cone's sides lean: their normals tilt toward the narrow end
            slope = (1.0 - top) * max(hx, hy) / max(2 * hz, 1e-6)
            n = unit((n[0], n[1], slope))
        rn.append(n)
    out = []
    for k in range(sides):
        k2 = (k + 1) % sides
        if smooth:
            _tri(out, ring[0][k], ring[0][k2], ring[1][k2], (rn[k], rn[k2], rn[k2]))
            _tri(out, ring[0][k], ring[1][k2], ring[1][k], (rn[k], rn[k2], rn[k]))
        else:
            _quad(out, ring[0][k], ring[0][k2], ring[1][k2], ring[1][k])
    for k in range(1, sides - 1):
        _tri(out, ring[0][0], ring[0][k + 1], ring[0][k])
        if top > 0:
            _tri(out, ring[1][0], ring[1][k], ring[1][k + 1])
    return convex(out)


# ---- more shapes --------------------------------------------------------------------------------------------------

def ellipsoid(size, segments=8, smooth=True):
    hx, hy, hz = size[0] / 2, size[1] / 2, size[2] / 2
    rings = max(2, segments // 2)
    pts, nrm = [], []
    for r in range(rings + 1):
        th = math.pi * r / rings - math.pi / 2
        row, nrow = [], []
        for s in range(segments):
            ph = 2 * math.pi * s / segments
            d = (math.cos(th) * math.cos(ph), math.sin(th), math.cos(th) * math.sin(ph))
            row.append((d[0] * hx, d[1] * hy, d[2] * hz))
            nrow.append(unit((d[0] / max(hx, 1e-6), d[1] / max(hy, 1e-6), d[2] / max(hz, 1e-6))))
        pts.append(row)
        nrm.append(nrow)
    out = []
    for r in range(rings):
        for s in range(segments):
            s2 = (s + 1) % segments
            a, b, c, d = pts[r][s], pts[r][s2], pts[r + 1][s2], pts[r + 1][s]
            na, nb, nc, nd = nrm[r][s], nrm[r][s2], nrm[r + 1][s2], nrm[r + 1][s]
            _tri(out, a, b, c, (na, nb, nc) if smooth else None)
            _tri(out, a, c, d, (na, nc, nd) if smooth else None)
    return convex(out)


def _hull(points):
    """The convex hull of points (incremental; fine for the few hundred a rounded box has): its triangles."""
    pts = []
    for p in points:
        if all(dot(sub(p, q), sub(p, q)) > 1e-12 for q in pts):
            pts.append(p)
    n = len(pts)
    if n < 4:
        return []
    # a first tetrahedron
    i0, i1 = 0, max(range(n), key=lambda i: dot(sub(pts[i], pts[0]), sub(pts[i], pts[0])))
    i2 = max(range(n), key=lambda i: dot(cross(sub(pts[i1], pts[i0]), sub(pts[i], pts[i0])),
                                         cross(sub(pts[i1], pts[i0]), sub(pts[i], pts[i0]))))
    nrm = cross(sub(pts[i1], pts[i0]), sub(pts[i2], pts[i0]))
    i3 = max(range(n), key=lambda i: abs(dot(nrm, sub(pts[i], pts[i0]))))
    cen = scale(add(add(pts[i0], pts[i1]), add(pts[i2], pts[i3])), 0.25)
    faces = []

    def addf(a, b, c):
        fn = cross(sub(pts[b], pts[a]), sub(pts[c], pts[a]))
        if dot(fn, sub(pts[a], cen)) < 0:
            b, c = c, b
        faces.append((a, b, c))

    for f in ((i0, i1, i2), (i0, i1, i3), (i0, i2, i3), (i1, i2, i3)):
        addf(*f)
    for i in range(n):
        if i in (i0, i1, i2, i3):
            continue
        p = pts[i]
        vis = [f for f in faces
               if dot(cross(sub(pts[f[1]], pts[f[0]]), sub(pts[f[2]], pts[f[0]])), sub(p, pts[f[0]])) > 1e-9]
        if not vis:
            continue
        edges = {}
        for f in vis:
            for e in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
                edges[e] = edges.get(e, 0) + 1
        horizon = [e for e in edges if (e[1], e[0]) not in edges]
        faces = [f for f in faces if f not in vis]
        for a, b in horizon:
            faces.append((a, b, i))
    return [(tuple(pts[k] for k in f), None) for f in faces]


# ---- Fifth Wheel's kit -------------------------------------------------------------------------------------------
# rbox and cyl's `fw` ring are Fifth Wheel's builders (game/src/mesh.c's mb_box, mb_rbox and mb_cylinder), corner
# for corner and triangle for triangle, so its vehicles convert pixel-equal. They are made in Fifth Wheel's own
# axes (x forward, y up, z right) and turned into the models' (x right, y up, z forward) by swapping x and z, a
# mirror: each triangle's second and third corners swap with it, so that the game's loader, mirroring back,
# gets mesh.c's triangles in mesh.c's order.

def _to_model(tris):
    out = []
    for p, n in tris:
        q = tuple((c[2], c[1], c[0]) for c in p)
        m = tuple((c[2], c[1], c[0]) for c in n)
        out.append(((q[0], q[2], q[1]), (m[0], m[2], m[1])))
    return out


def _fw_quad(out, p0, p1, p2, p3):
    """mesh.c's mb_quad: four corners of their own, the face's normal (p1 - p0 by p3 - p0), triangles 0 1 2 and
    0 2 3."""
    n = cross(sub(p1, p0), sub(p3, p0))
    l = math.sqrt(dot(n, n))
    n = scale(n, 1 / l) if l > 0 else (0.0, 1.0, 0.0)
    out.append(((p0, p1, p2), (n, n, n)))
    out.append(((p0, p2, p3), (n, n, n)))


def _fw_box(sx, sy, sz, bottom):
    """mesh.c's mb_box about the middle: top, +z, -z, +x, -x (and the bottom only if asked: mb_box has none)."""
    x0, y0, z0, x1, y1, z1 = -sx / 2, -sy / 2, -sz / 2, sx / 2, sy / 2, sz / 2
    v = ((x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1), (x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1))
    out = []
    _fw_quad(out, v[7], v[6], v[5], v[4])
    _fw_quad(out, v[3], v[2], v[6], v[7])
    _fw_quad(out, v[1], v[0], v[4], v[5])
    _fw_quad(out, v[2], v[1], v[5], v[6])
    _fw_quad(out, v[0], v[3], v[7], v[4])
    if bottom:
        _fw_quad(out, v[0], v[1], v[2], v[3])
    return out


def _fw_quad_idx(out, vs, a, c, d, e):
    """mesh.c's quad_idx: four of a grid's vertices; two the same (at a pole) make the one triangle."""
    if a == c or c == d:
        tri = [(a, d, e)]
    elif d == e or e == a:
        tri = [(a, c, d)]
    else:
        tri = [(a, c, d), (a, d, e)]
    for t in tri:
        out.append((tuple(vs[i][0] for i in t), tuple(vs[i][1] for i in t)))


def rbox(size, radius=0.0, steps=1, bottom=True):
    """Fifth Wheel's rounded box (mesh.c's mb_rbox): a sphere's grid of 4(steps + 1) columns round and
    2(steps + 1) rows up, each quarter pushed out to its corner of the inner box, its normals the sphere's; the
    flat top and bottom a quad each. No rounding (steps or radius 0): mb_box, which has no bottom unless asked.
    bottom no: without the flat bottom."""
    sx, sy, sz = size[2], size[1], size[0]                  # (Fifth Wheel's axes: x forward, z right)
    k = int(steps)
    if k <= 0 or radius <= 0:
        return _to_model(_fw_box(sx, sy, sz, bool(bottom)))
    k = min(k, 4)
    r = radius
    hx, hy, hz = max(sx / 2 - r, 0.0), max(sy / 2 - r, 0.0), max(sz / 2 - r, 0.0)
    rows, cols = 2 * (k + 1), 4 * (k + 1)
    vs, grid = [], [[0] * cols for _ in range(rows)]
    h = math.pi / 2
    for t in range(rows):
        up, u = t > k, t % (k + 1)
        phi = (0.0 if up else -h) + h * u / k
        for c in range(cols):
            q, s = c // (k + 1), c % (k + 1)
            if (t == 0 or t == rows - 1) and s > 0:
                grid[t][c] = grid[t][c - s]                 # (the pole: one vertex a quarter)
                continue
            a = h * q + h * s / k
            sxs = 1.0 if q in (0, 3) else -1.0
            szs = 1.0 if q < 2 else -1.0
            n = (math.cos(phi) * math.cos(a), math.sin(phi), math.cos(phi) * math.sin(a))
            if t == 0 or t == rows - 1:
                n = (0.0, 1.0 if up else -1.0, 0.0)
            p = (sxs * hx + r * n[0], (hy if up else -hy) + r * n[1], szs * hz + r * n[2])
            grid[t][c] = len(vs)
            vs.append((p, n))
    out = []
    for t in range(rows - 1):
        for c in range(cols):
            nn = (c + 1) % cols
            _fw_quad_idx(out, vs, grid[t][c], grid[t + 1][c], grid[t + 1][nn], grid[t][nn])
    top = rows - 1
    _fw_quad_idx(out, vs, grid[top][3 * (k + 1)], grid[top][2 * (k + 1)], grid[top][k + 1], grid[top][0])
    if bottom:
        _fw_quad_idx(out, vs, grid[0][0], grid[0][k + 1], grid[0][2 * (k + 1)], grid[0][3 * (k + 1)])
    return _to_model(out)


def cyl_fw(size, axis, sides, caps="both"):
    """Fifth Wheel's barrel (mesh.c's mb_cylinder) along the models' axis (x, y or z), its ring round from
    mb_cylinder's u toward its v (Fifth Wheel's axis + 1 and + 2): the rims' sides with the ring's normals, then
    the - end's fan and the + end's, flat. Triangles as (corners, normals, which: 'side' or 'end')."""
    fw_axis = {"x": 2, "y": 1, "z": 0}[axis]
    fsize = (size[2], size[1], size[0])
    u, v = (fw_axis + 1) % 3, (fw_axis + 2) % 3
    radius, half = fsize[u] / 2, fsize[fw_axis] / 2
    n = max(3, min(24, int(sides)))
    ring = [[], []]
    for e in range(2):
        for i in range(n):
            a = 6.2831853 * i / n
            nm, p = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
            nm[u], nm[v] = math.cos(a), math.sin(a)
            p[fw_axis] = half if e else -half
            p[u], p[v] = radius * nm[u], radius * nm[v]
            ring[e].append((tuple(p), tuple(nm)))
    tris = []
    for i in range(n if half > 0 else 0):           # (no length: mb_cylinder makes no sides, its caps alone)
        j = (i + 1) % n
        a, c, d, e = ring[0][i], ring[0][j], ring[1][j], ring[1][i]
        tris.append(((a[0], c[0], d[0]), (a[1], c[1], d[1]), "side"))
        tris.append(((a[0], d[0], e[0]), (a[1], d[1], e[1]), "side"))
    which = {"both": 3, "pos": 1, "neg": 2, "none": 0}[caps]
    for e in range(2):
        if not which & (1 if e else 2):
            continue
        nm = [0.0, 0.0, 0.0]
        nm[fw_axis] = 1.0 if e else -1.0
        nm = tuple(nm)
        f = [r[0] for r in ring[e]]
        for i in range(1, n - 1):
            t = (f[0], f[i], f[i + 1]) if e else (f[0], f[i + 1], f[i])
            tris.append((t, (nm, nm, nm), "end"))
    out = []
    for p, nn, which_ in tris:
        q = tuple((c[2], c[1], c[0]) for c in p)
        m = tuple((c[2], c[1], c[0]) for c in nn)
        out.append(((q[0], q[2], q[1]), (m[0], m[2], m[1]), which_))
    return out


def loft(rings, sides=8, smooth=True, cap=True):
    """Rings along z: [(z, width, height, dx, dy)], each an ellipse; its sides' normals from the neighbours."""
    if len(rings) < 2:
        return []
    pts = []
    for z, w, hgt, dx, dy in rings:
        pts.append([(dx + math.cos(2 * math.pi * s / sides) * w / 2,
                     dy + math.sin(2 * math.pi * s / sides) * hgt / 2, z)
                    for s in range(sides)])
    nrm = []
    mid = (rings[0][0] + rings[-1][0]) / 2
    for r in range(len(rings)):
        a, b = pts[max(r - 1, 0)], pts[min(r + 1, len(rings) - 1)]
        row = []
        if rings[r][1] <= 0 and rings[r][2] <= 0:
            # A ring closed to a point (a nose, a tail, a wingtip): its corners, one place, face along the loft's
            # axis, out of its end (as Pilot Islands' and Fifth Wheel's lofts have it; around it they had none).
            out_z = -1.0 if r == 0 else 1.0 if r == len(rings) - 1 else (1.0 if rings[r][0] >= mid else -1.0)
            nrm.append([(0.0, 0.0, out_z)] * sides)
            continue
        for s in range(sides):
            along = sub(b[s], a[s])
            around = sub(pts[r][(s + 1) % sides], pts[r][(s - 1) % sides])
            n = unit(cross(around, along))
            cen = (rings[r][3], rings[r][4], rings[r][0])
            if dot(n, sub(pts[r][s], cen)) < 0:
                n = scale(n, -1)
            row.append(n)
        nrm.append(row)
    out = []
    for r in range(len(rings) - 1):
        for s in range(sides):
            s2 = (s + 1) % sides
            a, b, c, d = pts[r][s], pts[r][s2], pts[r + 1][s2], pts[r + 1][s]
            ns = (nrm[r][s], nrm[r][s2], nrm[r + 1][s2], nrm[r + 1][s])
            for p, n in (((a, b, c), (ns[0], ns[1], ns[2])), ((a, c, d), (ns[0], ns[2], ns[3]))):
                cen = (rings[r][3], rings[r][4], (rings[r][0] + rings[r + 1][0]) / 2)
                fn = face_normal(p)
                if dot(fn, sub(scale(add(add(p[0], p[1]), p[2]), 1.0 / 3), cen)) < 0:
                    p, n = (p[0], p[2], p[1]), (n[0], n[2], n[1])
                out.append((p, n if smooth else None))
    if cap:
        for r, sign in ((0, -1), (len(rings) - 1, 1)):
            if rings[r][1] <= 0 or rings[r][2] <= 0:
                continue
            for s in range(1, sides - 1):
                p = (pts[r][0], pts[r][s], pts[r][s + 1])
                if face_normal(p)[2] * sign < 0:
                    p = (p[0], p[2], p[1])
                out.append((p, None))
    return flat(out)


def wing(span, chord, thick, taper=1.0, sweep=0.0, dihedral=0.0, sides=8):
    """A wing reaching out along +x from its root at the origin: an airfoil-like section (chord along z, thickness
    along y), the tip's scaled by taper, set back by the sweep and up by the dihedral (degrees). Mirror for both."""
    back = span * math.tan(math.radians(sweep))
    up = span * math.tan(math.radians(dihedral))
    sec = []
    for s in range(sides):
        a = 2 * math.pi * s / sides
        z = math.cos(a) * chord / 2
        y = math.sin(a) * thick / 2 * (0.6 + 0.4 * (1 + math.cos(a)) / 2)   # fuller toward the leading edge
        sec.append((y, z))
    root = [(0.0, y, z) for y, z in sec]
    tip = [(span, up + y * taper, -back + z * taper) for y, z in sec]
    out = []
    for s in range(sides):
        s2 = (s + 1) % sides
        _quad(out, root[s], root[s2], tip[s2], tip[s])
    for s in range(1, sides - 1):
        _tri(out, root[0], root[s + 1], root[s])
        _tri(out, tip[0], tip[s], tip[s + 1])
    mid = (span / 2, up / 2, -back / 2)
    return convex(out, mid)


def lathe(profile, sides=8, smooth=True):
    """A profile [(radius, y)] turned about y; its sides' normals from the profile's slope."""
    out = []
    ring = []
    for r, y in profile:
        ring.append([(math.sin(2 * math.pi * s / sides) * r, y, math.cos(2 * math.pi * s / sides) * r)
                     for s in range(sides)])
    for i in range(len(profile) - 1):
        (r0, y0), (r1, y1) = profile[i], profile[i + 1]
        dr, dy = r1 - r0, y1 - y0
        for s in range(sides):
            s2 = (s + 1) % sides
            a, b, c, d = ring[i][s], ring[i][s2], ring[i + 1][s2], ring[i + 1][s]

            def nn(k):
                ang = 2 * math.pi * k / sides
                return unit((math.sin(ang) * dy, -dr, math.cos(ang) * dy)) if (dy or dr) else (0.0, 1.0, 0.0)
            ns = (nn(s), nn(s2), nn(s2), nn(s))
            for p, n in (((a, b, c), (ns[0], ns[1], ns[2])), ((a, c, d), (ns[0], ns[2], ns[3]))):
                fn = face_normal(p)
                if dot(fn, n[0]) < 0:
                    p, n = (p[0], p[2], p[1]), (n[0], n[2], n[1])
                out.append((p, n if smooth else None))
    for i, sign in ((0, -1), (len(profile) - 1, 1)):
        if profile[i][0] <= 0:
            continue
        for s in range(1, sides - 1):
            p = (ring[i][0], ring[i][s], ring[i][s + 1])
            if face_normal(p)[1] * sign < 0:
                p = (p[0], p[2], p[1])
            out.append((p, None))
    return flat(out)


def _ear_clip(poly):
    """A simple polygon's triangles (index triples), counter-clockwise."""
    idx = list(range(len(poly)))
    area = sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1]
               for i in range(len(poly)))
    if area < 0:
        idx.reverse()
    tris, guard = [], 0
    while len(idx) > 3 and guard < 10000:
        guard += 1
        for k in range(len(idx)):
            a, b, c = idx[k - 1], idx[k], idx[(k + 1) % len(idx)]
            pa, pb, pc = poly[a], poly[b], poly[c]
            cr = (pb[0] - pa[0]) * (pc[1] - pa[1]) - (pb[1] - pa[1]) * (pc[0] - pa[0])
            if cr <= 0:
                continue

            def inside(p):
                d1 = (p[0] - pb[0]) * (pa[1] - pb[1]) - (pa[0] - pb[0]) * (p[1] - pb[1])
                d2 = (p[0] - pc[0]) * (pb[1] - pc[1]) - (pb[0] - pc[0]) * (p[1] - pc[1])
                d3 = (p[0] - pa[0]) * (pc[1] - pa[1]) - (pc[0] - pa[0]) * (p[1] - pa[1])
                return (d1 < 0 or d2 < 0 or d3 < 0) is False or (d1 > 0 and d2 > 0 and d3 > 0)
            if any(inside(poly[j]) for j in idx if j not in (a, b, c)):
                continue
            tris.append((a, b, c))
            idx.pop(k)
            break
        else:
            break
    if len(idx) == 3:
        tris.append(tuple(idx))
    return tris


def extrude(poly, depth):
    """A polygon [(x, y)] in the xy plane, extruded along z (depth, centred); flat faces."""
    hz = depth / 2
    out = []
    for a, b, c in _ear_clip(poly):
        out.append((((poly[a][0], poly[a][1], hz), (poly[b][0], poly[b][1], hz), (poly[c][0], poly[c][1], hz)), None))
        out.append((((poly[a][0], poly[a][1], -hz), (poly[c][0], poly[c][1], -hz), (poly[b][0], poly[b][1], -hz)),
                    None))
    area = sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1]
               for i in range(len(poly)))
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        q = ((a[0], a[1], -hz), (b[0], b[1], -hz), (b[0], b[1], hz), (a[0], a[1], hz))
        if area < 0:
            q = (q[1], q[0], q[3], q[2])
        _quad(out, *q)
    return flat(out)
