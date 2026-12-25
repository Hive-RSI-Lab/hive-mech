"""mech.assemble: whether the board can be got into the case, on the tiny
board (50 x 30 mm) with parts added to it, in boxes cut from plain blocks."""
import copy

import pytest

from conftest import FIXTURES
from mech import fit
from mech.assemble import way_in
from mech.box import Tray, block
from mech.kicad import read_board


@pytest.fixture(scope="module")
def tiny():
    return read_board(FIXTURES / "tiny.kicad_pcb")


@pytest.fixture
def bare(tiny):
    """The board alone, 50 x 30 x its thickness."""
    b = copy.deepcopy(tiny)
    b.parts, b.ports, b.holes, b.top_access = [], [], [], []
    return b


def open_box(top=20.0, gap=0.6):
    return block(-gap - 2, -gap - 2, -6, 52 + gap, 32 + gap, top) - block(-gap, -gap, -4, 50 + gap, 30 + gap, top + 1)


def solder(board, ref, *box):
    """A part on the board's own file, unlike Board.add_box's."""
    board.add_box(ref, *box)
    board.part(ref).footprint = "Test:" + ref


def test_the_tiny_box_goes_together_straight(tiny):
    t = Tray(tiny)
    r = fit.check(tiny, {"base": t.cut_ports(t.base()), "lid": t.lid()}, only={"goes_in", "lid_goes_on"})
    assert {c["name"]: (c["ok"], c["way"]) for c in r["checks"]} == \
        {"goes_in": (True, "straight"), "lid_goes_on": (True, "straight")}


def test_a_connector_through_a_closed_hole_tilts_in(bare):
    solder(bare, "J1", -2.4, 10, 2, 8, 20, 6)
    box = open_box() - block(-4, 9, 0, 1, 21, 8)
    r = way_in(bare, box)
    assert r["way"] == "tilted" and r["edges"] == "WE" and r["blocked"] == ["J1"] and 0 < r["tilt_deg"] <= 32
    # The same hole open up to the rim: nothing is over the connector any more.
    assert way_in(bare, box - block(-4, 9, 0, 1, 21, 30))["way"] == "straight"


def test_connectors_through_opposite_walls_have_no_way_in(bare):
    solder(bare, "J1", -2.4, 10, 2, 8, 20, 6)
    solder(bare, "J2", 42, 10, 2, 52.4, 20, 6)
    box = open_box() - block(-4, 9, 1, 1, 21, 7) - block(49, 9, 1, 54, 21, 7)
    r = fit.check(bare, {"base": box}, only={"goes_in", "parts_clear"})
    got = {c["name"]: c for c in r["checks"]}
    assert got["parts_clear"]["ok"]                 # right where it sits
    assert not got["goes_in"]["ok"] and got["goes_in"]["blocked"] == ["J1", "J2"]
    assert any("J1, J2" in n and "rim" in n for n in r["notes"])


def test_connectors_through_walls_that_meet_pass_with_a_note(bare):
    solder(bare, "J1", -2.4, 10, 2, 8, 20, 6)
    solder(bare, "J2", 20, 22, 2, 30, 32.4, 6)
    box = open_box() - block(-4, 9, 0, 1, 21, 8) - block(19, 29, 0, 31, 34, 8)
    r = fit.check(bare, {"base": box}, only={"goes_in"})
    assert r["ok"] and r["checks"][0]["way"] == "corner" and "corner first" in r["notes"][0]


def test_a_board_shut_in_has_no_way_and_an_open_end_is_one(bare):
    roof = open_box() + block(-1, -1, 4, 51, 31, 6)
    r = way_in(bare, roof)
    assert r["way"] is None and r["blocked"] == ["the board"]
    assert way_in(bare, roof - block(49, -0.6, -4, 60, 30.6, 4))["way"] == "slid"


def test_a_lid_with_a_part_hooked_under_its_wall_does_not_go_on(bare):
    solder(bare, "J1", -2.4, 10, 2, 8, 20, 6)
    solder(bare, "J2", 42, 10, 2, 52.4, 20, 6)
    shell = block(-2.6, -2.6, -3, 52.6, 32.6, 12) - block(-0.6, -0.6, -4, 50.6, 30.6, 10)
    holes = shell - block(-4, 9, 1, 1, 21, 7) - block(49, 9, 1, 54, 21, 7)
    r = fit.check(bare, {"lid": holes}, only={"lid_goes_on"})
    assert not r["ok"] and r["checks"][0]["blocked"] == ["J1", "J2"]
    slots = shell - block(-4, 9, -4, 1, 21, 7) - block(49, 9, -4, 54, 21, 7)
    assert fit.check(bare, {"lid": slots}, only={"lid_goes_on"})["checks"][0]["way"] == "straight"


def test_a_board_that_does_not_fit_where_it_sits_is_left_to_the_other_checks(bare):
    filled = block(-3, -3, -5, 53, 33, 10)
    assert way_in(bare, filled) == {"way": "clash"}
    assert fit.check(bare, {"base": filled}, only={"goes_in"})["checks"] == []


def test_a_second_board_the_script_added_goes_in_on_its_own(bare):
    bare.add_box("FB", 2, 2, 3, 48, 4, 12)        # stands on its own, its ends under two ledges
    box = open_box() + block(-1, 1, 13, 6, 5, 15) + block(44, 1, 13, 51, 5, 15)
    r = fit.check(bare, {"base": box}, only={"goes_in"})
    assert r["ok"] and r["checks"][0]["not_moved"] == ["FB"]
    bare.part("FB").footprint = "Test:FB"         # soldered on, the ledges stop it
    c = fit.check(bare, {"base": box}, only={"goes_in"})["checks"][0]
    assert "FB" in c["blocked"] and "not_moved" not in c


def test_the_lid_still_has_to_pass_what_the_script_added(bare):
    bare.add_box("J1", -2.4, 10, 2, 8, 20, 6)
    bare.add_box("J2", 42, 10, 2, 52.4, 20, 6)
    shell = block(-2.6, -2.6, -3, 52.6, 32.6, 12) - block(-0.6, -0.6, -4, 50.6, 30.6, 10)
    holes = shell - block(-4, 9, 1, 1, 21, 7) - block(49, 9, 1, 54, 21, 7)
    r = fit.check(bare, {"lid": holes}, only={"lid_goes_on"})
    assert not r["ok"] and r["checks"][0]["blocked"] == ["J1", "J2"]
    slots = shell - block(-4, 9, -4, 1, 21, 7) - block(49, 9, -4, 54, 21, 7)
    assert fit.check(bare, {"lid": slots}, only={"lid_goes_on"})["checks"][0]["way"] == "straight"
