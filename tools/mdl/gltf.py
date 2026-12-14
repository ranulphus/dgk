"""gltf.py - a model as glTF 2.0: one .gltf file (JSON) with its binary buffer inside as a base64 data URI, for
looking at a model in any viewer or taking it into Blender.

The frames: ours is x the model's right, y up, z forward; glTF's is right-handed, +Y up, +Z the model's front and
+X the model's LEFT. So every position, normal, direction and translation has its x negated, every rotation R
becomes M R M (M = diag(-1, 1, 1)), and every triangle's winding is flipped (a mirror turns counter-clockwise into
clockwise).

What becomes what:
  levels     a scene a level that differs from the one before it, the highest first (scene 0, the default); each
             scene its own copy of the node tree, the nodes of all but scene 0 named <node>_lod<level>
  nodes      a glTF node each (translation the pivot, rotation the rest rotation), its level's triangles a mesh
             (shared between scenes when equal), a primitive a material; hidden, hints and far in its extras
  materials  a glTF material each: baseColorFactor (rgb as linear, alpha), metallic 1 for metal, roughness 0.7,
             emissive for glow, BLEND below alpha 255, doubleSided for two_sided, KHR_materials_unlit for unlit
  points     empty child nodes pt_<name> at their places, their +Z along the point's direction
  clips      an animation a clip and scene (<clip>, <clip>_lod<level>): a channel a track, LINEAR, sampled at the
             keys and at 0 and the clip's length (a looping clip's last sample its first again); a joint's angles
             as rotations (the rest rotation, then yaw . pitch . roll), the root's offset as node 0's translation.
             In-between samples where LINEAR (slerp) would stray from the game's blend of angles: enough that no
             step turns more than 60 degrees about an axis, and in a smooth clip (eased) 4 or more a gap, at most
             15 degrees a step (8 for the root's offset), to follow the easing within about 2 degrees.
Textures aren't exported (the uvs are, as TEXCOORD_0).
"""
import base64
import json
import math
import struct

from .model import (LEVELS, LEVEL_NAMES, F_PAINT, F_GLOW, F_METAL, F_UNLIT, F_TWO_SIDED, HINT_SPIN, HINT_STEER,
                    HINT_SCALE, mul3, rot_ypr, sample_track, add, sub, cross, dot, unit)

M = (-1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)

FLOAT, UNSIGNED_SHORT, UNSIGNED_INT = 5126, 5123, 5125
ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER = 34962, 34963
TRIANGLES = 4
WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
MAX_TURN = 60.0                     # degrees an axis may turn between two samples of an animation
SMOOTH_TURN = 15.0                  # ... in an eased (smooth) clip, where LINEAR stands in for the easing curve


# ---- frames and rotations ------------------------------------------------------------------------------------------

def vec(v):
    """A position, normal or direction into glTF's frame (+ 0.0: no -0.0 in the file)."""
    return (-v[0] + 0.0, v[1] + 0.0, v[2] + 0.0)


def rot(r):
    """A rotation (row-major 3x3) into glTF's frame: M R M."""
    return mul3(M, mul3(r, M))


def quat(m):
    """A proper rotation (row-major 3x3, v' = m v) as a unit quaternion (x, y, z, w), w >= 0."""
    m00, m01, m02, m10, m11, m12, m20, m21, m22 = m
    tr = m00 + m11 + m22
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        q = ((m21 - m12) / s, (m02 - m20) / s, (m10 - m01) / s, 0.25 * s)
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(1.0 + m00 - m11 - m22) * 2
        q = (0.25 * s, (m01 + m10) / s, (m02 + m20) / s, (m21 - m12) / s)
    elif m11 > m22:
        s = math.sqrt(1.0 + m11 - m00 - m22) * 2
        q = ((m01 + m10) / s, 0.25 * s, (m12 + m21) / s, (m02 - m20) / s)
    else:
        s = math.sqrt(1.0 + m22 - m00 - m11) * 2
        q = ((m02 + m20) / s, (m12 + m21) / s, 0.25 * s, (m10 - m01) / s)
    n = math.sqrt(sum(c * c for c in q))
    q = tuple(c / n for c in q)
    return tuple((c if q[3] >= 0 else -c) + 0.0 for c in q)


def quat_toward(d):
    """The shortest turn taking +Z to the direction d (glTF's frame)."""
    d = unit(d)
    if d[2] < -1 + 1e-9:
        return (0.0, 1.0, 0.0, 0.0)
    q = (-d[1], d[0], 0.0, 1.0 + d[2])            # (cross(+Z, d), 1 + dot(+Z, d)), then made unit
    n = math.sqrt(sum(c * c for c in q))
    return tuple(c / n + 0.0 for c in q)


def is_ident(q, eps=1e-9):
    return abs(q[0]) < eps and abs(q[1]) < eps and abs(q[2]) < eps


def f32(x):
    return struct.unpack("<f", struct.pack("<f", x))[0]


def linear(c):
    """An 8-bit sRGB channel as a linear factor 0..1 (glTF's colour factors are linear)."""
    c /= 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


# ---- the document and its buffer ---------------------------------------------------------------------------------

class Doc:
    """The glTF JSON being built and its one binary buffer (every piece 4-byte aligned)."""

    def __init__(self):
        self.j = {"asset": {"version": "2.0", "generator": "dgk tools/mdl"}, "scene": 0, "scenes": [], "nodes": [],
                  "meshes": [], "materials": [], "accessors": [], "bufferViews": [], "buffers": []}
        self.bin = bytearray()

    def add(self, key, item):
        self.j[key].append(item)
        return len(self.j[key]) - 1

    def accessor(self, kind, values, ctype=FLOAT, target=None, minmax=False):
        """values as tuples (or numbers for SCALAR) packed into a bufferView of their own; the accessor's index."""
        width = WIDTH[kind]
        flat = [c for v in values for c in v] if width > 1 else list(values)
        code = {FLOAT: "f", UNSIGNED_SHORT: "H", UNSIGNED_INT: "I"}[ctype]
        data = struct.pack("<%d%s" % (len(flat), code), *flat)
        self.bin += b"\0" * (-len(self.bin) % 4)
        view = {"buffer": 0, "byteOffset": len(self.bin), "byteLength": len(data)}
        if target:
            view["target"] = target
        self.bin += data
        acc = {"bufferView": self.add("bufferViews", view), "componentType": ctype, "count": len(values),
               "type": kind}
        if minmax:
            cols = [flat[k::width] for k in range(width)]
            if ctype == FLOAT:
                cols = [[f32(c) for c in col] for col in cols]
            acc["min"] = [min(col) for col in cols]
            acc["max"] = [max(col) for col in cols]
        return self.add("accessors", acc)

    def text(self):
        self.bin += b"\0" * (-len(self.bin) % 4)
        self.j["buffers"] = [{"byteLength": len(self.bin),
                              "uri": "data:application/octet-stream;base64," +
                                     base64.b64encode(bytes(self.bin)).decode("ascii")}]
        for key in ("meshes", "materials", "accessors", "bufferViews"):
            if not self.j[key]:
                del self.j[key]                          # (empty arrays aren't allowed)
        if not self.j.get("animations", True):
            del self.j["animations"]
        return json.dumps(self.j, indent=1, separators=(",", ": ")) + "\n"


# ---- the pieces ----------------------------------------------------------------------------------------------------

def material(m):
    out = {"name": m.name, "pbrMetallicRoughness": {
        "baseColorFactor": [round(linear(c), 6) for c in m.rgb] + [round(m.alpha / 255.0, 6)],
        "metallicFactor": 1.0 if m.flags & F_METAL else 0.0, "roughnessFactor": 0.7}}
    if m.flags & F_GLOW:
        out["emissiveFactor"] = [round(linear(c), 6) for c in m.rgb]
    if m.alpha < 255:
        out["alphaMode"] = "BLEND"
    if m.flags & F_TWO_SIDED:
        out["doubleSided"] = True
    if m.flags & F_UNLIT:
        out["extensions"] = {"KHR_materials_unlit": {}}
    extras = {"flags": m.flags}
    if m.flags & F_PAINT:
        extras["paint"] = m.paint
    if m.glow:
        extras["glow"] = m.glow
    if m.texture:
        extras["texture"] = m.texture
    out["extras"] = extras
    return out


def mesh(doc, name, tris):
    """A level's triangles (one node's) as a mesh: vertices shared when equal, a primitive a material (in the
    order the materials first appear), windings flipped."""
    verts, index_of, prims = [], {}, {}
    for t in tris:
        fn = unit(cross(sub(t.p[1], t.p[0]), sub(t.p[2], t.p[0])))
        idx = prims.setdefault(t.mat, [])
        for k in (0, 2, 1):                               # the winding flipped
            n = unit(t.n[k])
            if dot(n, n) < 0.5:
                n = fn
            v = (tuple(f32(c) for c in vec(t.p[k])), tuple(f32(c) for c in vec(n)),
                 tuple(f32(c) for c in t.uv[k]))
            if v not in index_of:
                index_of[v] = len(verts)
                verts.append(v)
            idx.append(index_of[v])
    attrs = {"POSITION": doc.accessor("VEC3", [v[0] for v in verts], target=ARRAY_BUFFER, minmax=True),
             "NORMAL": doc.accessor("VEC3", [v[1] for v in verts], target=ARRAY_BUFFER),
             "TEXCOORD_0": doc.accessor("VEC2", [v[2] for v in verts], target=ARRAY_BUFFER)}
    ctype = UNSIGNED_SHORT if len(verts) <= 65535 else UNSIGNED_INT
    out = []
    for mat, idx in prims.items():
        out.append({"attributes": dict(attrs), "mode": TRIANGLES, "material": mat,
                    "indices": doc.accessor("SCALAR", idx, ctype, ELEMENT_ARRAY_BUFFER)})
    return doc.add("meshes", {"name": name, "primitives": out})


def level_groups(model):
    """The levels that differ from the one before: [[a level and those after it equal to it]], highest first."""
    groups, prev = [], None
    for lv in range(LEVELS):
        key = tuple(tuple((t.p, t.n, t.uv, t.mat) for t in n.levels[lv]) for n in model.nodes)
        if groups and key == prev:
            groups[-1].append(lv)
        else:
            groups.append([lv])
        prev = key
    return groups[::-1]


def node_extras(n):
    extras = {}
    if n.hidden:
        extras["hidden"] = True
    if n.hint in (HINT_SPIN, HINT_STEER, HINT_SCALE):
        extras["hint"] = {HINT_SPIN: "spin", HINT_STEER: "steer", HINT_SCALE: "scale"}[n.hint]
        extras["hint_axis"] = list(vec(n.hint_axis))
        if n.channel:
            extras["channel"] = n.channel
    if n.far_m:
        extras["far"] = n.far_m
    return extras


def node_tree(doc, model, level, suffix, meshes):
    """A copy of the model's node tree with a level's meshes; its nodes' glTF indices (in the model's order)."""
    ids = []
    for i, n in enumerate(model.nodes):
        node = {"name": n.name + suffix}
        if any(n.pivot):
            node["translation"] = list(vec(n.pivot))
        q = quat(rot(n.rot))
        if not is_ident(q):
            node["rotation"] = list(q)
        tris = n.levels[level]
        if tris:
            key = tuple((t.p, t.n, t.uv, t.mat) for t in tris)
            if key not in meshes:
                meshes[key] = mesh(doc, "%s_%s" % (n.name, LEVEL_NAMES[level].lower()), tris)
            node["mesh"] = meshes[key]
        extras = node_extras(n)
        if extras:
            node["extras"] = extras
        ids.append(doc.add("nodes", node))
        if n.parent >= 0:
            doc.j["nodes"][ids[n.parent]].setdefault("children", []).append(ids[-1])
    for p in model.points:
        node = {"name": "pt_%s%s" % (p.name, suffix)}
        if any(p.pos):
            node["translation"] = list(vec(p.pos))
        q = quat_toward(vec(p.dir))
        if not is_ident(q):
            node["rotation"] = list(q)
        if p.size:
            node["extras"] = {"size": p.size}
        doc.j["nodes"][ids[p.node]].setdefault("children", []).append(doc.add("nodes", node))
    return ids


def track_times(track, clip):
    """When to sample a track: its keys, 0 and the clip's length, and in-betweens (see the top)."""
    times = sorted(set([0.0, clip.length] + [t for t, _ in track.keys]))
    out = []
    for a, b in zip(times, times[1:]):
        va = sample_track(track, a, clip.length, clip.loop, clip.smooth)
        vb = sample_track(track, b - 1e-9 * clip.length, clip.length, clip.loop, clip.smooth) \
            if b >= clip.length and clip.loop else sample_track(track, b, clip.length, clip.loop, clip.smooth)
        delta = max(abs(vb[k] - va[k]) for k in range(3))
        if track.node < 0:
            steps = 8 if clip.smooth else 1                 # (eased: within about 1% of the offset)
        else:
            steps = max(1, int(math.ceil(delta / MAX_TURN - 1e-9)))
            if clip.smooth:
                steps = max(steps, 4, int(math.ceil(delta / SMOOTH_TURN - 1e-9)))
        out.extend(a + (b - a) * k / steps for k in range(steps))
    out.append(times[-1])
    # strictly increasing once rounded to float32 (as glTF needs)
    return [t for i, t in enumerate(out) if i == 0 or f32(t) > f32(out[i - 1])]


def animation(doc, model, clip, ids, name, cache):
    """A clip as an animation of one scene's nodes (ids); samplers' data shared between scenes (cache)."""
    samplers, channels = [], []
    for tr in clip.tracks:
        if tr.node not in cache:
            times = track_times(tr, clip)
            # sampling a looping clip at its length gives its start again, as the instruction for the last key
            vals = [sample_track(tr, t, clip.length, clip.loop, clip.smooth) for t in times]
            if tr.node < 0:
                pivot = model.nodes[0].pivot
                out = [vec(add(pivot, v)) for v in vals]
                kind = "VEC3"
            else:
                rest = model.nodes[tr.node].rot
                out, prev = [], None
                for v in vals:
                    q = quat(rot(mul3(rest, rot_ypr(*v))))
                    if prev is not None and sum(a * b for a, b in zip(q, prev)) < 0:
                        q = tuple(-c for c in q)                # the same turn, the short way from the last
                    out.append(q)
                    prev = q
                kind = "VEC4"
            cache[tr.node] = (doc.accessor("SCALAR", [f32(t) for t in times], minmax=True),
                              doc.accessor(kind, out))
        inp, outp = cache[tr.node]
        samplers.append({"input": inp, "output": outp, "interpolation": "LINEAR"})
        target = {"node": ids[max(tr.node, 0)], "path": "translation" if tr.node < 0 else "rotation"}
        channels.append({"sampler": len(samplers) - 1, "target": target})
    return {"name": name, "samplers": samplers, "channels": channels}


def export(model, path):
    """The model as path (a .gltf)."""
    doc = Doc()
    doc.j["materials"] = [material(m) for m in model.materials]
    if any(m.flags & F_UNLIT for m in model.materials):
        doc.j["extensionsUsed"] = ["KHR_materials_unlit"]
    meshes, trees = {}, []
    for k, group in enumerate(level_groups(model)):
        level = group[0]
        suffix = "" if k == 0 else "_lod%d" % level
        ids = node_tree(doc, model, level, suffix, meshes)
        trees.append((suffix, ids))
        doc.add("scenes", {"name": "%s %s" % (model.name, " = ".join(LEVEL_NAMES[lv] for lv in group)),
                           "nodes": [ids[0]], "extras": {"levels": group}})
    if model.clips:
        doc.j["animations"] = []
        for clip in model.clips:
            if not clip.tracks:
                continue
            cache = {}
            for suffix, ids in trees:
                doc.j["animations"].append(animation(doc, model, clip, ids, clip.name + suffix, cache))
    with open(path, "w") as f:
        f.write(doc.text())
