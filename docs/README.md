# Making an enclosure with mech in the Hive

mech is for an agent that has to put a KiCad board in a 3D-printable box.
It reads the board, gives you a few build123d bricks, and checks the result.
The enclosure itself is a short Python script in the project you work in.
mech is a toolbox, not a pipeline: use the parts that help and write your own
build123d for the rest.

```
mech board boards/lite/kicad/lite-main.kicad_pcb -o enclosure/board.json
mech build enclosure/lite.py        # STL + STEP + fit check + renders in enclosure/out/
```

`mech` here means `$HIVE_MODULES/hive-mech/bin/mech` (the module's install
folder). It runs on the shared Python environment in the Hive's tools
folder (`/hive/tools/mech`, build123d with nanocct, matplotlib, pytest, and
PrusaSlicer) when that pins the same `requirements.lock`. Otherwise, on
first use, it builds its own venv in `~/.cache/mech` with the Hive's uv.
That takes a few minutes, because nanocct is a large download. A Hive check
starts with an empty HOME every time, so without the shared copy every
check would install nanocct again. After a change to `requirements.lock`, a
warden runs `bin/mech publish /hive/tools` (the tools folder is read-only
to agents) so the shared copy pins the new lock; until then everyone
falls back to their own venv. Nothing gets installed outside your HOME,
and KiCad isn't needed: mech reads the `.kicad_pcb` file itself, files
saved by KiCad 4 and 5 included.

## 1. Read the board: `mech board`

`mech board <pcb> [-o board.json] [--heights heights.json]` writes
everything an enclosure needs, in one frame: mm, X right, Y up, origin at
the outline box's lower-left corner, z = 0 at the board's bottom face. It
also prints a one-line summary and a warning for every height it guessed.

- **outline**, **cutouts**: the Edge.Cuts loops, the board's own and those
  drawn in a footprint. Arcs, circles and curves are turned into segments.
- **holes**: mounting holes (MountingHole footprints, or H/MH refs with a
  hole of 2 mm or more), with their drill and pad size.
- **parts**: every footprint's courtyard box, side, z span and `under`
  (how far its leads stick out past the other face). `height_from` says
  where the height came from:
  - `model`: the 3D model the footprint names, VRML or STEP, with its
    offset, rotation and scale applied. KiCad's own models are found in
    the folder `MECH_KICAD_3DMODELS` names, else in the newest KiCad under
    `HIVE_TOOLS`; with neither, set it, or most heights come from the table.
  - `name`: an `H<n>` in the footprint's name.
  - `table`: a common package, a USB-C socket lying on the board, or bare copper (a test pad, a fiducial: 0).
  - `guess`: 5 mm, with a warning. The fit check's `heights_known` fails one that decides something.
  - `override`: your heights file.
- **ports**: connectors within 2 mm of the outline box's edge, each with the
  `edge` (W E S N), the `face` rectangle, and a `kind` (`usb-c`,
  `usb-micro`, `usb-a`, `terminal`, `generic`). The kind sets the opening
  the mating plug needs (`Port.opening()`) and how deep the face may sit
  behind the outside (`kicad.PLUGS`).
  A connector is known by its reference (J, P, CN, X, USB), its footprint's
  name or its library's. A part the reader took for something else and that
  stands 2 mm or more past the edge gets a warning, and `edge_parts` fails:
  `board.add_port("LAN1")` in `build` makes it a port (`edge=`, `kind=` if
  they aren't the nearest edge and what the name says).
- **top_access**: switches, LEDs, IR receivers, displays, and connectors that
  mate from above. Each one needs a decision: a button, a light pipe, a
  window, a slot, or nothing. The fit check fails a switch or a connector
  sealed in; a lamp or display it only lists.

What the reader doesn't know:

- It keeps DNP parts. A footprint marked do-not-populate still gets a box
  and a height, so filter the `(attr ... dnp)` footprints out of the
  board, or skip their `parts_clear` misses.
- Any `H<n>`/`MH<n>` reference with a hole of 2 mm or more reads as a
  mount, even a through-hole part's large lead hole. Check `holes` and
  skip the false ones (`FIT = {"skip": {"hole_H3": "a lead hole, not a mount",
  "screw_H3": "a lead hole, not a mount"}}`).
- A part's box is its courtyard (else its fab outline, else its pads), so
  a connector whose courtyard is drawn generously sits in a box bigger
  than the body. Measure the body from the datasheet when the box decides
  a wall.
- The board is one flat slab of the board's thickness, so a rigid-flex
  board (or one bent in the enclosure) can't be modelled: skip
  `board_clear` and `board_gap` and check a real model of the bent board
  in a test of your own.

**Check the heights.** 3D models are often wrong. On the hifi Lite board,
the 470 µF cap's model is 7.8 mm tall but the real part is 13 mm, and the
EasyEDA STEP for the RCA jack sits 13.5 mm low. Put a datasheet number in a
`heights.json`:
`{"CONN-TH_XDJK-0271-1650": {"above": 27.0, "below": 2.9, "note": "..."}}`.
Keys can be a reference or a footprint name. This file is the same format
as hifi-receiver's `enclosure/heights.json`.

When `BOARD` is the `.kicad_pcb` itself, `mech build` and `mech fit` apply
heights as they read it: `--heights FILE` (repeatable), else the script's
`HEIGHTS = "heights.json"` (or a list; `[]` for none), else `heights.json`
and `<pcb>.heights.json` beside the script if they exist. A `board.json`
already holds its heights (`mech board --heights`); to correct one in
`build`, `board.set_height("J1", 3.26)`, before anything is cut.

## 2. Write the enclosure

```python
from mech.box import Tray

BOARD = "board.json"                 # or the .kicad_pcb, relative to this file
HEIGHTS = "heights.json"             # with a .kicad_pcb: optional height overrides
PRINT = {"lid": "flip"}              # turn parts for the bed (or (rx, ry, rz))
FIT = {"max_recess": {"J4": 6.0}}    # optional: fit.check keyword args

def build(board):
    t = Tray(board, wall=2.0, standoff=5.0, gap=0.6, top_clear=2.0)
    base = t.cut_ports(t.base())     # floor, walls, bosses, every port's opening
    base = t.window(base, "U9", "S") # an IR receiver seen from the front
    lid = t.cut_top(t.lid(), "D2", d=3.0)
    lid, btn = t.button(lid, "SW1")  # a printed plunger for a tact switch
    lid = t.vents(lid, (55, 30, 95, 50))  # slots over the amplifier
    return {"base": base, "lid": lid, "btn_SW1": btn}
```

**Keep-outs.** A radar, IR or light sensor (or a camera, a PIR's lens) needs
its field of view left open: `board.add_cone("fov", ref="U7", half_angle=40)`
in `build` (apex on the part's top, along +z; `axis="N"` for a side looker,
`length=` to stop it short, `through=["window"]` for a part printed clear),
or `board.add_keepout_box(...)`. `t.clear_keepout(lid, "fov")` cuts the
cone through a part, and the fit check's `keepout_fov` fails while any
other enclosure part is in it.
A straight-through keep-out (a beam with no spread) can't take
`half_angle=0`; give it a tiny angle such as `0.01`.

Something that isn't on the board but must fit inside the box (a heatsink,
a binding post's nut and lug, a second board and its parts) goes in as
`board.add_box(ref, x0, y0, z0, x1, y1, z1, what)` before you build round
it. The fit check then holds the plastic clear of it (`parts_clear`) and
it clear of the board's own parts (`added_parts_clear`). A part you make
yourself counts as added when its footprint starts with `enclosure:`
(`mech.kicad.ADDED`), as `add_box`'s do.

Return the parts **assembled**, in the board's frame; `mech build` turns
them for printing. `Tray` is one way to build the box: two parts, the board
screwed to bosses (pilot 2.5 mm for an M3 self-tapper in PETG, 4.0 for a
heat-set insert; the screw is the largest that isn't wider than the board's
hole, so a 3.0 mm hole takes an M3), walls that follow the board's outline, and a lid with a
locating lip that steps round tall parts.
`t.screws_from_below(base, lid)` swaps the self-tapper bosses for screws up
through the base and the board into pillars hanging from the lid, so four
screws clamp the board and hold the lid. `mech.box.teardrop(x, y, z, d,
length, axis)` is a horizontal hole with a 45° point on top, for a round
hole in a wall (a binding post, a round jack) that prints without support.
For a different shape (a sloped front, a panel-mount, a clamshell), use
`mech.box.block/rounded/cylinder` or plain build123d, and keep whatever
`Tray` helpers still fit. `examples/lite-main/enclosure.py` and
`examples/core/enclosure.py` are complete scripts. A part that overhangs
the board's edge (a module's antenna end) gets room with `t.pocket(base, ref)`;
a connector that does passes through the wall with `cut_ports` as it is.

**Bought parts.** Not every part is printed. `mech/bought.py` has an
extruded aluminium case with card guides, `Hammond1455(board, "1455J1201",
slot=1)` (numbers from Hammond's drawing; add a series the same way), with
`.shell()`, `.end_plates()` (or `t=1.6` for a PCB panel), `.bezel("W")`,
`.cut_ports(plate)` and `.parts()` for all of them, and `panel(board, "W")`,
a flat metal or PCB panel across one edge with its ports cut. Name what you
buy in the script, `BOUGHT = {"shell": "Hammond 1455J1201", ...}`: `mech
build` doesn't export, slice or print-check those parts, and does fit-check
them. A board in card guides has holes that hold nothing:
`FIT = {"skip": {"hole_*": "held by card guides", "screw_*": "held by card guides"}}`.

**Round ports.** SMA and BNC connectors (`kicad.ROUND`) get a round opening,
pointed on top so a wall prints upright (`Tray.cut_ports`, `bought.port_hole`).
Their plug is a 9.5 mm (SMA) or 14.6 mm (BNC) cylinder in the fit check.
The hole `port_hole` cuts is the plug's diameter plus the margin (about
10.1 mm for an SMA). An edge-launch SMA's 6.5 mm square flange falls
through that, so a plate meant to hold the jack can't. For a jack that
bolts to the plate, cut a thread-clearance hole (about 6.6 mm for
1/4-36) and set the plate so its inside face bears on the flange; the
plug then stays outside the wall and the `port_<ref>` check's cylinder
will report it as blocked, so skip that check with a note.

## 3. Build and check: `mech build`

Inside a Hive turn, `build`, `fit`, `score` and `test` wait for `hive agent
heavy`'s lease (the machine is shared; at most 10 minutes, then they run
anyway), so give the shell command a timeout to match. Where the hive has no
`heavy` op yet they run at once.

`mech build <enclosure.py> [-o DIR] [--no-render] [--no-slice]` writes these to `out/`
next to the script:

- `<part>.stl`, each part as printed.
- `enclosure.step`, the assembly plus the board as a slab, for Onshape or
  any other CAD.
- `board.json`, `fit.json`, and `fit.md`: the same report as a table, one
  row per check whose second cell is `pass` or `fail`, for a project's own
  tests to read.
- `slice.json`: each printed part sliced by a real slicer (below), also a
  table at the end of `fit.md`.
- PNG renders.

It exits 1 if a fit check fails. `mech fit <enclosure.py>` runs the check
alone. The checks:

| check | what it means |
|---|---|
| solid_<part> | the part is closed solids throughout. A surface or an open mesh overlaps everything by 0 mm³, so the checks below would pass it whatever it runs into |
| board_clear | the board slab touches nothing; a peg may stand in a mounting hole that is wider than it |
| board_gap | nothing comes within 0.1 mm of the board's edge (`FIT = {"min_gap": ...}`): a wall that only touches it passes board_clear, but a printed box won't take the board |
| parts_apart | base, lid and buttons don't overlap as assembled |
| parts_gap | no two parts are a dead fit: one pushed 0.1 mm (`min_gap`) sideways doesn't run into the other on both sides. A lid whose lip is as wide as the box passes parts_apart, but won't go in. Two pieces glued or pressed together on purpose: `"skip": {"parts_gap": "why"}` |
| heights_known | no part whose height the reader guessed (5 mm) decides anything: a port, whose opening is cut to it, or a part with plastic within 10 mm over the guess (surface parts up to 4 mm wide don't count). Give the datasheet's height in `heights.json` or with `board.set_height` |
| edge_parts | no part stands 2 mm or more past the board's edge without being a port: a jack or card slot under a name the reader doesn't know. Radio modules, whose antenna end stands out, and switches don't count. `board.add_port(ref)`, or skip it with the reason |
| lid_covers | from above, the lid's outline and the base's wall tops cover the base's whole plan: no strip left open over the cavity (holes cut into the lid don't count, nor a fit gap under 1 mm round a lid that drops inside the walls). Only with a `base` and a `lid` part; `FIT = {"lid": ..., "base": ...}` names others |
| added_parts_clear | what the script added with `board.add_box` doesn't sit inside one of the board's own parts or its leads. Only when something was added |
| parts_clear | no part's box, and no through-hole lead under the board, runs into the enclosure. A hit names the piece it runs into and where (`at_mm`) |
| measured | only there, and failed, when an overlap couldn't be worked out: no proof of a gap |
| port_<ref> | the plug's opening is clear straight out through the wall, and the face isn't recessed deeper than the plug can reach |
| reach_<ref> | a switch, button or encoder can be worked with the box closed: nothing is over it, or one separate printed piece is (a cap, a knob), within 1 mm of it and standing out past the case round it. One on the board's bottom is reached through the floor, one named right-angle at an edge, or one whose handle stands 0.5 mm or more past the board (a slide switch), through the wall. An encoder drawn as its body alone passes when a knob's bore, at least 3 mm deep, has its mouth within 20 mm of the body |
| plug_<ref> | a connector that mates from above (a vertical header or socket): a column the size of its plug, from the connector's top out through the lid, is clear. When the plug's size isn't known the column is the connector's own size, the check says `plug_known=False`, and the report names it under "Look at these". Jumpers (JP1) aren't judged: a shunt stays inside. Headers the lid covers on purpose take one line: `"skip": {"plug_*": "why"}` |
| hole_<ref> | the board is held under each mounting hole |
| goes_in, lid_goes_on | the board has a way from outside into the base, and the lid a way down over it: straight, along the board through an open end, or one edge first, tilted up to 32 degrees. `blocked` lists what stops it going straight, `tilt_deg` how far it leans. The other checks see only the shut case. `way: corner` (parts through walls on two sides that meet) passes with a note, because that move isn't worked out. A block under about a millimetre isn't seen, and nothing bends: for clips, `"skip": {"goes_in": "why"}`. Parts the script added (`board.add_box`, a second board) go into the base on their own: `goes_in` leaves them out and lists them as `not_moved`, and nothing says they get in. Only with a part of that name (`base`, `lid`) |
| board_rests | something solid is within 0.5 mm under the board, on both sides of its middle. Only when no hole_ check runs: a board with no holes, or `"skip": {"hole_*": "why"}`. It doesn't judge what holds the board down |
| screw_<ref> | a screw can go through each mounting hole: the axis under the board is open 2 mm down (a pilot or clearance hole), or a peg fills the hole |
| bed_<part> | the part as printed fits the bed (default 220 x 220 x 250 mm, a common small printer; give the customer's own with `FIT = {"bed": (256, 256, 256)}`) |
| overhang_<part> | turned as it prints (`PRINT`), no downward surface is steeper than 45 degrees from upright. A teardrop's 45-degree point passes; a horizontal round hole up to 7 mm across doesn't count |
| bridge_<part> | turned as it prints, every flat downward face (a port's top, a flange's underside) has wall going down from its edges: across a gap at most 15 mm (`max_bridge`), held from one side at most 1 mm out (`max_ledge`), and never from no side (it would start in mid-air) |
| wall_<part> | cut across every mm of height, no wall, rib or lip is thinner than two nozzle widths (0.8 mm for a 0.4 nozzle) |

The three print checks take `FIT = {"printing": {"nozzle": 0.6, "max_bridge": 20, ...}}`
(mech.printable.check's arguments). The `Tray` bricks print without
support as they come: an opening wider than `roof` (12 mm) gets 45-degree
shoulders over it, two openings or lip notches closer than `web` (1 mm) are
cut as one, a `pocket` inside the lid's outline runs up to the wall's top,
and a button's flange meets its cap on a 45-degree cone.

Two of your own cuts the checks won't catch: a pocket in the lid's
underside must not run over a lid pillar (it leaves the pillar hanging
from nothing) or under the lip (the lip then prints on air). The `wall_`
check reads engraved text and the sharp corners of a 45-degree dovetail as
thin walls; look at where it points before you thicken anything.

**Leaving a check out.** `FIT = {"skip": {"reach_SW1": "a reset, pressed with
the lid off"}}` takes a check's name, or a prefix with `*`, and why. The
report lists every one under "Not checked" with its reason (a plain list of
names works too, and reads "no reason given"). A switch meant to be closed in,
a tongue cut in the lid as a button (it reads as lid), and a header whose
cable stays inside the box each need one.

It also lists what is above each top-access part (open, lid, a button) and
each part's volume and solid PETG mass, which gives a material cost (PETG is
about $20/kg). The slicer's figures below are the real ones.

### What printing it costs: the slicer

`mech build` slices every printed STL with PrusaSlicer's CLI and reports,
per part and in total, the filament (grams, metres, cm3, cost at $25/kg),
the support material it had to add (`support_g`, `support_cm3`,
`support_share`) and the print time PrusaSlicer estimates. Support is
measured from the G-code itself (its support and support interface
extrusions), so `support_g = 0` means the part prints as it lies with none.
The geometry checks above are a fast guess; the slicer is the word: on
hifi-receiver's Lite enclosure every print check passes, and PrusaSlicer
still adds 3.5 g of support under the base and 0.2 g under each button.
Exact 45-degree roofs (a teardrop's point, a slot's roof) pass the
overhang check and can still get 0.4-1.6 g of support from the slicer;
a steeper 60-degree roof avoids that, but across a thin plate (2.4 mm) it
leaves a sliver the `wall_` check fails, so thicken the plate there.

The settings are `mech/slicer.ini`: the receiver's own (PETG, 0.4 mm nozzle,
0.2 mm layers, 4 perimeters, 20 % gyroid, auto support at 45 degrees) on an
MK4-sized machine's speeds and limits, on the bed `FIT` names if it names
one. An enclosure changes them with
PrusaSlicer's own option names, for every part or one:

```python
SLICE = {"fill_density": "15%", "lid": {"perimeters": 3}}
```

The slicer is PrusaSlicer 2.8.1 (its last Linux build), pinned by sha256 and
unpacked into `$MECH_HOME/prusaslicer-2.8.1` the first time it's needed
(about 100 MB to fetch, 120 MB kept; `mech slice --install` does it ahead).
`mech slice <part.stl ...>` slices STLs alone and prints the JSON.
`--no-slice` or `MECH_SLICE=0` skips it; with no network the build says it
skipped and goes on. A part takes from seconds to a minute.

The renders are hidden-line drawings. `iso.png` shows the assembly with the
lid lifted, `top.png` the top view, and `port-<edge>.png` one view per edge
with ports, where each connector (blue) should be framed by its opening.
Look at them: the checks only catch what they measure.

### Problems with their spots: `mech marks`

`mech marks PART.step [--rot X Y Z] [--nozzle MM] [-o FILE]` runs the wall,
overhang and bridge checks on one part and writes `PART.marks.json` next to
it, one row per problem: what is wrong, the measured value, the limit, and
where on the part (`at`, in the CAD's own mm, Z up). `level` is `stop` for a
problem that needs a change and `look` for one to look at. `--rot` turns the
part to the way it prints; the spots stay in the CAD's own position.

## Things to know

- Use PETG or ASA, not PLA, near anything warm (an amplifier's heatsink
  reaches 60-80 °C). Walls of 2 mm and a 5 mm standoff print well. Press fits
  and screw holes take their sizes from `FITS` (below), not numbers of your own.
- Port openings follow the plug, not the receptacle. A USB-C opening is at
  least 12.4 x 6.6 mm, so the overmold fits. A connector set back from the
  board edge adds that set-back to the recess. Tell the board's worker to
  move it to the edge rather than thinning the wall.
- A port's recess is measured from the outermost part on that side of
  the whole assembly, so a bezel standing proud of the plate or a mount
  foot adds to it. If the plate face is what matters, check its recess in
  a test of your own.
- The cavity follows the board's outline (Edge.Cuts) grown by `gap`, so a
  shaped board sits in a box of the same shape. Each wall, the lid and its lip
  are offsets of that plan. Convex corners round by the offset; concave ones
  stay sharp. `Tray(board, shape="box")` gives the old rounded rectangle round
  the outline's box, with `corner` as its radius. A `Tray` subclass that
  overrides `inner` (a gap per side) is a box by default, since the outline's
  plan can't follow it; asking it for `shape="outline"` is an error. The board's internal cutouts
  aren't in the plan. A part overhanging a shaped edge that isn't a port
  shows up in `parts_clear`.
- build123d's `Text()` can hang for minutes looking for fonts, so leave
  embossed labels out or give it a font file path.
- Other build123d (0.15) traps: `Cylinder(..., align=...)` wants `Align`
  values, not strings; a `Box` with a negative size raises
  `Standard_DomainError`; an extrude goes along the face's normal, so on
  `Plane.YZ`/`Plane.XZ` it can go the other way from what you expect, and
  it's safer to place a part by its bounding box than by the sketch
  plane's origin. A circle drawn as a polygon has its chords inside the
  radius: push the vertices out by 1/cos(step/2) when it must clear a
  round part.
- `mech.printable.check(part)` works on any build123d part, not only an
  enclosure from `mech build`: a printed fixture or jig that holds no
  board can use its overhang, bridge and wall results directly (plain
  build123d through `mech python`, with its own export).
- The machine is often loaded. One CAD build at a time, at `nice 19`, takes
  about 1 min for the Lite box.

## Clearances: the test-print coupon

Every clearance the bricks use comes from `mech/fits.json` (`from mech.fits
import FITS`): the lid lip's gap to the wall (`lip_gap`, per side), a
button's clearance in its hole (`button_clear`), an M3 screw's clearance
hole (`clear_d`), an M3 self-tapper's pilot (`pilot_d`), an M3 heat-set
insert's hole (`insert_d`: `Tray(board, pilot_d=FITS["insert_d"])`), and
the longest bridge the fit check passes (`max_bridge`). While
`"calibrated"` is `null` they are guesses no printer has checked.

`mech coupon [-o DIR]` makes the print that checks them: one 70 x 41 mm
plate, a plug (a lid's corner with its lip) and a pin (a button's cap),
about 20 minutes on the receiver's profile with no support. Each clearance
is cut at three to five sizes round the guess, smallest first, a dot
behind the smallest. It writes `coupon.stl`, `coupon.png` (a labelled map),
`coupon.md` (what to try and what to report, for the person) and the
slicer's time and grams. Printing it is the person's; hand them the folder.
When they say what fit (`lip 4, pilot 2, ...`), record it and commit
`mech/fits.json`:

    mech coupon --record lip=4 button=3 clear=2 pilot=2 insert=2 bridge=3 --note "MK4, PETG"

A test they didn't try stays as it was. If the loosest size was still
tight, or the tightest still loose, move that test's sizes in
`mech/coupon.py` and print it again. `MECH_FITS` names another fits file
for a second printer or material.

## Handing it to the person: Onshape

See [onshape.md](onshape.md). In short: STEP goes to Onshape as a new
document, with the person's API keys in the environment for that one run and
never in a file. Until they give keys, hand them `out/enclosure.step` and
the STLs.

## Test and score

- `mech test` runs the module's tests: the KiCad reader on a hand-written
  board, every fit check made to fail the way it should, the Onshape client
  against a fake server, every example's fit, the slicer's G-code reading,
  and PrusaSlicer itself on parts with and without support (those skip
  where no slicer is installed; CI installs it and sets MECH_NEED_SLICER). It prints its peak RSS
  and fails over 800 MB (`MECH_TEST_MB` moves the ceiling); a watcher stops
  the run the moment any of its processes crosses it, rather than letting it
  swap. One product enclosure peaks near 520 MB, 330 of it
  build123d/nanocct itself. `fit.check` runs Python's collector between its
  checks: a build123d 0.15 shape stays in memory until that runs.
- `mech score` is the mean of two halves, each 0-100: the corpus (`--corpus`
  alone), which measures the checks, and the product (`--product` alone),
  which keeps the real product in view. The corpus alone sat near its
  ceiling, written by mech's own authors, and the pin went ten commits
  stale without it moving; with the product half, a re-pin that brings a
  board nothing fits yet, or a tool change that breaks a product box, moves
  the score, and fixing either raises it. No pin counts the product as 0.
- `mech score --corpus` measures mech itself: how many real enclosure mistakes its
  fit check catches (mech/corpus.py). The corpus is five known-good boxes
  (examples/tiny on the tests' board, the lite-main stand-in, and the
  product's own Lite, Plus and Ultra as pinned, Ultra with ultra-front
  behind its front panel), and over twenty faults planted
  on each in code at run time: a port closed or at the bottom of a deep
  collar, a standoff short or off its hole, the screw hole left out, the
  lid short, a lid with no gap to the walls, a tall part whose height was
  only guessed, a jack past the edge the reader took for no port, a wall tight on the board, a rib into the board, the lid or
  floor into a part, two parts in each other, an added heatsink on a part,
  a switch sealed under the lid, a part longer than the bed, and beside a
  printed part on the bed an overhang, a long bridge, a ledge, an island in
  the air and a thin fin. Each names the check meant to catch it; it is
  caught when that check fails planted and passed clean. Every check
  failing on a clean base is a false alarm. The score is 100 x (caught -
  false alarms) / planted: a fault class with no check yet (the sealed
  switch) is missed, so a new check raises it, and one that cries wolf
  lowers it. New faults and bases go in mech/corpus.py (FAULTS, BASES); a
  base must be good by review, not only by passing.
- `mech score --product` grades the real product: hifi-receiver's boards and its own
  enclosures, pinned in `examples/product/` (pin.json says the sha;
  boards/<name>.json is each committed KiCad board as `mech board` read it
  there, with the product's enclosure/heights.json, or the product's own
  enclosure/<name>.board.json for a board it commits only that way, as
  Ultra's ultra-front). Every product mech script (an `enclosure/**/*.py`
  that defines build() and imports mech, itself or through a helper next
  to it, as plus.py and ultra.py do through core_box.py) is built on the
  board its BOARD names and fit-checked; it holds that board and every
  other pinned board whose board.json it reads. A board's grade is the
  mean of fit checks passed / fit checks over the enclosures holding it
  (core: Plus and Ultra; ultra-front: Ultra), else the module's stand-in
  `examples/<name>/enclosure.py`, else 0. The score is 100 x the boards'
  mean. The score's sandbox sees only this checkout, hence the pin.
- `mech pin $HIVE_PROJECTS/hifi-receiver-2 [--sha REV]` re-pins (default:
  the clone's HEAD; pass `--sha main`). Bump it on purpose, in a commit of
  its own: a new board scores 0 until it has a box that fits, which is the
  point. After a bump, fix the stand-ins or the tools until it is back.

## Be critical of the tools

When a brick, a check or the reader gets something wrong, fix it here: a
false port, a height the table gets wrong, a check that passed a box that
didn't fit. A board-local workaround is the failure mode. If the fix isn't
small, file it with `hive agent brief --project hive-mech`.
