"""The Tray bricks and the fit check, on the tiny board: a good box passes,
and each way of getting it wrong is caught by the check meant for it."""
import pytest

from conftest import FIXTURES
from mech import fit
from mech.box import Tray, block, cylinder
from mech.kicad import read_board


@pytest.fixture(scope="module")
def board():
    return read_board(FIXTURES / "tiny.kicad_pcb")


# For the boxes below whose lid has no way to SW1, which are about something else.
NO_BUTTON = {"reach_SW1": "this box is about another check"}


def names_failing(report):
    return sorted(c["name"] for c in report["checks"] if not c["ok"])


def test_good_tray_passes(board):
    t = Tray(board)
    lid, btn = t.button(t.lid(), "SW1")
    r = fit.check(board, {"base": t.cut_ports(t.base()), "lid": lid, "btn": btn})
    assert names_failing(r) == [], fit.summary(r)
    assert {x["ref"]: x["under"] for x in r["top_access"]} == {"SW1": ["btn"]}


def test_uncut_port_fails(board):
    t = Tray(board)
    r = fit.check(board, {"base": t.base(), "lid": t.lid()}, skip=NO_BUTTON)
    assert names_failing(r) == ["port_J1"]


def test_port_cut_to_the_receptacle_only_fails_for_usb_c(board):
    # An opening just round the receptacle (no room for the plug's overmold).
    t = Tray(board)
    j = board.port("J1")
    u0, u1, z0, z1 = j.face
    base = t.base() - block(u0 - 0.3, 20, z0 - 0.3, u1 + 0.3, 40, z1 + 0.3)
    assert "port_J1" in names_failing(fit.check(board, {"base": base}))


def test_deep_recess_fails(board):
    t = Tray(board, gap=3.0)
    r = fit.check(board, {"base": t.cut_ports(t.base()), "lid": t.lid()}, skip=NO_BUTTON)
    assert names_failing(r) == ["port_J1"]
    r = fit.check(board, {"base": t.cut_ports(t.base()), "lid": t.lid()}, max_recess={"J1": 6.0}, skip=NO_BUTTON)
    assert names_failing(r) == []


def test_short_standoff_hits_leads(board):
    t = Tray(board, standoff=2.0)  # C1's leads stick out 2.5 mm
    r = fit.check(board, {"base": t.cut_ports(t.base()), "lid": t.lid()})
    assert "parts_clear" in names_failing(r)
    hit = next(c for c in r["checks"] if c["name"] == "parts_clear")
    assert [h["ref"] for h in hit["hits"]] == ["C1"]


def test_low_lid_hits_tall_part(board):
    t = Tray(board, top_clear=-3.0)
    r = fit.check(board, {"base": t.cut_ports(t.base()), "lid": t.lid()})
    assert "parts_clear" in names_failing(r)


def test_missing_bosses_and_small_bed(board):
    t = Tray(board)
    base = t.cut_ports(t.base())
    for h in board.holes:  # grind the bosses off
        base -= block(h.x - 5, h.y - 5, -t.standoff, h.x + 5, h.y + 5, 0.1)
    r = fit.check(board, {"base": base}, bed=(40, 40, 40))
    assert names_failing(r) == ["bed_base", "hole_H1", "hole_H2"]


def test_overlapping_parts_fail(board):
    t = Tray(board, top_clear=2.0)
    lid = t.lid()
    lid += block(10, 10, t.z_top - 1, 12, 12, t.z_top + 5)
    base = t.cut_ports(t.base()) + block(10, 10, t.z_top - 2, 12, 12, t.z_top + 1)
    r = fit.check(board, {"base": base, "lid": lid})
    assert "parts_apart" in names_failing(r)


def test_vents_and_window_cut_material(board):
    t = Tray(board)
    lid = t.lid()
    vented = t.vents(lid, (5, 5, 25, 15))
    assert vented.volume < lid.volume - 20
    floor = t.vents(t.base(), (10, 8, 20, 18), along="y", where="floor")
    assert floor.volume < t.base().volume - 5
    base = t.cut_ports(t.base())
    win = t.window(base, "SW1", "S")
    assert win.volume < base.volume
    assert fit.check(board, {"base": win, "lid": vented}, skip=NO_BUTTON)["ok"]


def l_shaped(board):
    """The tiny board with its NE corner (x > 40, y > 20) cut away."""
    import dataclasses
    return dataclasses.replace(board, outline=[[0, 0], [50, 0], [50, 20], [40, 20], [40, 30], [0, 30]])


def test_cavity_follows_a_shaped_outline(board):
    shaped = l_shaped(board)
    t = Tray(shaped)
    base, lid = t.cut_ports(t.base()), t.lid()
    r = fit.check(shaped, {"base": base, "lid": lid}, skip=NO_BUTTON)
    assert names_failing(r) == [], fit.summary(r)
    zs = (t.z_floor + 1, t.z_top - 1)
    wall = block(41.0, 24, zs[0], 42.4, 27, zs[1])  # just past the notch's W edge (x = 40)
    corner = block(44, 24, t.z_bottom - 1, 47, 27, t.z_top + t.lid_t + 1)  # well inside the cut-away
    assert (base & wall).volume > 0.99 * wall.volume  # the wall turns into the notch
    assert fit._overlap(base, corner) < fit.EPS and fit._overlap(lid, corner) < fit.EPS  # nothing over it
    boxed = Tray(shaped, shape="box")
    assert fit._overlap(boxed.base(), wall) < fit.EPS  # the bounding box left it hollow


def test_box_shape_still_builds(board):
    t = Tray(board, shape="box")
    r = fit.check(board, {"base": t.cut_ports(t.base()), "lid": t.lid()}, skip=NO_BUTTON)
    assert names_failing(r) == [], fit.summary(r)
    with pytest.raises(ValueError):
        Tray(board, shape="round")


def test_lid_short_of_the_cavity_fails(board):
    t = Tray(board)
    base = t.cut_ports(t.base())
    short = t.lid() - block(-10, -10, t.z_top - 10, 60, 5.0, t.z_top + 10)  # 5.6 mm missing at the S wall
    r = fit.check(board, {"base": base, "lid": short})
    assert names_failing(r) == ["lid_covers"], fit.summary(r)
    gap = next(c for c in r["checks"] if c["name"] == "lid_covers")
    assert gap["open_mm2"] > 100 and gap["where"][0][1] < 0 < gap["where"][0][3]


def test_lid_from_a_smaller_plan_fails(board):
    # The 10-28 core_box bug: the base built round a bigger cavity than the lid's.
    base = Tray(board, shape="box", gap=4.0).base()
    r = fit.check(board, {"base": base, "lid": Tray(board, shape="box").lid()})
    assert "lid_covers" in names_failing(r)


def test_lid_inside_the_walls_covers(board):
    # A plate dropped inside the walls with a 0.25 mm fit gap: the ring round it isn't a hole.
    t = Tray(board)
    plate = t.plan(-0.25, t.z_top - t.lid_t, t.z_top)
    r = fit.check(board, {"base": t.cut_ports(t.base()), "lid": t.vents(plate, (5, 5, 25, 15))})
    assert "lid_covers" not in names_failing(r), fit.summary(r)


def test_tray_with_its_own_inner_is_a_box(board):
    class Wide(Tray):
        @property
        def inner(self):
            w, h = self.board.size
            return (-0.6, -6.0, w + 0.6, h + 0.6)  # room in front of the S edge
    t = Wide(board)
    assert t.shape == "box"
    lid = t.lid()
    assert lid.bounding_box().min.Y < -7.9  # the lid reaches the moved S wall
    r = fit.check(board, {"base": t.cut_ports(t.base()), "lid": lid})
    assert "lid_covers" not in names_failing(r), fit.summary(r)
    with pytest.raises(ValueError):
        Wide(board, shape="outline")


def test_added_box_inside_a_part_fails(board):
    import copy
    b = copy.deepcopy(board)
    t = Tray(b)
    b.add_box("HS1", 33, 13, 10, 37, 17, 14, "heatsink over C1")  # C1 is 13 mm tall there
    b.add_box("NUT1", 41, 20, 2, 45, 23, 6, "a nut in free space")
    r = fit.check(b, {"base": t.cut_ports(t.base()), "lid": t.lid()})
    assert "added_parts_clear" in names_failing(r), fit.summary(r)
    c = next(c for c in r["checks"] if c["name"] == "added_parts_clear")
    assert c["clashes"] == [["HS1", "C1"]] and c["added"] == 2
    b.parts = [p for p in b.parts if p.ref != "HS1"]
    r = fit.check(b, {"base": t.cut_ports(t.base()), "lid": t.lid()})
    assert "added_parts_clear" not in names_failing(r), fit.summary(r)


def test_nothing_added_no_added_check(board):
    t = Tray(board)
    r = fit.check(board, {"base": t.cut_ports(t.base()), "lid": t.lid()})
    assert "added_parts_clear" not in [c["name"] for c in r["checks"]]


def test_screws_from_below_into_lid_pillars(board):
    t = Tray(board)
    base, lid = t.screws_from_below(t.cut_ports(t.base()), t.lid())
    r = fit.check(board, {"base": base, "lid": lid}, skip=NO_BUTTON)
    assert names_failing(r) == [], fit.summary(r)
    h = board.holes[0]
    pillar = block(h.x + 1.4, h.y - 0.5, 3.0, h.x + 2.6, h.y + 0.5, t.z_top - 1)  # in the pillar's wall
    assert (lid & pillar).volume > 0.99 * pillar.volume
    head = block(h.x - 2, h.y - 2, t.z_bottom - 0.5, h.x + 2, h.y + 2, t.z_bottom + 2.5)  # the counterbore
    assert fit._overlap(base, head) < fit.EPS


def test_teardrop_has_a_point_on_top():
    from mech.box import teardrop
    for axis in ("x", "y"):
        d = teardrop(0, 0, 0, 4.0, 10, axis=axis)
        bb = d.bounding_box()
        assert abs(bb.max.Z - 2.0 * 2 ** 0.5) < 0.01 and abs(bb.min.Z + 2.0) < 0.01
        assert abs(d.volume - (3.14159 * 4 + 2.0 ** 2 - 3.14159 * 4 / 4) * 10) < 1.0


def test_fit_md_has_a_pass_or_fail_row_per_check(board):
    import copy
    b = copy.deepcopy(board)
    t = Tray(b)
    b.add_box("HS1", 33, 13, 10, 37, 17, 14, "heatsink over C1")
    r = fit.check(b, {"base": t.cut_ports(t.base()), "lid": t.lid()})
    md = fit.markdown(r, "tiny")
    rows = [line.strip().strip("|").split("|") for line in md.splitlines() if line.startswith("| ")]
    got = {c[0].strip(): c[1].strip() for c in rows[1:]}
    assert got == {c["name"]: "pass" if c["ok"] else "fail" for c in r["checks"]}
    assert got["added_parts_clear"] == "fail" and all(len(c) == 3 for c in rows)
    assert any(n.startswith("hole_") for n in got) and "some fail" in md


def test_wall_tight_on_the_board_fails_board_gap(board):
    t = Tray(board)
    base = t.cut_ports(t.base())
    w = max(p[0] for p in board.outline)
    pad = block(w, 8, 0.0, w + 3, 12, board.thickness)  # touches the E edge: no overlap, no gap
    r = fit.check(board, {"base": base + pad, "lid": t.lid()}, skip=NO_BUTTON)
    assert names_failing(r) == ["board_gap"], fit.summary(r)
    r = fit.check(board, {"base": base + pad, "lid": t.lid()}, min_gap=0.0, skip=NO_BUTTON)
    assert "board_gap" not in names_failing(r)


def test_boss_without_a_screw_hole_fails_screw(board):
    t = Tray(board)
    base = t.cut_ports(t.base())
    h = board.holes[0]
    r = fit.check(board, {"base": base + cylinder(h.x, h.y, -4, 0, 2.0), "lid": t.lid()}, skip=NO_BUTTON)
    assert names_failing(r) == [f"screw_{h.ref}"], fit.summary(r)
    peg = cylinder(h.x, h.y, -4, board.thickness + 1, 2.0)  # a locating peg through the hole
    r = fit.check(board, {"base": base + peg, "lid": t.lid()}, skip=NO_BUTTON)
    assert f"screw_{h.ref}" not in names_failing(r), fit.summary(r)
    assert "board_clear" not in names_failing(r), fit.summary(r)   # it's in the hole, not the board
    tight = cylinder(h.x, h.y, -4, board.thickness + 1, h.drill)  # as wide as the hole: it won't go in
    assert "board_clear" in names_failing(fit.check(board, {"base": base + tight, "lid": t.lid()}, skip=NO_BUTTON))
    fat = cylinder(h.x, h.y, -4, board.thickness + 1, h.drill + 1.0)  # wider than the hole: into the board
    assert "board_clear" in names_failing(fit.check(board, {"base": base + fat, "lid": t.lid()}, skip=NO_BUTTON))


def test_only_runs_the_named_checks(board):
    t = Tray(board)
    r = fit.check(board, {"base": t.base(), "lid": t.lid()}, only={"port_J1", "lid_covers"})
    assert sorted(c["name"] for c in r["checks"]) == ["lid_covers", "port_J1"]
    assert names_failing(r) == ["port_J1"]


def test_screw_for_reads_the_drill():
    from mech.box import screw_for
    assert [screw_for(d) for d in (1.2, 2.2, 2.7, 3.2, 3.5, 4.3, 6.5)] == [1.6, 2.0, 2.5, 3.0, 3.0, 4.0, 6.0]
    # A hole drilled at a screw's own size is for that screw (a 3.0 mm hole for M3), one under it isn't.
    assert [screw_for(d) for d in (2.0, 2.5, 2.997, 3.0, 4.0)] == [2.0, 2.5, 3.0, 3.0, 4.0]
    assert [screw_for(d) for d in (2.9, 2.4)] == [2.5, 2.0]


def test_a_3mm_hole_gets_an_m3_case(board):
    """An M3 screw goes through the base from below and bites the lid's post."""
    import copy
    from mech.fits import FITS
    b = copy.deepcopy(board)
    for h in b.holes:
        h.drill, h.pad = 3.0, 0.0
    t = Tray(b)
    assert all(t.pilot(h) == FITS["pilot_d"] for h in b.holes)
    base, lid = t.screws_from_below(t.base(), t.lid())
    for h in b.holes:
        screw = cylinder(h.x, h.y, t.z_bottom - 1, 0.0, 3.0)
        assert fit._overlap(base, screw) < fit.EPS


def test_pilot_follows_the_holes_screw(board):
    import copy
    from mech.fits import FITS
    b = copy.deepcopy(board)
    m2, m4 = b.holes[0], b.holes[1]
    m2.drill, m2.pad = 2.2, 0.0
    m4.drill, m4.pad = 4.3, 0.0
    t = Tray(b)
    assert t.pilot(m2) == round(FITS["pilot_d"] * 2 / 3, 2) and t.pilot(m4) == round(FITS["pilot_d"] * 4 / 3, 2)
    assert t.boss(m4) >= t.pilot(m4) + 4.5
    base = t.base()
    for h in (m2, m4):
        z = t.z_floor - 1.0
        hole = cylinder(h.x, h.y, z, z + 0.5, t.pilot(h) - 0.1)   # the pilot is open...
        rim = cylinder(h.x, h.y, z, z + 0.5, t.pilot(h) + 0.4) - cylinder(h.x, h.y, z - 1, z + 1, t.pilot(h) + 0.1)
        assert fit._overlap(base, hole) < fit.EPS
        assert (base & rim).volume > 0.99 * rim.volume              # ...and no wider
    for h in board.holes:                                            # an M3 board is unchanged
        assert screw_for_m3(h) and Tray(board).pilot(h) == FITS["pilot_d"]


def screw_for_m3(h):
    from mech.box import screw_for
    return screw_for(h.drill) == 3.0


def test_keepout_cone_through_the_lid(board):
    import copy
    b = copy.deepcopy(board)
    k = b.add_cone("c1_fov", ref="C1", half_angle=20)
    c1 = b.part("C1")
    assert k.apex[2] == pytest.approx(c1.z[1]) and k.axis == [0, 0, 1] and k.r0 > 0
    t = Tray(b)
    base, lid = t.cut_ports(t.base()), t.lid()
    r = fit.check(b, {"base": base, "lid": lid}, skip=NO_BUTTON)
    assert names_failing(r) == ["keepout_c1_fov"]
    ko = next(c for c in r["checks"] if c["name"] == "keepout_c1_fov")
    assert list(ko["blocked_by"]) == ["lid"]
    # a clear window may sit in it; or the lid gets the cone cut through it
    b.keepouts[0].through = ["lid"]
    assert names_failing(fit.check(b, {"base": base, "lid": lid}, skip=NO_BUTTON)) == []
    b.keepouts[0].through = []
    lid = t.clear_keepout(lid, "c1_fov")
    assert names_failing(fit.check(b, {"base": base, "lid": lid}, skip=NO_BUTTON)) == []
    # a narrower hole than the cone fans out to is still in its way
    narrow = t.lid() - cylinder(c1.x, c1.y, t.z_top - 5, t.z_top + 5, 2 * k.r0)
    assert names_failing(fit.check(b, {"base": base, "lid": narrow}, skip=NO_BUTTON)) == ["keepout_c1_fov"]


def test_keepout_side_cone_and_box_round_trip(board, tmp_path):
    import copy
    from mech.kicad import load
    b = copy.deepcopy(board)
    j1 = b.part("J1")
    b.add_cone("j1_out", ref="J1", axis="N", half_angle=5, length=10)
    assert b.keepouts[0].apex[1] == pytest.approx(j1.bbox[3])
    b.add_keepout_box("finger", 0, 0, 20, 5, 5, 30, note="reach")
    t = Tray(b)
    base = t.base()   # no port cut: the wall in front of J1 blocks its cone
    r = fit.check(b, {"base": base, "lid": t.lid()}, only={"keepout_j1_out", "keepout_finger"})
    assert names_failing(r) == ["keepout_j1_out"]
    p = tmp_path / "b.json"
    p.write_text(b.to_json())
    back = load(p)
    assert [k.name for k in back.keepouts] == ["j1_out", "finger"] and back.keepouts[1].box[2] == 20


def test_lid_lip_clears_a_wide_plugs_opening(board):
    """With low parts, the lid's lip comes down past a USB-C opening's top:
    the plug (12.4 wide) is wider than the receptacle the lip was notched
    over, so the lip is notched over the port's opening too."""
    import copy
    b = copy.deepcopy(board)
    for p in b.parts:
        if p.side == "top" and p.ref != "J1":
            p.z[1] = min(p.z[1], 4.0)
    t = Tray(b)
    _, _, _, _, z1, _, _ = t.opening(b.port("J1"))
    assert z1 > t.z_top - t.lip[0]           # the case this is about
    lid = t.lid()
    r = fit.check(b, {"base": t.cut_ports(t.base()), "lid": lid}, skip=NO_BUTTON)
    assert names_failing(r) == [], fit.summary(r)
    # and the notch leaves no sliver of lip on the inside
    from mech import printable
    assert printable.check(lid)["wall"]["ok"]


def test_top_access_of_a_bottom_part_looks_down(board):
    """A bottom-side LED is seen through the floor: open below it, not above."""
    import copy
    from mech.kicad import Part
    b = copy.deepcopy(board)
    b.parts.append(Part("LED9", "led", "LED_0603", "bottom", 10.0, 10.0, 0.0, [9.0, 9.5, 11.0, 10.5],
                        [-0.8, 0.0], "table", False))
    b.top_access.append("LED9")
    t = Tray(b)
    base, lid = t.cut_ports(t.base()), t.lid()
    under = {x["ref"]: x["under"] for x in fit.check(b, {"base": base, "lid": lid})["top_access"]}
    assert under["LED9"] == ["base"]
    base -= cylinder(10.0, 10.0, t.z_bottom - 1, -0.5, 2.0)
    under = {x["ref"]: x["under"] for x in fit.check(b, {"base": base, "lid": lid})["top_access"]}
    assert under["LED9"] == []


def test_round_port_past_the_case_checks(board):
    """A round port (an SMA) whose face is out past the case's walls: its
    column starts beyond the case, so it passes instead of crashing."""
    import copy
    from dataclasses import replace
    b = copy.deepcopy(board)
    t = Tray(b)
    far = max(abs(v) for v in t.outer) + 5.0   # past every side of the case
    b.ports = [replace(p, kind="sma", plane=far, edge="N", face=[20.0, 26.0, 1.6, 7.6]) for p in b.ports[:1]]
    r = fit.check(b, {"base": t.base(), "lid": t.lid()}, only={f"port_{b.ports[0].ref}"})
    c = [x for x in r["checks"] if x["name"] == f"port_{b.ports[0].ref}"][0]
    assert c["ok"], c


def test_top_access_part_taller_than_the_case(board):
    """A part reached from above (or below, on the board's bottom) that stands
    well out of the case has nothing over it: no crash, and open."""
    import copy
    b = copy.deepcopy(board)
    t = Tray(b)
    base, lid = t.base(), t.lid()
    top = lid.bounding_box().max.Z
    ref = b.top_access[0]
    p = b.part(ref)
    p.z = [b.thickness, top + 5.0]
    u = copy.deepcopy(p)
    u.ref, u.side, u.z = "LED9", "bottom", [t.z_bottom - 5.0, 0.0]
    b.parts.append(u)
    b.top_access = [ref, "LED9"]
    r = fit.check(b, {"base": base, "lid": lid})
    assert {x["ref"]: x["under"] for x in r["top_access"]} == {ref: [], "LED9": []}


# --- reach_<ref> and plug_<ref>: the way in from outside ---------------------

def check_of(report, name):
    return next(c for c in report["checks"] if c["name"] == name)


def with_part(board, ref, footprint, bbox, z, side="top"):
    import copy
    from mech.kicad import Part
    b = copy.deepcopy(board)
    b.parts.append(Part(ref, "", footprint, side, (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2, 0.0, list(bbox),
                        list(z), "table", False))
    b.top_access.append(ref)
    return b


def test_switch_sealed_under_the_lid_fails(board):
    t = Tray(board)
    base = t.cut_ports(t.base())
    r = fit.check(board, {"base": base, "lid": t.lid()})
    assert names_failing(r) == ["reach_SW1"] and not r["ok"]
    assert check_of(r, "reach_SW1")["under"] == ["lid"]
    assert "FAIL reach_SW1" in fit.summary(r) and "| reach_SW1 | fail |" in fit.markdown(r)
    # the same with a hole over it, and with the box open
    r = fit.check(board, {"base": base, "lid": t.cut_top(t.lid(), "SW1", d=6.0)})
    assert r["ok"] and check_of(r, "reach_SW1")["way_out"] == "open"
    assert fit.check(board, {"base": base}, only={"reach_SW1"})["ok"]


def test_a_button_has_to_meet_its_switch_and_come_out(board):
    t = Tray(board)
    base = t.cut_ports(t.base())
    lid, btn = t.button(t.lid(), "SW1")

    def reach(**parts):
        return check_of(fit.check(board, {"base": base, **parts}, only={"reach_SW1"}), "reach_SW1")

    good = reach(lid=lid, btn=btn)
    assert good["ok"] and good["way_out"] == "btn" and good["play_mm"] <= 1.0 and good["stands_out_mm"] > 0.5
    top = board.part("SW1").z[1]
    bb = btn.bounding_box()
    # its stem 3 mm short of the switch
    short = btn - block(bb.min.X - 1, bb.min.Y - 1, bb.min.Z - 1, bb.max.X + 1, bb.max.Y + 1, top + 3.0)
    r = reach(lid=lid, btn=short)
    assert not r["ok"] and r["play_mm"] == pytest.approx(3.0, abs=0.05)
    # its top cut level with the lid: nothing to press
    flush = btn - block(bb.min.X - 1, bb.min.Y - 1, t.z_top + t.lid_t, bb.max.X + 1, bb.max.Y + 1, bb.max.Z + 1)
    assert not reach(lid=lid, btn=flush)["ok"]
    # a solid lid over the button
    assert not reach(lid=t.lid(), btn=btn)["ok"]
    # a second button beside it, as tall, isn't the case round it
    assert reach(lid=lid, btn=btn, btn2=pos_x(btn, bb.size.X + 0.5))["ok"]


def test_a_knob_over_an_encoder_drawn_without_its_shaft(board):
    """An encoder cut down to its body, so the shaft can run up the knob's
    bore: the knob's mouth has to be within the shaft's reach, and the bore
    deep enough to hold it. A button that far off its switch still fails."""
    b = with_part(board, "SW9", "Rotary_Encoder:RotaryEncoder_Alps_EC11E", (8.0, 12.0, 18.0, 22.0), (1.6, 8.2))
    b.parts = [p for p in b.parts if p.ref == "SW9" or not (p.x > 7 and p.x < 19 and p.y > 11 and p.y < 23)]
    t = Tray(b)
    x, y, top = 13.0, 17.0, t.z_top + t.lid_t
    lid = t.lid() - cylinder(x, y, 0, 60, 12.4)

    def reach(knob, board=b):
        return check_of(fit.check(board, {"base": t.base(), "lid": lid, "knob": knob}, only={"reach_SW9"}), "reach_SW9")

    def knob(mouth, bore):
        k = cylinder(x, y, 8.2 + mouth, 60.0, 11.0) + cylinder(x, y, max(top + 1.0, 8.2 + mouth), 60.0, 20.0)
        return k - cylinder(x, y, 0.0, 8.2 + mouth + bore, 6.2)

    r = reach(knob(6.4, 12.0))
    assert r["ok"] and r["shaft_mm"] == pytest.approx(6.4, abs=0.05) and r["bore_mm"] == pytest.approx(12.0, abs=0.05)
    assert not reach(knob(6.4, 0.0))["ok"]      # no bore: nothing takes the shaft
    assert not reach(knob(25.0, 12.0))["ok"]    # past the shaft's end
    push = with_part(board, "SW9", "Button_Switch_THT:SW_PUSH_6mm", (8.0, 12.0, 18.0, 22.0), (1.6, 8.2))
    assert not reach(knob(6.4, 12.0), push)["ok"]


def pos_x(shape, dx):
    from build123d import Pos
    return Pos(dx, 0, 0) * shape


def test_a_half_of_the_case_is_no_button(board):
    """A two-part case whose halves have names of their own: the top half
    lies close over the switch, and it is the case, not a cap."""
    t = Tray(board)
    r = fit.check(board, {"bottom": t.cut_ports(t.base()), "cover": t.lid()}, only={"reach_SW1"})
    assert not r["ok"]


def test_switch_on_the_bottom_and_one_through_the_wall(board):
    b = with_part(board, "SW9", "Button_Switch_SMD:SW_SPST_B3U", (9.0, 9.0, 12.0, 12.0), (-1.5, 0.0), "bottom")
    t = Tray(b)
    base, lid = t.cut_ports(t.base()), t.lid()
    parts = {"base": base, "lid": lid}
    assert not fit.check(b, parts, only={"reach_SW9"})["ok"]
    parts["base"] = base - cylinder(10.5, 10.5, t.z_bottom - 1, -0.5, 3.0)
    assert fit.check(b, parts, only={"reach_SW9"})["ok"]
    # A right-angle button at the W edge is pressed through the wall: a hole over it is no way in.
    b = with_part(board, "SW8", "Button_Switch_SMD:SW_Tactile_RightAngle", (0.0, 14.0, 4.0, 20.0), (1.6, 5.0))
    t = Tray(b)
    base, lid = t.cut_ports(t.base()), t.lid() - cylinder(2.0, 17.0, 0, 40, 4.0)
    assert not fit.check(b, {"base": base, "lid": lid}, only={"reach_SW8"})["ok"]
    base -= block(-20, 15.0, 1.8, 0.0, 19.0, 4.8)
    assert fit.check(b, {"base": base, "lid": lid}, only={"reach_SW8"})["ok"]


def test_a_slide_switch_whose_handle_passes_the_edge_is_worked_through_the_wall(board):
    """Its footprint isn't named right-angle: the handle past the board says it."""
    def reach(x0, slot, name="aiee:SW-TH_MSK12C02"):
        b = with_part(board, "SW8", name, (x0, 13.0, x0 + 6.0, 21.0), (1.6, 5.1))
        t = Tray(b)
        base = t.cut_ports(t.base())
        if slot:
            base -= block(-20, 12.4, 1.4, 0.0, 21.6, 5.5)
        return check_of(fit.check(b, {"base": base, "lid": t.lid()}, only={"reach_SW8"}), "reach_SW8")

    assert reach(-0.75, slot=True)["ok"]
    assert reach(-0.75, slot=False)["under"] == ["base"]    # no slot: shut in by the wall
    assert reach(0.0, slot=True)["under"] == ["lid"]        # level with the board: worked from above


def test_leds_are_listed_not_judged(board):
    b = with_part(board, "LED9", "LED_SMD:LED_0603_1608Metric", (9.0, 9.5, 11.0, 10.5), (1.6, 2.4))
    t = Tray(b)
    r = fit.check(b, {"base": t.cut_ports(t.base()), "lid": t.lid()}, skip=NO_BUTTON)
    assert r["ok"] and {"ref": "LED9", "open_above": False, "under": ["lid"]} in r["top_access"]
    assert not any("LED9" in c["name"] for c in r["checks"])


def test_connector_facing_up_needs_its_plugs_room(board):
    b = with_part(board, "J9", "Connector_PinSocket_2.54mm:PinSocket_1x04_P2.54mm_Vertical",
                  (8.0, 8.0, 19.2, 11.0), (1.6, 10.1))
    t = Tray(b)
    base = t.cut_ports(t.base())

    def plug(lid):
        r = fit.check(b, {"base": base, "lid": lid}, skip=NO_BUTTON)
        return check_of(r, "plug_J9"), r

    c, r = plug(t.lid())
    assert names_failing(r) == ["plug_J9"] and list(c["blocked_by"]) == ["lid"] and c["plug_mm"] == [10.16, 2.54]
    c, _ = plug(t.lid() - cylinder(13.6, 9.5, 0, 40, 3.0))      # a hole, but not the plug's
    assert not c["ok"]
    c, r = plug(t.lid() - block(8.2, 8.0, 0, 19.0, 11.0, 40))
    assert c["ok"] and r["ok"] and r["notes"] == []


def test_a_plug_of_unknown_size_is_named(board):
    b = with_part(board, "J9", "Connector_JST:JST_XH_B4B-XH-A_1x04_P2.50mm_Vertical",
                  (8.0, 8.0, 21.0, 14.0), (1.6, 8.6))
    t = Tray(b)
    lid = t.lid() - block(8.0, 8.0, 0, 21.0, 14.0, 40)
    r = fit.check(b, {"base": t.cut_ports(t.base()), "lid": lid}, skip=NO_BUTTON)
    c = check_of(r, "plug_J9")
    assert c["ok"] and c["plug_known"] is False
    assert len(r["notes"]) == 1 and r["notes"][0].startswith("plug_J9: no plug size known")
    assert "plug_J9: no plug size known" in fit.summary(r) and "## Look at these" in fit.markdown(r)


def test_every_skip_is_listed_with_its_reason(board):
    t = Tray(board)
    parts = {"base": t.cut_ports(t.base()), "lid": t.lid()}
    r = fit.check(board, parts, printed=parts,
                  skip={"reach_SW1": "a reset nobody should press", "wall_*": "", "hole_H7": "typo"})
    assert {s["name"]: (s["reason"], s["checks"]) for s in r["skipped"]} == {
        "reach_SW1": ("a reset nobody should press", ["reach_SW1"]),
        "wall_*": ("no reason given", ["wall_base", "wall_lid"]), "hole_H7": ("typo", [])}
    assert not any(c["name"].startswith(("wall_", "reach_")) for c in r["checks"])
    assert "- reach_SW1: a reset nobody should press\n" in fit.markdown(r)
    assert "skip hole_H7: typo (no such check ran)" in fit.summary(r)
    r = fit.check(board, parts, skip=["reach_SW1"])            # the short form still works
    assert r["ok"] and r["skipped"][0]["reason"] == "no reason given"


def test_what_counts_as_a_switch():
    from mech.kicad import Part, is_encoder, is_switch, plugs_from_above

    def part(ref, fp):
        return Part(ref, "", fp, "top", 0, 0, 0, [0, 0, 6, 6], [1.6, 5], "table", False)

    for ref, fp in (("SW1", "aiee:SW-TH_EC11E1820402"), ("S1", "x:TS-1187A"), ("U3", "x:Button_Tactile_6mm"), ("ENC1", "x:EC11")):
        assert is_switch(part(ref, fp)), fp
    for ref, fp in (("LED1", "aiee:LED-SMD_L1.6"), ("U9", "aiee:OPTO-TH_IRM-3638T"), ("RV1", "x:Potentiometer_3296"),
                    ("DS1", "x:OLED_128x64"), ("TP1", "x:Contact_Pad"), ("LCD1", "x:LCD_1602")):
        assert not is_switch(part(ref, fp)), fp
    for fp in ("aiee:SW-TH_EC11E1820402", "Rotary_Encoder:RotaryEncoder_Alps_EC11E", "x:EC11"):
        assert is_encoder(part("SW1", fp)), fp
    assert not is_encoder(part("SW1", "aiee:SW-SMD_4P-L5.1-W5.1"))
    assert not plugs_from_above(part("LED1", "LED_THT:LED_D5.0mm_Vertical"))
    assert plugs_from_above(part("J1", "Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical"))
    assert not plugs_from_above(part("JP1", "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"))  # a jumper


def _shell(part):
    """part as an open mesh reads in: its faces, no solid."""
    from build123d import Shell
    return Shell(part.faces())


def test_an_open_mesh_does_not_read_as_no_clash(board):
    t = Tray(board)
    # a slab right through the board: as a solid it clashes, as a surface every overlap is 0
    slab = block(-3, -3, 0, 53, 33, 3)
    assert "board_clear" in names_failing(fit.check(board, {"base": slab}, only={"board_clear"}))
    r = fit.check(board, {"base": _shell(slab)}, only={"board_clear", "solid_base"})
    assert names_failing(r) == ["solid_base"]
    assert "no solid" in next(c for c in r["checks"] if c["name"] == "solid_base")["why"]
    r = fit.check(board, {"base": t.base()}, only={"solid_base"})
    assert r["ok"] and r["checks"][0]["solids"] == 1


def test_loose_faces_beside_a_solid_fail(board):
    from build123d import Compound
    mixed = Compound(children=[Tray(board).base(), _shell(block(5, 5, 0, 9, 9, 1))])
    r = fit.check(board, {"base": mixed}, only={"solid_base"})
    assert "belong to no solid" in r["checks"][0]["why"]


def test_an_overlap_that_cannot_be_worked_out_fails(board):
    class Broken:
        def __init__(self, part):
            self.part = part

        def __getattr__(self, name):
            return getattr(self.part, name)

        def __rand__(self, other):
            raise RuntimeError("boolean gave up")

        __and__ = __rand__
    part = Broken(block(60, 60, 0, 61, 61, 1))
    with pytest.raises(Exception):
        part & part
    fit._FAILED.clear()
    assert fit._overlap(part, part) == 0.0 and fit._FAILED == ["RuntimeError: boolean gave up"]
    r = fit.check(board, {"base": Tray(board).base()}, only={"board_clear"})   # the last run's failure isn't this one's
    assert r["ok"]


def test_a_failed_boolean_fails_the_report(board, monkeypatch):
    def gave_up(a, b):
        fit._FAILED.append("RuntimeError: boolean gave up")
        return 0.0
    monkeypatch.setattr(fit, "_overlap", gave_up)
    r = fit.check(board, {"base": Tray(board).base()}, only={"board_clear"})
    assert names_failing(r) == ["measured"] and not r["ok"]


def _without_holes(board):
    import copy
    b = copy.deepcopy(board)
    b.holes = []
    return b


def test_a_board_without_holes_needs_something_under_it(board):
    b = _without_holes(board)
    walls = block(-3, -3, -5, 53, 33, 10) - block(-1, -1, -4, 51, 31, 11)   # an open box: the board would drop to its floor
    only = {"board_rests"}
    assert names_failing(fit.check(b, {"base": walls}, only=only)) == ["board_rests"]
    ledges = walls + block(-1, -1, -4, 1, 31, 0) + block(49, -1, -4, 51, 31, -0.2)
    assert fit.check(b, {"base": ledges}, only=only)["ok"]
    one_side = walls + block(-1, -1, -4, 1, 31, 0)
    r = fit.check(b, {"base": one_side}, only=only)
    assert names_failing(r) == ["board_rests"] and r["checks"][0]["under_mm2"] > 0   # held, and tips off
    post = walls + cylinder(25, 15, -4, 0, 6)
    assert fit.check(b, {"base": post}, only=only)["ok"]


def test_holes_that_hold_nothing_leave_board_rests(board):
    t = Tray(board)
    parts = {"base": t.cut_ports(t.base()), "lid": t.lid()}
    names = [c["name"] for c in fit.check(board, parts, skip=NO_BUTTON)["checks"]]
    assert "board_rests" not in names and "hole_H1" in names
    r = fit.check(board, parts, skip={**NO_BUTTON, "hole_*": "card guides"})
    assert "board_rests" in [c["name"] for c in r["checks"]] and r["ok"]


def test_the_total_says_what_was_skipped(board):
    t = Tray(board)
    parts = {"base": t.cut_ports(t.base()), "lid": t.lid()}
    r = fit.check(board, parts, skip={**NO_BUTTON, "screw_*": "glued"})
    assert fit.summary(r).splitlines()[-1].endswith("checks pass, 3 skipped (not checked)")
    assert "checks pass, 3 skipped (not checked)." in fit.markdown(r)
    r = fit.check(board, {"base": t.base()}, only={"board_clear"})
    assert fit.summary(r).splitlines()[-1] == "fit: 1/1 checks pass"


def test_parts_clear_names_the_piece_and_the_place(board):
    p = next(p for p in board.parts if p.ref == "C1")
    x, y = (p.bbox[0] + p.bbox[2]) / 2, (p.bbox[1] + p.bbox[3]) / 2
    bar = block(x - 1, y - 1, p.z[1] - 1, x + 1, y + 1, p.z[1] + 5)
    r = fit.check(board, {"base": Tray(board).base(), "lid": bar}, only={"parts_clear"})
    hit = r["checks"][0]["hits"][0]
    assert hit["ref"] == "C1" and list(hit["parts"]) == ["lid"]
    assert hit["at_mm"] == pytest.approx([x, y, p.z[1] - 0.5], abs=0.11)


def test_screws_from_below_leaves_a_wall_round_the_head(board):
    from mech import printable
    t = Tray(board)
    base, lid = t.screws_from_below(t.base(), t.lid())
    assert printable.check(base)["wall"]["ok"], printable.check(base)["wall"]


def test_a_part_with_no_height_still_draws(board, tmp_path):
    from mech.render import render
    t = Tray(board)
    b = with_part(board, "X9", "lib:FLAT", [5, 5, 8, 8], [1.6, 1.6])
    render(b, {"base": t.base()}, tmp_path / "r", views=["top"])
    assert list((tmp_path / "r").glob("*.png"))


def _box(board, **kw):
    t = Tray(board, **kw)
    return {"base": t.cut_ports(t.base()), "lid": t.lid()}


def test_a_lid_with_no_gap_fails(board):
    for gap, want in ((0.0, ["parts_gap"]), (0.25, [])):
        r = fit.check(board, _box(board, lip=(3.0, 1.2, gap)), skip=NO_BUTTON)
        assert names_failing(r) == want, fit.summary(r)
    # A flange that rests on one side has play the other way: not tight.
    a, b = block(0, 0, 0, 10, 10, 10), block(10, 0, 0, 20, 10, 10)
    assert fit._tight({"a": a, "b": b}, 0.1) == []


def test_a_guessed_height_that_matters_fails(board):
    import copy
    parts = _box(board)
    b = copy.deepcopy(board)
    c1 = b.part("C1")          # 11.5 mm tall; read as the 5 mm guess it would pass under any lid
    c1.z, c1.height_from = [1.6, 6.6], "guess"
    r = fit.check(b, parts, skip=NO_BUTTON)
    assert names_failing(r) == ["heights_known"]
    assert [g["ref"] for g in next(c for c in r["checks"] if c["name"] == "heights_known")["guessed"]] == ["C1"]
    parts_open = {"base": parts["base"]}      # nothing over it: the guess decides nothing
    assert names_failing(fit.check(b, parts_open, only={"heights_known"})) == []
    b = copy.deepcopy(board)
    b.part("J1").height_from = "guess"        # a port's opening is cut round its height
    assert names_failing(fit.check(b, parts, only={"heights_known"})) == ["heights_known"]


def test_an_open_base_gets_through_the_print_checks(board):
    from build123d import Shell
    parts = _box(board)
    parts["base"] = Shell(parts["base"].faces())
    r = fit.check(board, parts, printed=parts, skip=NO_BUTTON)
    assert "solid_base" in names_failing(r)


def test_a_finished_check_frees_its_shapes():
    """A build123d 0.15 Solid is in a reference cycle: with the collector not run, the kernel's memory piles up."""
    import weakref
    part = fit.block(0, 0, 0, 10, 10, 2) - fit.block(2, 2, -1, 4, 4, 3)
    gone = weakref.ref(part)
    del part
    fit._give_back()
    assert gone() is None
