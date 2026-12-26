"""Marks land on the fault, in the CAD file's own coordinates, however the part is turned to print."""
from build123d import Align, Box, Pos

from mech import marks


def _part():   # a block with a 0.3 mm fin standing at x = 30
    lo = (Align.CENTER, Align.CENTER, Align.MIN)
    return Box(20, 20, 10, align=lo) + Pos(10, 0, 0) * Box(20, 20, 1, align=lo) + Pos(15, 0, 0) * Box(0.3, 20, 10, align=lo)


def test_thin_wall_is_marked_where_it_is():
    m = [r for r in marks.rows(_part()) if r["what"] == "Wall too thin"]
    assert m and m[0]["level"] == "stop" and m[0]["value"] == "0.3 mm"
    assert abs(m[0]["at"][0] - 15) < 0.3 and 1 <= m[0]["at"][2] <= 10


def test_a_turned_part_marks_the_same_place():
    turned = [r for r in marks.rows(_part(), rot=(0, 0, 90)) if r["what"] == "Wall too thin"]
    assert turned and abs(turned[0]["at"][0] - 15) < 0.3


def test_a_sound_part_has_no_marks():
    assert marks.rows(Box(20, 20, 10)) == []
