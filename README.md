# hive-mech

A mechanical design module for [the Hive](https://github.com/ihsan-sa/hive), open-source software that runs a team of AI agents on your own computer. Agents use it to make parametric,
3D-printable enclosures in code, fitted to KiCad boards:

- read a board's outline, holes, part heights and edge connectors
  (`mech board`)
- build the enclosure in build123d with a few bricks (`mech.box`)
- export STL and STEP, render it, and check the fit (`mech build`)
- hand the STEP to Onshape once the person gives a key (`mech onshape`)
- calibrate its clearances with one 20-minute test print (`mech coupon`)
- list a part's print problems, each with its spot on the part, for the dash's
  3D view (`mech marks`)

How agents use it: [docs/README.md](docs/README.md). Onshape:
[docs/onshape.md](docs/onshape.md). Proof: the hifi receiver's own
enclosures (Lite, Plus, Ultra), pinned with its boards (lite-main, core,
ultra-front) in [examples/product](examples/product), each box passing
every fit check on the board it holds; the module's stand-ins
([examples/lite-main](examples/lite-main), [examples/core](examples/core))
box a board the product has no enclosure for.

    bin/mech test     # the module's tests
    bin/mech score    # mean of the two below; higher is better
    bin/mech score --corpus   # planted enclosure faults the fit check catches, minus false alarms
    bin/mech score --product  # every pinned product board, graded by the enclosures that hold it
