#!/usr/bin/env python3
"""mdl.py - dgk's models (docs/models.md): the text format built into packs, checked, previewed; others imported.

  mdl.py build FILE.mdl... [-o OUT.PAK] [--c OUT.c --symbol NAME] [--basis B] [--preview DIR] [--gltf DIR] [-q]
                                           --basis B: the game's basis (nine numbers, as dgk_models_load takes
                                           it): the vertices made in the game's frame (dgk_models_open_mem)
  mdl.py check FILE.mdl...                  the report only (budgets, sizes, warnings)
  mdl.py preview FILE.mdl... --out DIR [--look echoes|pi|fw]   pictures: each model from four sides at each level,
                                           its clips' frames; --look: lit as that game lights it
  mdl.py import FILE.gltf|.glb|.obj -o OUT.mdl [--name NAME] [--budget L,M,H,U] [--scale S]

Errors name the file and line; the exit status is 1 then. Python 3, its standard library only.
"""
import os
import sys

sys.dont_write_bytecode = True          # (games run this from dgk's checkout: nothing written into it)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mdl.model import ModelError, LEVELS, LEVEL_NAMES  # noqa: E402
from mdl import lang, pack  # noqa: E402


def report(models, out=sys.stdout):
    for m in models:
        lo, hi, _, rad = m.box
        size = "%.2f x %.2f x %.2f m" % (hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2])
        tris = []
        for i in range(LEVELS):
            t = m.tris(i)
            tris.append("%s %d%s" % (LEVEL_NAMES[i], t, "/%d" % m.budget[i] if m.budget else ""))
        out.write("model %s: %s (reach %.2f m); triangles %s\n" % (m.name, size, rad, ", ".join(tris)))
        names = [n.name for n in m.nodes[1:]]
        out.write("  nodes %d%s; points %d%s; materials %s; clips %s\n" % (
            len(m.nodes), " (%s)" % ", ".join(names[:12]) + (" ..." if len(names) > 12 else "") if names else "",
            len(m.points), " (%s)" % ", ".join(p.name for p in m.points[:12]) if m.points else "",
            ", ".join(mt.name for mt in m.materials) or "none",
            ", ".join("%s %.2fs%s" % (c.name, c.length, "" if c.loop else " once") for c in m.clips) or "none"))
        for w in m.warnings:
            out.write("  warning: %s\n" % w)


def main(argv):
    if len(argv) < 2 or argv[1] in ("-h", "--help"):
        sys.stdout.write(__doc__)
        return 0 if len(argv) >= 2 else 1
    cmd, args = argv[1], argv[2:]
    opts, files = {}, []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-o", "--c", "--symbol", "--basis", "--preview", "--gltf", "--out", "--name", "--budget", "--scale",
                 "--look"):
            if i + 1 >= len(args):
                sys.stderr.write("mdl: %s needs a value\n" % a)
                return 1
            opts[a] = args[i + 1]
            i += 2
        elif a == "-q":
            opts[a] = True
            i += 1
        else:
            files.append(a)
            i += 1
    try:
        if cmd == "import":
            from mdl import importer
            if len(files) != 1 or "-o" not in opts:
                sys.stderr.write("mdl: import FILE -o OUT.mdl\n")
                return 1
            budget = [int(x) for x in opts["--budget"].split(",")] if "--budget" in opts else None
            text, notes = importer.import_file(files[0], opts.get("--name"), budget, float(opts.get("--scale", 1)))
            with open(opts["-o"], "w") as f:
                f.write(text)
            for n in notes:
                sys.stdout.write("mdl import: %s\n" % n)
            models = lang.build([opts["-o"]])
            report(models)
            return 0
        if cmd not in ("build", "check", "preview") or not files:
            sys.stderr.write(__doc__)
            return 1
        models = lang.build(files)
        if cmd in ("build", "check") and "-q" not in opts:
            report(models)
        if cmd == "build":
            basis = None
            if "--basis" in opts:
                try:
                    basis = pack.basis_check([float(x) for x in opts["--basis"].split(",")])
                except ValueError as e:
                    sys.stderr.write("mdl: --basis %s: %s\n" % (opts["--basis"], e))
                    return 1
            data = pack.build_pack(models, basis)
            if "-o" in opts:
                if os.path.dirname(opts["-o"]):
                    os.makedirs(os.path.dirname(opts["-o"]), exist_ok=True)
                with open(opts["-o"], "wb") as f:
                    f.write(data)
            if "--c" in opts:
                if os.path.dirname(opts["--c"]):
                    os.makedirs(os.path.dirname(opts["--c"]), exist_ok=True)
                sym = opts.get("--symbol", "models")
                with open(opts["--c"], "w") as f:
                    f.write(pack.c_array(data, sym, " ".join(os.path.basename(x) for x in files)))
            if "--gltf" in opts:
                from mdl import gltf
                os.makedirs(opts["--gltf"], exist_ok=True)
                for m in models:
                    gltf.export(m, os.path.join(opts["--gltf"], m.name + ".gltf"))
        outdir = opts.get("--preview") if cmd == "build" else opts.get("--out")
        if cmd == "preview" and not outdir:
            sys.stderr.write("mdl: preview needs --out DIR\n")
            return 1
        if outdir:
            from mdl import preview
            os.makedirs(outdir, exist_ok=True)
            for m in models:
                for path in preview.render(m, outdir, look=opts.get("--look")):
                    if "-q" not in opts:
                        sys.stdout.write("preview %s\n" % path)
        return 0
    except ModelError as e:
        sys.stderr.write("%s\n" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
