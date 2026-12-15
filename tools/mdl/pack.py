"""pack.py - models into a dgk pack (DGKP, dgk/pak.h) or a C array of one: the sections in docs/models.md.

The same models give the same bytes on any machine: every number goes to float32 once, here; everything is in
the order the text gave it; identical vertices within a mesh share one; a node's levels share identical meshes.
"""
import struct
import zlib

from .model import LEVELS, ModelError

FORMAT_MAJOR, FORMAT_MINOR = 1, 0
PAK_MAJOR, PAK_MINOR = 1, 0
GENERATOR = zlib.crc32(b"dgk tools/mdl 1.0") & 0xffffffff
NONE = 0xFFFFFFFF


def f32(x):
    return struct.unpack("<f", struct.pack("<f", x))[0]


class Strings:
    def __init__(self):
        self.data = bytearray(b"\0")
        self.at = {"": 0}

    def __call__(self, s):
        if s not in self.at:
            self.at[s] = len(self.data)
            self.data += s.encode("utf-8") + b"\0"
        return self.at[s]


def _mesh(tris, materials):
    """A level's triangles as (vertices, indices, runs): vertices (pos, nrm, uv, rgba, ao) shared when equal, runs
    of one material in the triangles' order. ao: the corner's baked shading (ao.py), or None."""
    verts, index_of, idx, runs = [], {}, [], []
    for t in tris:
        mat = materials[t.mat]
        rgba = mat.rgb + (mat.alpha,)
        if not runs or runs[-1][0] != t.mat:
            runs.append([t.mat, len(idx), 0])
        for k in range(3):
            v = (tuple(f32(c) for c in t.p[k]), tuple(f32(c) for c in t.n[k]), tuple(f32(c) for c in t.uv[k]), rgba,
                 t.ao[k] if t.ao else None)
            if v not in index_of:
                index_of[v] = len(verts)
                verts.append(v)
            idx.append(index_of[v])
        runs[-1][2] += 3
    return verts, idx, runs


def basis_check(basis):
    """A game's basis (row-major, its columns the game's directions of the models' right, up and forward, as
    dgk_models_load takes it): nine numbers, a rotation or a mirror. Raises ValueError."""
    if len(basis) != 9:
        raise ValueError("a basis is nine numbers")
    for i in range(3):
        for j in range(3):
            dot = sum(basis[k * 3 + i] * basis[k * 3 + j] for k in range(3))
            if abs(dot - (1 if i == j else 0)) > 1e-6:
                raise ValueError("the basis's columns are not at right angles, each of length 1")
    return [f32(x) for x in basis]


def _det(b):
    return (b[0] * (b[4] * b[8] - b[5] * b[7]) - b[1] * (b[3] * b[8] - b[5] * b[6]) +
            b[2] * (b[3] * b[7] - b[4] * b[6]))


def _turn(b, v):
    """b v in float32, as model.c's mat_vec sums it: exact where b is 0s and 1s and -1s."""
    return tuple(f32(b[k * 3] * v[0] + b[k * 3 + 1] * v[1] + b[k * 3 + 2] * v[2]) for k in range(3))


def build_pack(models, basis=None):
    """The pack's bytes. basis: the game's (basis_check); its vertices are made in the game's frame (MBAS, format
    1.2), so a game loading the pack with the same basis uses them where they are (dgk_models_open_mem)."""
    S = Strings()
    mdls, nods, mshs, runs, vtx, idx, mats, pnts, boxs, clps, trks, keys, texs, txd = ([] for _ in range(14))
    aos = bytearray()                       # (format 1.1) MVAO: a byte a vertex, if any model bakes shading
    nverts = 0
    for m in models:
        first_node, first_point, first_clip = len(nods), len(pnts), len(clps)
        first_mat, first_tex = len(mats), len(texs)
        for mt in m.materials:
            mats.append(struct.pack("<I4BIIIfI", S(mt.name), *(mt.rgb + (mt.alpha,)), mt.flags, mt.paint,
                                    S(mt.glow), mt.glint, S(mt.texture)))
        for n in m.nodes:
            mesh_ids, made = [], {}
            for level in range(LEVELS):
                tris = n.levels[level]
                if not tris:
                    mesh_ids.append(-1)
                    continue
                verts, ix, rn = _mesh(tris, m.materials)
                key = (tuple(verts), tuple(ix), tuple(tuple(r) for r in rn))
                if key in made:
                    mesh_ids.append(made[key])
                    continue
                if len(verts) > 65535:
                    raise ModelError(m.where, "model %s node %s: %d vertices at one level (65,535 at most)"
                                     % (m.name, n.name, len(verts)))
                mid = len(mshs)
                made[key] = mid
                mshs.append(struct.pack("<6I", nverts, len(verts), len(idx), len(ix), len(runs), len(rn)))
                for mat, first, count in rn:
                    runs.append(struct.pack("<3I", mat, first, count))
                for p, nn, uv, rgba, ao in verts:
                    if basis:
                        p, nn = _turn(basis, p), _turn(basis, nn)
                    vtx.append(struct.pack("<8f4B", *(p + nn + uv + rgba)))
                    aos.append(255 if ao is None else ao)
                if basis and _det(basis) < 0:
                    ix = [ix[t + (0, 2, 1)[c]] for t in range(0, len(ix), 3) for c in range(3)]
                idx.extend(ix)
                nverts += len(verts)
                mesh_ids.append(mid)
            first_box = len(boxs)
            for kind, c, h in n.boxes:
                boxs.append(struct.pack("<2I6f", m.nodes.index(n), kind, *(tuple(c) + tuple(h))))
            nods.append(struct.pack("<IiII3fIf3f9f4i2I", S(n.name), n.parent, 1 if n.hidden else 0, n.hint,
                                    *(tuple(n.hint_axis) + (S(n.channel), n.far_m) + tuple(n.pivot) + tuple(n.rot) +
                                      tuple(mesh_ids) + (first_box, len(n.boxes)))))
        for p in m.points:
            pnts.append(struct.pack("<2I7f", S(p.name), p.node, *(tuple(p.pos) + tuple(p.dir) + (p.size,))))
        for c in m.clips:
            first_track = len(trks)
            for tr in c.tracks:
                trks.append(struct.pack("<i2I", tr.node, len(keys), len(tr.keys)))
                for t, v in tr.keys:
                    keys.append(struct.pack("<4f", t, *v))
            clps.append(struct.pack("<If3I", S(c.name), c.length, (1 if c.loop else 0) | (2 if c.smooth else 0),
                                    first_track, len(c.tracks)))
        for t in m.textures:
            texs.append(struct.pack("<5I", S(t.name), t.w, t.h, sum(len(x) for x in txd), len(t.rgba)))
            txd.append(t.rgba)
        lo, hi, cen, rad = m.box
        budget = tuple(m.budget) if m.budget else (0, 0, 0, 0)
        mdls.append(struct.pack("<11I4I10f", S(m.name), first_node, len(m.nodes), first_point, len(m.points),
                                first_clip, len(m.clips), first_mat, len(m.materials), first_tex, len(m.textures),
                                *(budget + tuple(lo) + tuple(hi) + tuple(cen) + (rad,))))
    idx_bytes = struct.pack("<%dH" % len(idx), *idx)
    if len(idx_bytes) % 4:
        idx_bytes += b"\0\0"
    baked = any(a != 255 for a in aos)
    minor = 2 if basis else 1 if baked else FORMAT_MINOR
    sections = [
        (b"MDLS", struct.pack("<4I", FORMAT_MAJOR, minor, len(models), 0) + b"".join(mdls)),
        (b"MNOD", b"".join(nods)), (b"MMSH", b"".join(mshs)), (b"MRUN", b"".join(runs)),
        (b"MVTX", b"".join(vtx)), (b"MIDX", idx_bytes), (b"MMAT", b"".join(mats)), (b"MPNT", b"".join(pnts)),
        (b"MSHD", b"".join(boxs)), (b"MCLP", b"".join(clps)), (b"MTRK", b"".join(trks)), (b"MKEY", b"".join(keys)),
        (b"MTEX", b"".join(texs)), (b"MTXD", b"".join(txd)), (b"MSTR", bytes(S.data)),
    ] + ([(b"MVAO", bytes(aos))] if baked else []) + ([(b"MBAS", struct.pack("<9f", *basis))] if basis else [])
    return pak(sections)


def pak(sections, seed=0):
    """dgk/pak.h's layout: a 32-byte header, sections 16-byte aligned, then the table (fourcc, offset, size, CRC)."""
    body, table, off = bytearray(32), bytearray(), 32
    for fourcc, data in sections:
        pad = (-len(body)) % 16
        body += b"\0" * pad
        off = len(body)
        body += data
        table += fourcc + struct.pack("<3I", off, len(data), zlib.crc32(data) & 0xffffffff)
    body += b"\0" * ((-len(body)) % 16)
    table_off = len(body)
    body += table
    struct.pack_into("<4sHHIIIIII", body, 0, b"DGKP", PAK_MAJOR, PAK_MINOR, len(sections), table_off, len(body),
                     zlib.crc32(bytes(table)) & 0xffffffff, seed, GENERATOR)
    return bytes(body)


def c_array(data, symbol, source):
    """A pack as C: `const uint32_t SYMBOL[]` (4-byte aligned words, little-endian) and `SYMBOL_bytes`."""
    if len(data) % 4:
        data += b"\0" * (4 - len(data) % 4)
    words = struct.unpack("<%dI" % (len(data) // 4), data)
    lines = ["/* %s - models from %s, made by dgk's tools/mdl: do not edit. */" % (symbol, source),
             "#include <stdint.h>", "",
             "const uint32_t %s_bytes = %du;" % (symbol, len(data)),
             "const uint32_t %s[%d] = {" % (symbol, len(words))]
    for i in range(0, len(words), 8):
        lines.append("    " + " ".join("0x%08xu," % w for w in words[i:i + 8]))
    lines += ["};", ""]
    return "\n".join(lines)
