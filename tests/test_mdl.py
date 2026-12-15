#!/usr/bin/env python3
"""test_mdl.py - tools/mdl's own checks (make test): the text format's statements and errors, packs' bytes the same
twice, clips, levels, mirrors; and every example in docs/models.md builds (the specification never drifts)."""
import math
import os
import re
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
from mdl import lang, pack  # noqa: E402
from mdl.model import ModelError, pose_world, clip_angles, world_tris  # noqa: E402

MATS = "material m rgb 200 200 200\nmaterial g rgb 255 200 100 glow thrust\n"


def build_text(text, name="t.mdl"):
    d = tempfile.mkdtemp()
    path = os.path.join(d, name)
    with open(path, "w") as f:
        f.write(text)
    return lang.build([path])


class Errors(unittest.TestCase):
    def fails(self, text, *words):
        with self.assertRaises(ModelError) as e:
            build_text(MATS + text)
        msg = str(e.exception)
        self.assertRegex(msg, r"t\.mdl:\d+: ", "an error names the file and line: " + msg)
        for w in words:
            self.assertIn(w, msg)
        return msg

    def test_unknown_statement(self):
        self.fails("model a\nblob at 0 0 0\n", "unknown statement `blob`")

    def test_unknown_parameter(self):
        self.fails("model a\nbox at 0 0 0 size 1 1 1 mat m colour red\n", "takes no `colour`", "size")

    def test_material_needed(self):
        self.fails("model a\nbox at 0 0 0 size 1 1 1\n", "needs `mat NAME`")
        self.fails("model a\nbox at 0 0 0 size 1 1 1 mat nope\n", "no material `nope`")

    def test_block_unclosed(self):
        self.fails("model a\nnode n\nbox at 0 0 0 size 1 1 1 mat m\n", "never closed")

    def test_side_outside_mirror(self):
        self.fails("model a\nnode w_{side} at 1 0 0\nbox at 0 0 0 size 1 1 1 mat m\nend\n", "outside a `mirror`")

    def test_side_on_plane(self):
        self.fails("model a\nmirror x\nnode w_{side} at 0 0 0\nbox at 0 0 0 size 1 1 1 mat m\nend\nend\n",
                   "mirror's plane")

    def test_budget(self):
        self.fails("model a\nbudget 10\nbox at 0 0 0 size 1 1 1 mat m\n", "over its budget", "Low 12 of 10")

    def test_expression(self):
        self.fails("model a\nbox at 0 0 0 size 1 nope 1 mat m\n", "no variable `nope`")

    def test_reserved_node_name(self):
        self.fails("model a\nnode mesh\nbox at 0 0 0 size 1 1 1 mat m\nend\n", "can't be named `mesh`")

    def test_materials_stay_with_their_file(self):
        d = tempfile.mkdtemp()
        for name, rgb in (("a", "255 0 0"), ("b", "0 0 255")):
            with open(os.path.join(d, name + ".mdl"), "w") as f:
                f.write("material hull rgb %s\nmodel %s\nbox at 0 0 0 size 1 1 1 mat hull\n" % (rgb, name))
        a, b = lang.build([os.path.join(d, "a.mdl"), os.path.join(d, "b.mdl")])
        self.assertEqual((a.materials[0].rgb, b.materials[0].rgb), ((255, 0, 0), (0, 0, 255)))

    def test_negative_size(self):
        self.fails("model a\nbox at 0 0 0 size 1 -1 1 mat m\n", "size must be positive")


class Statements(unittest.TestCase):
    def test_variables_and_levels(self):
        m = build_text(MATS + "let s = 2\nmodel a\ncyl at 0 0 0 size s s*2 1 sides 6,10 smooth no,yes mat m\n")[0]
        self.assertEqual([m.tris(i) for i in range(4)], [6 * 2 + 4 * 2, 10 * 2 + 8 * 2, 36, 36])
        lo, hi = m.box[0], m.box[1]
        self.assertAlmostEqual(hi[0] - lo[0], 2.0, 5)       # (a vertex at 0 degrees: the full width in x)

    def test_levels_parameter(self):
        m = build_text(MATS + "model a\nbox at 0 0 0 size 1 1 1 mat m levels low\n"
                       "box at 0 0 0 size 2 2 2 mat m levels high,ultra\n")[0]
        self.assertEqual([m.tris(i) for i in range(4)], [12, 0, 12, 12])

    def test_mirror_sides_and_nested_nodes(self):
        m = build_text(MATS + "model a\nmirror x\nnode leg_{side} at 0.2 0 0\nbox at 0 -0.5 0 size 0.1 1 0.1 mat m\n"
                       "node foot_{side} at 0 -1 0\nbox at 0 0 0.1 size 0.1 0.1 0.3 mat m\nend\nend\nend\n")[0]
        names = [n.name for n in m.nodes]
        for n in ("leg_r", "leg_l", "foot_r", "foot_l"):
            self.assertIn(n, names)
        pose = pose_world(m)
        self.assertLess(pose[names.index("foot_l")][1][0], 0)
        self.assertGreater(pose[names.index("foot_r")][1][0], 0)
        self.assertEqual(m.warnings, [])

    def test_mirror_warns_on_plane(self):
        m = build_text(MATS + "model a\nmirror x\nbox at 0 0 0 size 1 1 1 mat m\nend\n")[0]
        self.assertTrue(any("drawn twice" in w for w in m.warnings))

    def test_repeat(self):
        m = build_text(MATS + "model a\nrepeat 4 yaw 90\nbox at 5 0 0 size 1 1 1 mat m\nend\n")[0]
        self.assertEqual(m.tris(0), 48)
        lo, hi = m.box[0], m.box[1]           # four boxes round the y axis, 5 m out: 11 m across both ways
        self.assertAlmostEqual(hi[0] - lo[0], 11.0, 5)
        self.assertAlmostEqual(hi[2] - lo[2], 11.0, 5)

    def test_wound_outward(self):
        from mdl.model import sub, cross, dot
        for m in lang.build([os.path.join(HERE, "models", "test.mdl")]):
            for lv in range(4):
                for p, n, _, _ in world_tris(m, lv):
                    fn = cross(sub(p[1], p[0]), sub(p[2], p[0]))
                    self.assertGreater(dot(fn, n[0]), 0, "%s level %d: a triangle wound inward" % (m.name, lv))

    def test_symmetric_clip(self):
        m = [x for x in lang.build([os.path.join(HERE, "models", "test.mdl")]) if x.name == "walker"][0]
        clip = m.clips[0]
        ang, root = clip_angles(m, clip, 0.0)
        tl, tr = m.node_index("thigh_l"), m.node_index("thigh_r")
        self.assertAlmostEqual(ang[tl][1], 25, 5)
        self.assertAlmostEqual(ang[tr][1], -25, 5)
        ang, root = clip_angles(m, clip, 0.5)
        self.assertAlmostEqual(root[1], 0.02, 6)

    def test_wedge_and_bevel_as_echoes(self):
        # Echoes' wedge narrows to (0.25, 0.35) at its front; a bevel turns 12 triangles into 44
        m = build_text(MATS + "model a\nwedge at 0 0 0 size 4 2 8 mat m bevel 0,0,auto\n")[0]
        self.assertEqual([m.tris(i) for i in range(3)], [12, 12, 44])
        front = [q for t in m.nodes[0].levels[0] for q in t.p if q[2] > 3.9]
        self.assertAlmostEqual(max(q[0] for q in front), 0.5, 6)
        self.assertAlmostEqual(max(q[1] for q in front), 0.35, 6)

    def test_rbox_and_cyl_as_fifth_wheel(self):
        # Fifth Wheel's rbox (mesh.c's mb_rbox): unrounded, mb_box's five faces (no bottom unless asked); rounded
        # in k steps, a grid of 2(k+1) rows by 4(k+1) columns with its flat top and bottom. Its barrel (`fw yes`):
        # the ring's sides, then its ends' fans in their own material, as `caps` says.
        m = build_text(MATS + "model a\nrbox at 0 0 0 size 1 1 2 round 0.2 steps 0,1,2 bottom no,yes,no mat m\n")[0]
        self.assertEqual([m.tris(i) for i in range(3)], [10, 44, 106])     # (108 with the bottom's quad at 2)
        m = build_text(MATS + "model a\ncyl at 0 0 0 size 0.4 1 1 axis x sides 8 fw yes ends g caps pos mat m\n")[0]
        tris = m.nodes[0].levels[0]
        self.assertEqual(len(tris), 16 + 6)
        names = [m.materials[t.mat].name for t in tris]
        self.assertEqual(names.count("g"), 6, "the + end's fan in the `ends` material")
        self.assertTrue(all(q[0] > 0.19 for t, nm in zip(tris, names) if nm == "g" for q in t.p), "+x's end")
        disc = build_text(MATS + "model a\ncyl at 0 0 0 size 0 1 1 axis x sides 8 fw yes caps pos mat m\n")[0]
        self.assertEqual(disc.tris(0), 6, "a disc: its + cap's fan alone")
        for text, words in (("size 0.4 1 2 axis x sides 8 fw yes", "round"), ("size 0 1 1 axis x sides 8", "positive"),
                            ("sides 8 caps pos", "fw yes"),
                            ("size 0.4 1 1 axis x sides 8 fw yes caps top", "caps both|pos|neg|none")):
            with self.assertRaises(ModelError) as e:
                build_text(MATS + "model a\ncyl at 0 0 0 %s mat m\n" % text)
            self.assertIn(words, str(e.exception))

    def test_loft_closed_to_a_point(self):
        # a ring of no width and height (a nose, a tail): its corners face out of the loft's end, not nowhere
        m = build_text(MATS + "model a\nloft mat m sides 4 cap no\n  ring -1 0 0\n  ring 0 1 1\n  ring 1 0 0\nend\n")[0]
        ends = [(q[2], n) for t in m.nodes[0].levels[2] for q, n in zip(t.p, t.n) if abs(q[2]) > 0.99]
        self.assertTrue(ends and all(abs(n[2] - (1 if z > 0 else -1)) < 1e-9 and abs(n[0]) + abs(n[1]) < 1e-9
                                     for z, n in ends), "the tip's corners face along the axis, out")


class Outputs(unittest.TestCase):
    def test_symmetric_keys_at_both_ends(self):
        m = build_text("material m rgb 1 2 3\nmodel a\nmirror x\nnode leg_{side} at 0.2 0 0\n"
                       "box at 0 -0.5 0 size 0.1 1 0.1 mat m\nend\nend\n"
                       "clip c length 1 symmetric\nkey 0\nleg_l pitch 10\nkey 0.5\nleg_l pitch -10\n"
                       "key 1\nleg_l pitch 10\nend\n")[0]
        tr = [t for t in m.clips[0].tracks if m.nodes[t.node].name == "leg_r"][0]
        self.assertEqual([k[0] for k in tr.keys], [0.0, 0.5])
        self.assertEqual(tr.keys[0][1][1], -10)

    def test_preview_and_gltf(self):
        import json
        from mdl import preview, gltf
        models = lang.build([os.path.join(HERE, "models", "test.mdl")])
        d = tempfile.mkdtemp()
        walker = [m for m in models if m.name == "walker"][0]
        paths = preview.render(walker, d)
        self.assertTrue(any(p.endswith("walker.png") for p in paths) and any(p.endswith("walker-walk.png")
                                                                              for p in paths))
        for p in paths:
            with open(p, "rb") as f:
                self.assertEqual(f.read(8), b"\x89PNG\r\n\x1a\n")
        for look in ("echoes", "pi", "fw"):
            ld = os.path.join(d, look)
            os.makedirs(ld)
            for p in preview.render(walker, ld, size=64, look=look):
                with open(p, "rb") as f:
                    self.assertEqual(f.read(8), b"\x89PNG\r\n\x1a\n")
        with self.assertRaises(ValueError):
            preview.render(walker, d, look="nope")
        out = os.path.join(d, "walker.gltf")
        gltf.export(walker, out)
        with open(out) as f:
            g = json.load(f)
        self.assertEqual(g["asset"]["version"], "2.0")
        self.assertTrue(g["meshes"] and g["animations"])


class Imports(unittest.TestCase):
    def test_obj_and_gltf(self):
        import base64
        import json
        import struct
        from mdl import importer
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "cube.obj"), "w") as f:
            f.write("mtllib cube.mtl\nusemtl red\n" +
                    "".join("v %g %g %g\n" % (x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)) +
                    "f 1 3 4 2\nf 5 6 8 7\nf 1 2 6 5\nf 3 7 8 4\nf 1 5 7 3\nf 2 4 8 6\n")
        with open(os.path.join(d, "cube.mtl"), "w") as f:
            f.write("newmtl red\nKd 1 0 0\n")
        text, notes = importer.import_file(os.path.join(d, "cube.obj"), None, None, 1.0)
        with open(os.path.join(d, "cube.mdl"), "w") as f:
            f.write(text)
        m = lang.build([os.path.join(d, "cube.mdl")])[0]
        self.assertEqual(m.tris(0), 12)
        self.assertEqual(m.materials[0].rgb, (255, 0, 0))
        # a glTF triangle, its +x the model's left: imported, it lies at -x
        pos = struct.pack("<9f", 1, 0, 0, 1, 1, 0, 1, 0, 1)
        g = {"asset": {"version": "2.0"}, "scenes": [{"nodes": [0]}], "scene": 0,
             "nodes": [{"name": "tri", "mesh": 0}], "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
             "buffers": [{"byteLength": len(pos), "uri": "data:application/octet-stream;base64," +
                          base64.b64encode(pos).decode()}],
             "bufferViews": [{"buffer": 0, "byteLength": len(pos)}],
             "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3",
                            "min": [1, 0, 0], "max": [1, 1, 1]}]}
        with open(os.path.join(d, "tri.gltf"), "w") as f:
            json.dump(g, f)
        text, notes = importer.import_file(os.path.join(d, "tri.gltf"), "tri", None, 1.0)
        with open(os.path.join(d, "tri.mdl"), "w") as f:
            f.write(text)
        m = lang.build([os.path.join(d, "tri.mdl")])[0]
        self.assertEqual(m.tris(0), 1)
        self.assertLess(m.box[1][0], -0.99)


class Shading(unittest.TestCase):
    def test_ao_baked(self):
        models = lang.build([os.path.join(HERE, "models", "test.mdl")])
        m = [x for x in models if x.name == "shaded"][0]
        tris = m.nodes[0].levels[0]
        corners = [(c, nn, a) for t in tris if t.ao for c, nn, a in zip(t.p, t.n, t.ao)]
        # (a vertex's shading: the plate's top has corners only at its edges, so the block's sides show it)
        foot = [a for c, nn, a in corners if abs(c[1] - 0.1) < 1e-6 and abs(nn[1]) < 1e-6
                and max(abs(c[0]), abs(c[2])) <= 0.5 + 1e-6]
        top = [a for c, nn, a in corners if abs(c[1] - 1.1) < 1e-6 and nn[1] > 0.99]
        self.assertTrue(foot and top)
        self.assertLess(max(foot), min(top))            # where the block meets the plate: darker than its top
        self.assertEqual(min(top), 255)
        again = [x for x in lang.build([os.path.join(HERE, "models", "test.mdl")]) if x.name == "shaded"][0]
        self.assertEqual([t.ao for t in tris], [t.ao for t in again.nodes[0].levels[0]])

    def test_no_ao_no_section(self):
        data = pack.build_pack([m for m in lang.build([os.path.join(HERE, "models", "test.mdl")])
                                if m.name != "shaded"])
        self.assertNotIn(b"MVAO", data)
        data = pack.build_pack(lang.build([os.path.join(HERE, "models", "test.mdl")]))
        self.assertIn(b"MVAO", data)


class Look(unittest.TestCase):
    def test_crease(self):
        m = build_text("material m rgb 1 2 3\nmodel a\ncyl at 0 0 0 size 2 2 4 sides 12 smooth no crease 40 mat m\n")[0]
        side = cap = 0
        for t in m.nodes[0].levels[0]:
            for c, n in zip(t.p, t.n):
                if abs(abs(n[2]) - 1) < 1e-9:
                    cap += 1                                    # the ends: flat, hard against the sides
                else:
                    side += 1
                    r = math.hypot(c[0], c[1])
                    self.assertAlmostEqual(n[0], c[0] / r, places=6)   # the sides: smooth, round
        self.assertTrue(side and cap)

    def test_split(self):
        m = build_text("material m rgb 1 2 3\nmodel a\nsplit 0,1,2\nbox at 0 0 0 size 2 1 4 mat m\n")[0]
        self.assertEqual([m.tris(i) for i in range(4)], [12, 48, 192, 192])
        self.assertEqual(m.box[:2], ((-1.0, -0.5, -2.0), (1.0, 0.5, 2.0)))
        edges = {}                                       # (closed: every edge of the split box used twice)
        for t in m.nodes[0].levels[2]:
            for i in range(3):
                e = tuple(sorted((tuple(round(c, 9) for c in t.p[i]), tuple(round(c, 9) for c in t.p[(i + 1) % 3]))))
                edges[e] = edges.get(e, 0) + 1
        self.assertEqual(set(edges.values()), {2})
        self.assertRaises(lang.ModelError, build_text,
                          "material m rgb 1 2 3\nmodel a\nsplit 4\nbox at 0 0 0 size 1 1 1 mat m\n")

    def test_shine(self):
        m = build_text("material m rgb 1 2 3 shine 0.6\nmodel a\nbox at 0 0 0 size 1 1 1 mat m\n")[0]
        self.assertAlmostEqual(m.materials[0].glint, 0.6)


class Packs(unittest.TestCase):
    def test_same_bytes_twice(self):
        path = os.path.join(HERE, "models", "test.mdl")
        a = pack.build_pack(lang.build([path]))
        b = pack.build_pack(lang.build([path]))
        self.assertEqual(a, b)
        self.assertEqual(a[:4], b"DGKP")

    def test_c_array(self):
        data = pack.build_pack(lang.build([os.path.join(HERE, "models", "test.mdl")]))
        c = pack.c_array(data, "test_models", "test.mdl")
        self.assertIn("const uint32_t test_models_bytes = %du;" % len(data), c)


class Specification(unittest.TestCase):
    def test_examples_build(self):
        """Every ```mdl block in docs/models.md builds as written (with the materials it declares)."""
        doc = os.path.join(ROOT, "docs", "models.md")
        if not os.path.exists(doc):
            self.skipTest("no docs/models.md yet")
        with open(doc) as f:
            text = f.read()
        blocks = re.findall(r"```mdl\n(.*?)```", text, re.S)
        self.assertTrue(blocks, "docs/models.md has ```mdl examples")
        for i, b in enumerate(blocks):
            if b.lstrip().startswith("# fails"):
                with self.assertRaises(ModelError, msg="example %d should fail" % (i + 1)):
                    build_text(b, "example%d.mdl" % (i + 1))
                continue
            try:
                build_text(b, "example%d.mdl" % (i + 1))
            except ModelError as e:
                self.fail("docs/models.md example %d: %s" % (i + 1, e))


if __name__ == "__main__":
    result = unittest.main(exit=False, verbosity=0, argv=[sys.argv[0]]).result
    print("test_mdl: %d checks, %d failures" % (result.testsRun, len(result.failures) + len(result.errors)))
    sys.exit(0 if result.wasSuccessful() else 1)
