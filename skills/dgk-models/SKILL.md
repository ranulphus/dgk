---
name: dgk-models
description: Make, change, check or import a 3D model (a ship, station, vehicle, aircraft, prop, person or animal) for a dgk game (Echoes of the Void, Fifth Wheel, Pilot Islands, and later ones) in dgk's text model format (.mdl), built with dgk's tools/mdl.py. Use whenever a task touches data/models/*.mdl, a game's authored models, model animation clips, or importing glTF/OBJ models into a dgk game.
---

# dgk models

Authored models for dgk games are **text** (`.mdl`): one statement a line, built by `tools/mdl.py` into the pack a
game loads. You write and change the text; the tool checks it and draws pictures of it; you look at the pictures and
fix what's wrong. Procedural content (terrain, plants, rocks) is not made this way.

## Before you start

1. Read the specification: `$DGK/docs/models.md` (DGK is the dgk checkout, usually `~/dgk`). It is short; read it
   whole. Its examples are tested and show every statement in use.
2. Find the game's model files (`data/models/*.mdl` in the game's checkout) and its **contract** in the spec's
   "Each game's contract" table: the models' names, the nodes and points it looks for, the material names it colours
   by, its budgets. Keep to it.
3. Look at an existing model in the same game first and match its style and scale.

## The loop (always)

```
python3 $DGK/tools/mdl.py build data/models/FILE.mdl --preview out/models
python3 $DGK/tools/mdl.py preview data/models/FILE.mdl --out out/models-game --look echoes   # (or pi, fw)
```

1. Read the report: each model's size in metres, triangles at each level against its budget, nodes, points, warnings.
   Fix every error (they name the file and line) and every warning.
2. **Look at the pictures** with your image reader: `out/models/MODEL.png` (front, right, top, three-quarter, each
   level) and `out/models/MODEL-CLIP.png` for each clip. Check: the front is the front (+z); the right view shows the
   model's right side (+x); parts touch where they should; nothing floats or pokes through; the points' markers are
   where they belong; the levels degrade gracefully; a walk looks like a walk.
3. Look at it in its game's light too (`--look`: that game's own lighting and the file's colours), since that is
   how players will see it.
4. Change the text and build again until it's right. Then build the game as its Makefile does.

## Rules

- x right, y up, z forward; metres; **full** sizes; angles in degrees by their effect (yaw + turns right, pitch +
  raises the front and swings a hanging limb forward, roll + drops the right side).
- Moving parts are nodes with their pivot at the axle, hinge or joint; their parts are written in the node's frame.
- Use `mirror x` for symmetric things and `{side}` in names; keep centred parts outside the `mirror` block.
- Keep within budget at every level with per-level values (`sides 6,10,14`) or `levels`.
- The simulation never reads a model: don't move gameplay numbers (hitches, wheelbases, masses) into a model; points
  may mirror them, and the game checks them.
- Imported models (`mdl.py import`): only CC0, CC-BY (credit in the game's `data/models/CREDITS.txt`) or the owner's
  own. After importing, rename nodes to the contract's names, give materials their roles, add points, check budgets,
  and look at the pictures.
- Don't hand-edit generated files (packs, `build/gen/*.c`); change the `.mdl` and rebuild.
