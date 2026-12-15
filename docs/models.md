# dgk models: the text format

Authored 3D models (ships, stations, vehicles, aircraft, props, people) for every dgk game are written as **text**:
one statement a line, read and edited by people and LLMs alike. `tools/mdl.py` builds the text into a pack the game
loads (`dgk/model.h`), checks it against budgets, and draws pictures of it to look at. Models from Blender or
elsewhere come in through `mdl.py import`, which writes the same text. Procedural content (terrain, plants, rocks)
stays in the games' code.

Every ` ```mdl ` example in this document is built by dgk's tests (`make test`), so it is always valid.

## The loop

1. Write or change the text (`data/models/NAME.mdl` in the game).
2. `python3 $(DGK)/tools/mdl.py build FILE.mdl --preview out/models` — errors name the file and line; the report gives
   each model's size, triangles at each level against its budget, nodes, points, materials, clips and warnings.
3. **Look at the pictures** (`out/models/MODEL.png`: front, right, top and three-quarter views at each level; and
   `MODEL-CLIP.png`, a clip's frames). Check the shape, the sides (the right view shows the model's right, +x), the
   points' markers, the budget.
4. Fix and go round again. When it's right, the game's build makes the pack (or a C array linked in).

## A first model

```mdl
# skiff.mdl - a small ship: a hull, a canopy, two wings, two engines that glow with the thrust.
material hull  rgb 143 158 179 paint 0 project box 0.5   # its colour, the owner's paint, panel texture coordinates
material glass rgb 26 41 66 glass
material metal rgb 77 77 82 metal
material glow  rgb 255 179 89 glow thrust

model skiff
budget 300,600,1000                     # triangles at Low, Medium, High (Ultra: as High)
wedge at 0 0 0      size 2.6 1.6 9.0   mat hull bevel 0,0,auto     # bevelled edges at High only
wedge at 0 0.85 1.4 size 1.3 0.7 3.2   mat glass
mirror x                                # what's inside is made twice: as written (here the right) and mirrored
  wedge at 3.0 -0.15 -1.3 size 3.8 0.24 3.4 mat hull                # a wing
  cyl   at 1.45 0.1 -4.3  size 1.1 1.1 2.4  mat metal sides 6,10 smooth no,yes
  box   at 1.45 0.1 -5.55 size 0.8 0.8 0.1  mat glow
  point engine_{side} at 1.45 0.1 -5.6 dir 0 0 -1 size 0.8         # engine_r and engine_l
end
fin at 0 0.8 -3.2 size 0.2 1.8 2.8 mat hull
```

## The frame and the units

Metres. **x is the model's right, y is up, z is forward** (as the pilot or driver sees it). The origin is wherever
suits the model (a ship's centre, a car's ground under its middle, a person's feet). Sizes are **full** sizes (a box
`size 2 1 4` reaches from -1 to +1 in x), never half sizes.

```
         y (up)
         |   z (forward)
         |  /
         | /
         +------ x (right)
```

Angles are degrees, **by their effect**:

| angle | positive means | e.g. |
|---|---|---|
| `yaw` | the front turns toward the right | a turret turning right |
| `pitch` | the front rises; a limb hanging down swings forward | a nose up; a leg stepping forward |
| `roll` | the right side goes down | a right wing dipping |

A part or node turned by several is turned roll first, then pitch, then yaw. Trigonometry in expressions takes
degrees too (`sin(30)` is 0.5); `pi` is 3.14159... (for circumferences).

## Statements

A file holds models; each starts with `model NAME` and runs to the next `model`. `material`, `texture` and `let`
before the first model are shared by all the file's models. Blocks (`node`, `mirror`, `repeat`, `clip`, `mesh`,
`loft`, `lathe`, `extrude`) close with `end`. `#` starts a comment. Indentation is only for reading.

| statement | does |
|---|---|
| `model NAME` | starts a model (names: letters, digits, `_`) |
| `budget L,M,H,U` | triangles allowed at each level; a model over it is an error |
| `split L,M,H,U` | each level's triangles split into four this many times (0 to 3): the same shape with more corners, so baked shading follows it (Ultra: `split 0,0,0,1`); every edge is halved, so no cracks |
| `ao STRENGTH [RADIUS]` | shading baked in: corners hemmed in by the model darken, by up to STRENGTH (0 to 1), looking RADIUS metres around (default by the model's size); a material's `ao S` sets its own |
| `let NAME = EXPR` | a variable, usable in any number that follows |
| `material NAME ...` | a material (below) |
| `texture NAME file IMAGE.png` | a small texture (power of two each way, at most 256) a material can name |
| a part (`box`, `wedge`, ...) | geometry, in the current node (below) |
| `node NAME ... end` | a moving part: its own frame, pivot and parts (below) |
| `mirror x\|y\|z ... end` | the contents made twice: as written and mirrored across the plane through the origin |
| `repeat N [step DX DY DZ] [yaw A] [pitch A] [roll A] ... end` | N copies, the k-th moved k steps and turned k times; `i` is k inside |
| `point NAME at X Y Z [dir DX DY DZ] [size S]` | a named place (an engine's mouth, a hitch, a lamp, an eye) |
| `shadow at X Y Z size SX SY SZ` / `collide ...` | a box for shadows or collisions (drawing and tools only) |
| `clip NAME ... end` | an animation (below) |
| `use FILE.mdl` | the statements of another file here (shared parts) |

### Numbers, levels and names

- A number may be an expression **without spaces**: `-w/2`, `2*r+0.1`, `sqrt(2)*s`, `min(a,b)`.
- A value with **commas** is **per level**: `sides 6,10,14` is 6 at Low, 10 at Medium, 14 at High and Ultra (fewer
  values repeat the last). Words for switches: `yes`/`no` (`smooth no,yes`).
- Names: letters, digits and `_`. A node can't take a statement's word (`mesh`, `key`, `box` ...): clips' lines
  begin with nodes' names. At most 64 nodes a model, 65,535 vertices a node at a level.
- In names, `{side}` becomes `l` or `r` (in `mirror x`; `d`/`u` for y, `b`/`f` for z) by which side the thing ends up
  on, and `{i}` becomes the copy's number in `repeat`.

### Parts

Every part takes `at X Y Z` (its centre), `mat NAME` (required), optionally `yaw`/`pitch`/`roll` (turning it about
its centre), `levels low,medium,high,ultra` (present at those levels only) and `crease A` (its normals made again:
smooth where its faces meet at under A degrees, a hard edge where they meet at more: a fuselage round, its tail's
edge sharp).

| part | its own parameters | shape |
|---|---|---|
| `box` | `size SX SY SZ`, `bevel B` | a box; `bevel` rounds its edges by B metres (`auto`: a fifth of its smallest half size) |
| `wedge` | `size`, `bevel`, `front FX FY` | a box whose front (+z) narrows to FX of its width and FY of its height (default 0.25 0.35) |
| `fin` | `size` | a triangle standing on its base along z, its peak at the back, `size[0]` thick |
| `cyl` | `size`, `sides N`, `smooth`, `axis x\|y\|z`, `top T`, `fw`, `ends M`, `caps C` | a barrel along z (or `axis`; `size` stays x, y, z, so its length is the axis' value); `top`: the front end's size as a fraction. `fw yes`: Fifth Wheel's ring (round, its normals the ring's, its ends flat), with `ends M` (the ends' material) and `caps both\|pos\|neg\|none` (which ends are closed: `pos` the + end along the axis); its length may be 0 (a flat disc: its caps alone) |
| `cone` | as `cyl`, `top` default 0 | a cone pointing forward (+z, or along `axis`) |
| `ellipsoid` | `size`, `segments N`, `smooth` | an egg; `segments` around |
| `rbox` | `size`, `round R`, `steps N`, `bottom` | a box with rounded edges (radius R, N steps, at most 4): Fifth Wheel's, its rounded edges' normals a sphere's; `round 0` or `steps 0` a plain box; `bottom no` leaves out its flat bottom |
| `wing` | `span S`, `chord C`, `thick T`, `taper K`, `sweep A`, `dihedral A`, `sides N` | a wing reaching out along +x from its root at `at`; mirror it for both |
| `loft ... end` | `sides`, `smooth`, `cap`; lines `ring Z WIDTH HEIGHT [dx DX] [dy DY]` | ellipses along z, joined (fuselages, bottles, limbs) |
| `lathe ... end` | `sides`, `smooth`; lines `p RADIUS Y` | a profile turned about y (domes, wheels' hubs, lamps, vases) |
| `extrude ... end` | `depth D`; lines `p X Y` | a flat outline (in x and y) pushed out along z |
| `mesh ... end` | `smooth`; lines `v X Y Z [n NX NY NZ] [uv U V]` and `f A B C [mat M]` | raw triangles (vertices counted from 1); imports write these |

### Materials

`material NAME rgb R G B [alpha A] [paint SLOT] [glass] [metal] [glow CHANNEL] [decal] [unlit] [two_sided] [glint G]
[texture NAME] [project box SCALE | project fixed U V]`

- `rgb` 0 to 255: the colour before lighting. Games light models themselves; the colour is what a part is.
- `paint SLOT`: the part takes the instance's livery colour (slot 0 to 3) where the game gives one.
- `glass`, `metal`: roles a game may shine or reflect (not see-through: only `alpha` is). `shine S` (0 to 1): how
  strong its highlight is where the game draws highlights (glass most, polished metal less, paint a little; `glint`
  is its old name).
- `ao S`: this material's baked shading strength (0: none), over the model's `ao`.
- `glow CHANNEL`: drawn bright, added; the game sets the channel's strength (`thrust`, `lamps`, `light`).
- `decal`: drawn just proud of what's under it (stripes, numbers). `two_sided`: seen from behind too.
- `project box S`: texture coordinates along each face's two other axes, S a metre (panel lines). `project fixed U V`:
  one texel for every corner. `texture NAME`: a texture in the file, or one the game makes itself.
- Texture coordinates: u across the image, v down its rows (v = 0 is the image's top row, as glTF has it), repeating.
  `project box` runs v up each face, so a picture with a right way up lands upside down there: use it for patterns
  (panels, plates) that don't care, and imported or `mesh` coordinates for pictures.

### Levels and budgets

Four levels: **Low, Medium, High, Ultra**. A part's per-level values (`sides 6,10`, `bevel 0,0,auto`) make each
level from one source; `levels` keeps a part to some levels. A level that comes out the same as the one before is
stored once. Write the budget the game's contract gives; the build fails if a level is over.

## Moving parts: nodes

`node NAME [at X Y Z] [yaw A] [pitch A] [roll A] [spin AXIS] [steer AXIS] [scale AXIS CHANNEL] [hidden] [far M]`
... `end`

A node is a part that moves: its parts are written **in its own frame**, whose origin is its pivot (`at`, in the
parent's frame: where the axle, hinge or joint is). Nodes nest (a thigh holds a shin). The game turns nodes:

- `spin x|y|z` — turned about that axis, continuously (wheels: `spin x`, positive rolls forward; a propeller facing
  forward: `spin z`, positive turns the top to the right; a radar dish: `spin y`).
- `steer x|y|z` — turned to an angle (front wheels: `steer y`, positive to the right).
- `scale x|y|z CHANNEL` — stretched along an axis by a channel (a flame as long as `thrust`).
- `hidden` — not drawn until the game shows it (variants: an optional cab, a cargo, a damaged panel).
- `far M` — not drawn beyond M metres.
- Any node can also be turned by a clip or by the game directly (a head turned toward a sound).

```mdl
# cart.mdl - four wheels that roll and steer, lamps, a hitch, an optional crate.
material body rgb 200 40 40 paint 0
material tyre rgb 30 30 30
material lamp rgb 255 240 200 glow lamps

model cart
budget 300,600,900
box at 0 0.7 0 size 1.6 0.6 3.0 mat body
mirror x
  node wheel_f{side} at 0.85 0.35 1.0 steer y          # wheel_fr, wheel_fl: they steer...
    node tyre_f{side} spin x                           # ...and their tyres roll
      cyl at 0 0 0 size 0.6 0.6 0.25 axis x sides 8,12,16 smooth no,yes mat tyre
    end
  end
  node wheel_b{side} at 0.85 0.35 -1.0 spin x
    cyl at 0 0 0 size 0.6 0.6 0.25 axis x sides 8,12,16 smooth no,yes mat tyre
  end
  point lamp_{side} at 0.6 0.8 1.5 dir 0 0 1 size 0.1
end
point hitch at 0 0.5 -1.6 dir 0 0 -1
node crate at 0 1.1 -0.9 hidden
  box at 0 0 0 size 1.0 0.6 0.8 mat body
end
```

## Animation: clips

People and animals are **jointed**: a node for each limb, its pivot at the joint (hip, knee, shoulder, elbow, neck).
A clip moves the joints over time:

`clip NAME [length SECONDS] [once] [smooth] [symmetric]` ... `end`, holding `key TIME [root X Y Z]` lines, each
followed by the joints' angles at that time: `NODE [yaw A] [pitch A] [roll A]`.

- A joint's angles go from key to key (straight lines; `smooth` eases them). Joints a key doesn't name keep moving
  between the keys that do. `root` moves the whole model (a step's bob).
- Clips loop unless `once`. **`symmetric`**: write one side (`_l` joints); the other side (`_r`) does the same half a
  cycle later (yaw and roll mirrored). One leg written, both walk.
- The game plays a clip at a time and blends two by a weight (a walk into a run as the speed rises).

```mdl
material skin rgb 210 170 140
material cloth rgb 60 80 140

model person
budget 200,300,400
node hips at 0 0.95 0
  box at 0 0.12 0 size 0.34 0.24 0.2 mat cloth
  node chest at 0 0.24 0
    box at 0 0.25 0 size 0.4 0.5 0.22 mat cloth
    ellipsoid at 0 0.68 0 size 0.22 0.26 0.24 segments 8,12 mat skin
    mirror x
      node arm_{side} at 0.25 0.45 0
        box at 0 -0.3 0 size 0.1 0.6 0.1 mat skin
      end
    end
  end
  mirror x
    node thigh_{side} at 0.1 0 0
      box at 0 -0.23 0 size 0.13 0.46 0.13 mat cloth
      node shin_{side} at 0 -0.46 0
        box at 0 -0.22 0 size 0.1 0.44 0.1 mat skin
        box at 0 -0.46 0.05 size 0.1 0.06 0.24 mat cloth
      end
    end
  end
end
clip walk length 1.0 symmetric smooth
  key 0
    thigh_l pitch 25
    shin_l pitch 0
    arm_l pitch -20
  key 0.25 root 0 0.02 0
    thigh_l pitch 5
    shin_l pitch -35
  key 0.5
    thigh_l pitch -25
    shin_l pitch -5
    arm_l pitch 20
  key 0.75 root 0 0.02 0
    thigh_l pitch 0
    shin_l pitch -15
end
clip run length 0.6 symmetric
  key 0
    thigh_l pitch 45
    shin_l pitch -20
    arm_l pitch -45
  key 0.3
    thigh_l pitch -35
    shin_l pitch -80
    arm_l pitch 45
end
```

## More shapes

```mdl
material hull rgb 180 190 200 paint 0
material glass rgb 30 50 80 glass
material prop rgb 40 40 40

# A light aircraft: a lofted fuselage, wings with dihedral, a propeller that spins.
model monoplane
budget 400,800,1200
loft mat hull sides 8,12
  ring 3.4 0.2 0.2
  ring 2.8 1.0 1.0
  ring 0.5 1.1 1.3 dy 0.1
  ring -3.5 0.25 0.4 dy 0.3
end
ellipsoid at 0 0.6 1.0 size 0.8 0.5 1.4 segments 8 mat glass
mirror x
  wing at 0.5 0.3 0.6 span 5 chord 1.6 thick 0.18 taper 0.6 sweep 4 dihedral 5 mat hull
  wing at 0.2 0.5 -3.2 span 1.6 chord 0.8 thick 0.08 taper 0.6 mat hull
end
fin at 0 1.0 -3.1 size 0.08 1.2 1.2 mat hull
node prop at 0 0 3.5 spin z
  repeat 2 roll 180
    box at 0 0.7 0 size 0.12 1.4 0.04 mat prop
  end
end
point eye at 0 0.75 0.9 dir 0 0 1

# A station: a hub, a ring of modules made by repeat, a dome by lathe.
model station
repeat 6 roll 60
  box at 0 40 0 size 12 10 20 mat hull
  box at 0 20 0 size 3 30 3 mat hull
end
cyl at 0 0 0 size 20 20 40 sides 12 smooth yes mat hull
lathe mat glass sides 12 at 0 0 20
  p 0 6
  p 6 3
  p 8 0
end
```

## Each game's contract

What a game needs from its models (budgets, names it looks for, the materials it colours by name). A model that
breaks its game's contract builds, but the game draws it wrongly or refuses it.

| game | file | contract |
|---|---|---|
| Echoes of the Void | `data/models/ships.mdl` (linked into ECHOES.EXE) | models `skiff`, `hauler`, `lancer`, `surveyor` (about 12 m long), `station`, `station_b`, `relay`, `outpost`; one node (the root); materials named `hull` (painted), `trim`, `glass`, `metal`, `glow` (the thrust, drawn 255 170 90 by its strength), the lit ones with `texture panels` (Echoes' own panel lines, Medium and up); levels Low, Medium, High and Ultra (Ultra as High until a model has its own); at most 1,000 triangles a level |
| Fifth Wheel | `data/models/vehicles.mdl` (linked into FWHEEL.EXE) | models `tractor` (the root its chassis; `wheel_fl` and `wheel_fr` with `steer y`, holding `tyre_fl` and `tyre_fr` with `spin x`; `wheel_bl` and `wheel_br` with `spin x`; `cab` and `big` (hidden) at the cab's sway pivot, each holding `*_body` (paint 0), `*_rainbow` (hidden: LOW's rainbow), `*_parts` and its decals `*_stripes`, `*_flames`, `*_lightning`, `*_stars` (hidden); the point `hitch`), `trailer_box`, `trailer_flatbed`, `trailer_tank` (`wheel_l1` ... `wheel_r3` with `spin x`; the point `kingpin` at the origin), `car`, `van`, `bus`, `box_lorry`, `farm_tractor` (paint 0; `wheel_bl` ... with `spin x`); the hitch, the axles and the kingpin mirroring vehicle.h's `RIG_*` (checked at load); paint 1 the big cab's sleeper; levels Low, Medium, High the models setting's 0, 1, 2 (Ultra as High); their parts `rbox` and `cyl ... fw yes` (its mesh.c's builders); built `--basis 0,0,1,0,1,0,1,0,0` and opened in place (`dgk_models_open_mem`) |
| Pilot Islands | `data/models/aircraft.mdl` (linked into PILOTIS.EXE) | models `biplane`, `monoplane`, `lightjet`, `hangglider` (data/vehicles' names); the propeller as the node `prop` with `spin z` at its hub (none on the jet and the glider); points `gear_0` ... in the flight data's order and `eye`, mirroring the vehicle's gear and cockpit eye (checked at load and by its tests); the livery as `paint 0`; levels Low, Medium, High (Ultra as High); at most 800, 1,600, 2,400 triangles; the skydiver, its canopy and the rocket belt's pilot stay drawn in code |

**The simulation never reads a model.** Handling, flight and physics data (masses, wheelbases, hitches, collision)
stay the game's own code and data, so a replay never depends on an asset. Points may mirror such values for drawing;
the game checks them at load.

## Common mistakes

- **Half sizes.** `size` is the full size: a 4 m long hull is `size W H 4`, centred at its middle.
- **A part on the mirror's plane.** Inside `mirror x`, a part centred at x = 0 is made twice in the same place (the
  report warns). Put centred parts outside the `mirror` block.
- **Sides.** The right is +x. The *right view* picture shows the model's right side; check a wing or a door is where
  it should be. A `{side}` name on the mirror's plane is an error (it is on neither side).
- **Wrong direction.** The front is +z: a ship's nose, a car's bonnet, a person's face. A cone points forward.
- **Parts floating or buried.** Look at the side and top views: parts that should touch must meet.
- **Nodes' parts in the wrong frame.** Inside a node, `at` is relative to the node's pivot: a wheel's tyre is at
  `0 0 0` in the wheel node, not at the wheel's place on the car.
- **Clip angles' signs.** Positive pitch swings a hanging limb forward; a knee bends with negative pitch. Positive
  roll lowers the right side: a hanging *right* arm swings in across the body, a left arm out.
- **A barrel along another axis.** `size` is always in the model's x, y, z: `cyl ... axis y size 0.5 2 0.5` is a
  2 m tall upright post, not `size 0.5 0.5 2`.
- **Over budget at Low.** Use per-level values (`sides 6,10,14`, `segments 6,10`) or `levels` to keep Low cheap.
- **Spaces in expressions.** `-w / 2` is three values; write `-w/2`.
- **Baked shading on big faces.** `ao` is kept a vertex at a time, so a large flat face with corners only at its
  edges can't darken in its middle. Where it matters (High and Ultra), give the part more vertices (more `sides`,
  `segments`, a `loft`'s rings) or `split` the level.

```mdl
# fails: a wing put centrally inside a mirror, its node named by side on the plane
material m rgb 200 200 200
model bad
mirror x
  node wing_{side} at 0 0 0
    box at 2 0 0 size 4 0.2 1 mat m
  end
end
```

## The tool

```
python3 tools/mdl.py build FILE.mdl... [-o OUT.PAK] [--c OUT.c --symbol NAME] [--basis B] [--preview DIR] [--gltf DIR] [-q]
python3 tools/mdl.py check FILE.mdl...                  the report only
python3 tools/mdl.py preview FILE.mdl... --out DIR [--look echoes|pi|fw]   the pictures only
python3 tools/mdl.py import FILE.gltf|.glb|.obj -o OUT.mdl [--name NAME] [--budget L,M,H,U] [--scale S]
```

- `build` writes a pack (`-o`, loaded by `dgk_models_load`) and/or a C array (`--c`, loaded by
  `dgk_models_load_mem` or `dgk_models_open_mem`), the same bytes from the same text on any machine (games may keep a
  hash of their packs).
- `--basis B` (nine numbers, the game's basis as the game loads with it, below) makes the vertices and triangles in
  the game's frame (the section `MBAS` says which), so a game loading with that basis uses them where they are: for
  a linked-in pack on DOS, no copy (exact for a basis of 0s and 1s and -1s, as the games' are). Nodes, points, boxes
  and clips stay in the models' frame, turned at load as ever. Loaded with another basis, the vertices are turned
  from the one they were made in.
- `--gltf DIR` writes each model as glTF, to view in any viewer or open in Blender.
- `import` turns glTF 2.0 (`.gltf`, `.glb`; from Blender or a library) or OBJ+MTL into this text: nodes kept (named
  `[a-z0-9_]`, at most 64: the smallest merged), empties made points, materials given roles (colour, glow, glass,
  metal; a texture's average colour), geometry as `mesh` blocks to the millimetre, reduced to the `--budget` (each
  level its own `levels` mesh); a rigged character made jointed (each triangle to its strongest bone) and its
  animations made clips (up to 32 keys); OBJ is taken as +y up, -z forward. Its header lists what was dropped
  (textures, vertex colours, morph targets, cameras, lights, Draco and meshopt files). The same file gives the same
  text. The text can then
  be adapted like any other: renamed, regrouped, recoloured, given points. Imported models must be CC0, CC-BY (keep
  the credit in the game's `data/models/CREDITS.txt`) or the owner's own.
- Python 3, its standard library only.

## In a game (dgk/model.h)

```c
static const float basis[9] = { 0, 0, 1,  0, 1, 0,  1, 0, 0 };   /* columns: the game's right, up, forward */
dgk_models lib;
dgk_models_load(&lib, "VEHICLES.PAK", basis);                     /* turned into the game's frame once */
const dgk_model *m = dgk_model_find(&lib, "cart");
dgk_model_pose pose;
float world[DGK_MODEL_NODES_MAX][12];
dgk_model_pose_rest(m, &pose);
pose.hint[dgk_model_node_index(m, "wheel_bl")] = wheel_angle;     /* degrees, rolling forward */
dgk_model_pose_clip(m, &pose, dgk_model_clip_index(m, "walk"), t, 1);
dgk_model_pose_world(m, &pose, world);                             /* each node's place, the game's frame */
/* then each node's dgk_model_mesh_at(m, node, level): vertices (position, normal, uv, colour), indices, runs */
```

The basis's columns are the game's directions of the model's right, up and forward: Echoes `NULL` (its own frame is
the models'), Fifth Wheel `{0,0,1, 0,1,0, 1,0,0}` (+x forward, +z right), Pilot Islands `{1,0,0, 0,1,0, 0,0,-1}` (-z
forward). A basis that mirrors flips every triangle's winding at load; poses still mean the same (a wheel spun +90
rolls forward in every game).

`dgk_models_load_mem` copies a linked-in pack; `dgk_models_open_mem` uses it where it is (it must outlive the
`dgk_models`, and is never written). The vertices and indices (`lib.verts`, `lib.idx`, each mesh's) are the pack's
own where they need no turning (the models' frame and no basis, or a pack made with the game's `--basis`), turned
where they lie when the pack is the lib's own (loaded from a file or copied), and otherwise the lib's copies. A
DOS game keeps a linked pack's megabytes once: Fifth Wheel's vehicles (450 KB) build with `--basis` and open in
place.

## Drawing (dgk/modelrender.h)

Two layers, so a game can take as much of dgk's drawing as suits it:

- `dgk_model_fill(m, node, level, w, paint, sink)`: a node's triangles in their runs' order, positions and normals
  through its rest transform, base colours with the paint slots applied, handed to the game's own arrays by
  callbacks. For a game that lights and batches models itself (Fifth Wheel's builders).
- `dgk_model_render(m, level, world, pose, place, light)`: every material drawn as it says: the file's colours
  (a painted part the instance's paint), lit, fog mixed into each vertex's colour on the CPU (never GL fog), the
  game's textures by name, glow added by its channel's strength after the opaque parts, decals offset just proud,
  two-sided parts seen from behind, unlit parts their own colour, and **only alpha below 255 see-through** (`glass`
  and `metal` are roles for shine, not transparency). It leaves GL's state as it found it. The place is on the CPU
  (a double origin and axes, as Echoes draws) or by GL's matrices (as Pilot Islands draws).
- The light is a curve, `base * (ambient + sun * max(n.sun * (1 - wrap) + wrap, 0))` plus a white highlight, or the
  game's own `shade` callback. Colours are rounded as the games round them, and the expressions are the games' own,
  so a game moved onto it draws the same bytes (`dgk_model_colour` is the corner's colour alone; dgk's tests check
  it against Pilot Islands' and Echoes' code on 20,000 corners).

`mdl.py preview --look echoes|pi|fw` draws the pictures lit as that game lights them (its curve and the file's
colours, from the preview's light), to judge a model as the game will show it.

## The pack's sections (for implementers)

A dgk pack (`DGKP`, `dgk/pak.h`) with these sections, little-endian. Strings are offsets into `MSTR` (zero-terminated;
0 is ""). "first" fields index the whole pack's arrays; node, material and track indices inside a model's records
count from that model's first. Floats are IEEE 32-bit.

| section | record | fields |
|---|---|---|
| `MDLS` | 16 + 100 a model | header: format major (1), minor (0; 1 with `MVAO`, 2 with `MBAS`), models, 0. A model: name; first node, nodes; first point, points; first clip, clips; first material, materials; first texture, textures; budget[4]; min[3], max[3], centre[3], radius (floats) |
| `MNOD` | 108 | name; parent (signed, -1 the root); flags (1 hidden); hint (0 none, 1 spin, 2 steer, 3 scale); hint axis[3] (float); channel; far (float); pivot[3]; rotation[9] (row-major, floats); mesh[4] (signed, -1 none); first box, boxes |
| `MMSH` | 24 | first vertex, vertices, first index, indices, first run, runs |
| `MRUN` | 12 | material, first index (within the mesh's), index count |
| `MVTX` | 36 | position[3], normal[3], uv[2] (floats); colour (4 bytes RGBA) |
| `MIDX` | 2 | indices (16-bit, from the mesh's first vertex), three a triangle, wound outward |
| `MMAT` | 28 | name; colour (4 bytes RGBA); flags (1 paint, 2 glass, 4 metal, 8 glow, 16 decal, 32 unlit, 64 two-sided); paint slot; glow channel; glint (float); texture |
| `MPNT` | 36 | name; node; position[3], direction[3], size (floats) |
| `MSHD` | 32 | node; kind (0 shadow, 1 collision); centre[3], half sizes[3] (floats) |
| `MCLP` | 20 | name; length (float); flags (1 loop, 2 smooth); first track, tracks |
| `MTRK` | 12 | node (signed, -1 the root's offset); first key, keys |
| `MKEY` | 16 | time; yaw, pitch, roll (or the root's offset) (floats) |
| `MTEX` | 20 | name; width, height; offset, size into `MTXD` (RGBA bytes, rows top first) |
| `MVAO` | 1 | (format 1.1, only where `ao` is used) each vertex's baked shading, in `MVTX`'s order: the light kept, 255 open |
| `MBAS` | 36 | (format 1.2, only with `--basis`) the basis `MVTX` and `MIDX` were made in (nine floats, row-major): positions and normals turned by it, triangles' second and third corners swapped where it mirrors |
| `MTXD`, `MSTR` | bytes | textures' pixels; names |

A newer minor version only adds fields at records' ends or new sections; a reader refuses another major version.
