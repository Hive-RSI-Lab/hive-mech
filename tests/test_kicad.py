"""mech.kicad on a small hand-written board and on the Lite example's board.json."""
import json
import math

import pytest

from conftest import FIXTURES, ROOT
from mech import sexpr
from mech.kicad import _KINDS, Board, _arc_from_angle, _arc_points, _area, _full_circle, _rot, load, read_board


def test_sexpr_reads_numbers_strings_and_nesting():
    t = sexpr.parse('(a 1 -2.5 "12" (b "x \\"y\\"") c)')
    assert t[0] == "a" and t[1] == 1.0 and t[2] == -2.5
    assert t[3] == "12" and isinstance(t[3], sexpr.Str)
    assert t[4] == ["b", 'x "y"'] and t[5] == "c"
    with pytest.raises(ValueError):
        sexpr.parse("(a (b)")


def test_rotation_matches_kicad():
    # KiCad turns +90 CCW on screen; with Y down, (1, 0) goes to (0, -1).
    x, y = _rot(1, 0, 90)
    assert abs(x) < 1e-9 and abs(y + 1) < 1e-9


def test_arc_passes_through_mid():
    pts = _arc_points((0, 1), (1, 0), (0, -1))
    assert max(p[0] for p in pts) == pytest.approx(1, abs=0.01)


@pytest.fixture(scope="module")
def tiny() -> Board:
    return read_board(FIXTURES / "tiny.kicad_pcb")


def test_outline_and_cutout(tiny):
    assert tiny.size == [50, 30]
    assert tiny.thickness == 1.6
    xs = [p[0] for p in tiny.outline]
    ys = [p[1] for p in tiny.outline]
    assert (min(xs), max(xs), min(ys), max(ys)) == (0, 50, 0, 30)
    assert len(tiny.cutouts) == 1
    cx = sum(p[0] for p in tiny.cutouts[0]) / len(tiny.cutouts[0])
    assert cx == pytest.approx(25, abs=0.01)


def test_holes_flip_y(tiny):
    holes = {h.ref: h for h in tiny.holes}
    assert (holes["H1"].x, holes["H1"].y) == (4, 26)
    assert (holes["H2"].x, holes["H2"].y) == (46, 4)
    assert holes["H1"].drill == 3.2 and holes["H1"].pad == 6.4
    assert not any(p.ref.startswith("H") for p in tiny.parts)


def test_parts_rotation_side_and_height(tiny):
    c1 = tiny.part("C1")
    assert c1.bbox == [31, 13, 39, 17]  # 4 x 8 courtyard turned 90 degrees
    assert c1.z == [1.6, 13.1] and c1.height_from == "name"
    assert c1.tht and c1.under == 2.5
    r1 = tiny.part("R1")
    assert r1.side == "bottom" and r1.z == [-0.9, 0] and r1.height_from == "table"
    assert tiny.bottom_depth() == 2.5
    assert tiny.top_height() == 13.1


def test_ports_and_top_access(tiny):
    assert [p.ref for p in tiny.ports] == ["J1"]
    j1 = tiny.port("J1")
    assert j1.edge == "N" and j1.kind == "usb-c" and j1.plane == 30
    assert j1.face[:2] == [15, 25]
    o = j1.opening()
    assert o[1] - o[0] == pytest.approx(12.4) and o[3] - o[2] >= 6.6
    assert tiny.top_access == ["SW1"]
    # A USB-C socket lying on the board is a known height, so its opening isn't cut round a 5 mm guess.
    assert tiny.part("J1").z == [1.6, 4.9] and tiny.part("J1").height_from == "table"


def test_json_round_trip(tiny, tmp_path):
    p = tmp_path / "board.json"
    p.write_text(tiny.to_json())
    back = load(p)
    assert back.to_dict() == json.loads(tiny.to_json())
    assert back.port("J1").opening() == tiny.port("J1").opening()


def test_pinned_product_boards():
    b = load(ROOT / "examples" / "product" / "boards" / "lite-main.json")
    assert b.size == [100, 90]
    assert len(b.holes) == 4
    assert {p.ref: p.edge for p in b.ports} == {"J1": "N", "J2": "N", "J3": "N", "J4": "N"}
    assert b.port("J1").kind == "usb-c" and b.port("J4").kind == "terminal"
    # The stacked RCA jacks are the tallest part: 27 mm above the board, from
    # the product's enclosure/heights.json (their model agrees once scaled).
    assert b.part("J2").z[1] == pytest.approx(28.6) and b.part("J2").height_from == "override"
    assert b.part("C1").height_from == "model"
    core = load(ROOT / "examples" / "product" / "boards" / "core.json")
    assert core.size == [120, 100]
    # KF301 screw terminals are terminals; the RCA pairs stand past the edge.
    assert {core.port(r).kind for r in ("J6", "J7", "J10", "J11")} == {"terminal"}
    assert core.port("J4").overhang > 5


def test_heights_override_models_and_names(tmp_path):
    h = tmp_path / "heights.json"
    h.write_text('{"_doc": "x", "default": {"above": 1}, "C1": {"above": 20, "below": 1.0},'
                 ' "USB-C-SMD_TEST": {"above": 3.3}}')
    from mech.kicad import read_heights
    b = read_board(FIXTURES / "tiny.kicad_pcb", heights=read_heights(h))
    assert b.part("C1").z == [1.6, 21.6] and b.part("C1").under == 1.0
    assert b.part("C1").height_from == "override"
    assert b.part("J1").z == [1.6, 4.9]
    assert b.part("R1").height_from == "table"  # "default" doesn't override
    assert not any("J1" in w for w in b.warnings)


def test_mates_from_above_names():
    from mech.kicad import mates_from_above
    up = ["PinHeader_1x04_P2.54mm_Vertical", "PinSocket_2x05_P2.54mm_Vertical", "PinHeader_1x06_P2.54mm",
          "IDC-Header_2x05_P2.54mm_Vertical", "JST_XH_B4B-XH-A_1x04_P2.50mm_Vertical", "HDR-TH_4P-P2.54-V-M",
          "SMA_Amphenol_132134_Vertical"]
    side = ["PinHeader_1x04_P2.54mm_Horizontal", "PinSocket_1x04_P2.54mm_Horizontal", "HDR-TH_4P-P2.54-H-M",
            "JST_XH_S4B-XH-A_1x04_P2.50mm_Horizontal", "USB-C-SMD_TEST", "CONN-TH_XDJK-0271-1650",
            "CONN-TH_P5.00_KF301-5.0-2P", "RJ45-TH_HR911105A", "Header_RA_1x04"]
    assert [n for n in up if not mates_from_above(n)] == []
    assert [n for n in side if mates_from_above(n)] == []


def test_vertical_header_at_an_edge_is_not_a_port(tmp_path):
    src = (FIXTURES / "tiny.kicad_pcb").read_text()
    fp = '''	(footprint "Connector_PinHeader_2.54mm:{name}"
		(layer "F.Cu")
		(at {x} 104 0)
		(property "Reference" "{ref}" (at 0 0) (layer "F.SilkS"))
		(property "Value" "Conn" (at 0 0) (layer "F.Fab"))
		(attr through_hole)
		(fp_rect (start -1.5 -5.5) (end 1.5 5.5) (stroke (width 0.05) (type default)) (fill no) (layer "F.CrtYd"))
	)
'''
    added = fp.format(name="PinHeader_1x04_P2.54mm_Vertical", ref="J8", x=103) + \
        fp.format(name="PinHeader_1x04_P2.54mm_Horizontal", ref="J9", x=106)
    i = src.index("\t(footprint")
    p = tmp_path / "hdr.kicad_pcb"
    p.write_text(src[:i] + added + src[i:])
    b = read_board(p)
    assert b.part("J8") and b.part("J9")
    assert sorted(x.ref for x in b.ports) == ["J1", "J9"]
    assert "J8" in b.top_access and "J9" not in b.top_access
    assert any(w.startswith("J8 ") and "mates from above" in w for w in b.warnings)


def test_kiprjmod_model_found_from_a_relative_path(tmp_path, monkeypatch):
    src = (FIXTURES / "tiny.kicad_pcb").read_text()
    fp = '''	(footprint "x:TALL_PART"
		(layer "F.Cu")
		(at 103 104 0)
		(property "Reference" "U9" (at 0 0) (layer "F.SilkS"))
		(property "Value" "Tall" (at 0 0) (layer "F.Fab"))
		(attr smd)
		(fp_rect (start -1 -1) (end 1 1) (stroke (width 0.05) (type default)) (fill no) (layer "F.CrtYd"))
		(model "${KIPRJMOD}/../lib/tall.wrl")
	)
'''
    i = src.index("\t(footprint")
    (tmp_path / "pcb").mkdir()
    (tmp_path / "lib").mkdir()
    (tmp_path / "pcb" / "t.kicad_pcb").write_text(src[:i] + fp + src[i:])
    # 0.1-inch VRML units: 3.0 units tall = 7.62 mm.
    (tmp_path / "lib" / "tall.wrl").write_text("#VRML V2.0 utf8\npoint [ -0.3 -0.3 0, 0.3 0.3 3.0 ]\n")
    monkeypatch.chdir(tmp_path)
    b = read_board("pcb/t.kicad_pcb")
    assert b.part("U9").height_from == "model"
    assert b.part("U9").z == [1.6, 9.22]


def test_a_kicad5_file_reads_like_kicads_own_upgrade_of_it():
    """KiCad 4 and 5 call a footprint `module` and store an arc as its centre,
    one end and an angle. kicad5_upgraded.kicad_pcb is what `kicad-cli pcb
    upgrade` (KiCad 10) made of kicad5.kicad_pcb, so both are one board."""
    old, new = (read_board(FIXTURES / f"{n}.kicad_pcb") for n in ("kicad5", "kicad5_upgraded"))
    assert old.size == new.size == [40.0, 30.0] and old.thickness == new.thickness == 1.2
    assert old.kicad_origin == pytest.approx(new.kicad_origin)
    assert not old.warnings or all("Edge.Cuts" not in w for w in old.warnings)
    a, b = abs(_area(old.outline)), abs(_area(new.outline))
    assert a == pytest.approx(b, abs=0.5)
    # A half round notch, 4 mm in radius, on the W edge; the four corners rounded by 4 mm.
    assert b == pytest.approx(40 * 30 - math.pi * 8 - (4 - math.pi) * 16, abs=1.0)
    assert [(h.ref, h.x, h.y, h.drill) for h in old.holes] == [(h.ref, h.x, h.y, h.drill) for h in new.holes] == \
        [("H1", 5.0, 25.0, 3.2)]
    n = {p.ref: p for p in new.parts}
    assert sorted(p.ref for p in old.parts) == sorted(n) == ["C1", "U1"]
    for p in old.parts:
        q = n[p.ref]
        assert p.bbox == pytest.approx(q.bbox, abs=0.01) and p.z == q.z
        assert (p.side, p.tht, p.under, p.rot, p.value) == (q.side, q.tht, q.under, q.rot, q.value)


def test_old_arcs_turn_the_way_the_angle_says():
    assert _arc_from_angle((0, 0), (0, -3), 90)[2] == pytest.approx((3, 0))      # clockwise on screen (Y down)
    assert _arc_from_angle((0, 0), (0, -3), -90)[2] == pytest.approx((-3, 0))
    start, mid, end = _arc_from_angle((0, 0), (0, -3), 270)
    assert mid == pytest.approx((3 / 2 ** .5, 3 / 2 ** .5)) and end == pytest.approx((-3, 0))


def test_an_old_model_offset_is_in_inches(tmp_path):
    src = (FIXTURES / "kicad5.kicad_pcb").read_text()
    m = """    (model ${KIPRJMOD}/can.wrl
      (at (xyz 0 0 0.1))
      (scale (xyz 1 1 1))
      (rotate (xyz 0 0 0))
    )
"""
    i = src.index("  )\n\n  (module Test:Flat")
    (tmp_path / "b.kicad_pcb").write_text(src[:i] + m + src[i:])
    (tmp_path / "can.wrl").write_text("#VRML V2.0 utf8\npoint [ -0.3 -0.3 0, 0.3 0.3 3.0 ]\n")   # 7.62 mm tall
    b = read_board(tmp_path / "b.kicad_pcb")
    assert b.part("C1").height_from == "model" and b.part("C1").z[1] == pytest.approx(1.2 + 7.62 + 2.54, abs=0.01)


def test_old_model_variable_and_spaced_hole_names(tmp_path, monkeypatch):
    """KiCad 5 called its model folder KISYS3DMOD; a hole's footprint may be called RPi_Hat_Mounting_Hole."""
    from mech import kicad
    monkeypatch.delenv("KISYS3DMOD", raising=False)
    monkeypatch.setattr(kicad, "kicad_3dmodels", lambda: tmp_path)
    (tmp_path / "a.step").write_text("x")
    assert kicad._resolve_model("${KISYS3DMOD}/a.step", tmp_path) == tmp_path / "a.step"
    assert all(kicad._HOLE_FP.search(n) for n in ("MountingHole:MountingHole_3.2mm", "x:RPi_Hat_Mounting_Hole", "Mounting-hole"))


def test_a_step_models_box_is_read(tmp_path):
    """A STEP model gives its box: the reader falls back to a guess quietly when the CAD kernel's import breaks."""
    from build123d import Pos, export_step
    from mech import kicad
    from mech.box import block
    export_step(Pos(1, 2, 0) * block(0, 0, 0, 4, 3, 7.5), str(tmp_path / "a.step"))
    assert kicad.model_bbox(tmp_path / "a.step") == pytest.approx((1, 2, 0, 5, 5, 7.5), abs=0.01)


def test_a_linked_boards_models_lie_beside_the_link(tmp_path, monkeypatch):
    from mech import kicad
    for d in ("real", "link"):
        (tmp_path / d).mkdir()
    src = (FIXTURES / "tiny.kicad_pcb").read_text().rstrip()
    assert src.endswith(")")
    fp = '(footprint "x:U" (layer "F.Cu") (at 5 5) (property "Reference" "U77" (at 0 0)) (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu")) (model "${KIPRJMOD}/a.step"))'
    (tmp_path / "real/t.kicad_pcb").write_text(src[:-1] + fp + ")")
    (tmp_path / "link/t.kicad_pcb").symlink_to(tmp_path / "real/t.kicad_pcb")
    seen = set()
    monkeypatch.setattr(kicad, "_resolve_model", lambda p, d: seen.add(d))
    kicad.read_board(tmp_path / "link/t.kicad_pcb")
    assert seen == {tmp_path / "link"}


@pytest.mark.parametrize("arcs", [
    # KiCad 5's file, then what KiCad 10's `kicad-cli pcb upgrade` makes of it.
    """(gr_arc (start 100 100) (end 120 100) (angle 360) (layer Edge.Cuts) (width 0.1))
       (gr_arc (start 100 100) (end 103 100) (angle -360) (layer Edge.Cuts) (width 0.1))""",
    """(gr_arc (start 120 100) (mid 80 100) (end 120 100) (layer "Edge.Cuts"))
       (gr_arc (start 103 100) (mid 97 100) (end 103 100) (layer "Edge.Cuts"))""",
])
def test_an_outline_drawn_as_one_full_turn_arc_reads_as_a_circle(tmp_path, arcs):
    ring = arcs.replace("gr_arc", "fp_arc").replace("Edge.Cuts", "F.CrtYd").replace("100", "0").replace("120", "20") \
        .replace("80", "-20").replace("103", "3").replace("97", "-3").splitlines()[1]
    (tmp_path / "t.kicad_pcb").write_text(f"""(kicad_pcb (general (thickness 1.6)) {arcs}
      (footprint "x:Round" (layer "F.Cu") (at 110 100) (property "Reference" "C1") {ring}))""")
    b = read_board(tmp_path / "t.kicad_pcb")
    assert b.size == pytest.approx([40.0, 40.0]) and not [w for w in b.warnings if "Edge.Cuts" in w]
    assert abs(_area(b.outline)) == pytest.approx(math.pi * 400, rel=0.005)
    assert [abs(_area(c)) for c in b.cutouts] == [pytest.approx(math.pi * 9, rel=0.005)]
    assert b.part("C1").bbox == pytest.approx([27.0, 17.0, 33.0, 23.0])


def test_only_a_full_turn_is_a_circle():
    assert _full_circle(*_arc_from_angle((0, 0), (0, -3), 360)) == pytest.approx((0, 0, 3))
    assert _full_circle(*_arc_from_angle((0, 0), (0, -3), 720)) == pytest.approx((0, 0, 3))
    assert _full_circle(*_arc_from_angle((0, 0), (0, -3), 350)) is None
    assert _full_circle((1, 1), (1, 1), (1, 1)) is None          # an arc of no size
    assert _full_circle((1, 1), None, (1, 1)) is None
    # Nearly closed, middle a quarter of the way round: still 40 across.
    a = math.radians(359.99)
    pts = _arc_points((20, 0), (0, 20), (20 * math.cos(a), 20 * math.sin(a)))
    assert max(p[0] for p in pts) - min(p[0] for p in pts) == pytest.approx(40, rel=0.005)


def test_a_round_cutout_that_touches_a_corner_stays_a_cutout(tmp_path):
    (tmp_path / "t.kicad_pcb").write_text("""(kicad_pcb (general (thickness 1.6))
      (gr_line (start 0 0) (end 50 0) (layer "Edge.Cuts"))
      (gr_line (start 50 0) (end 50 40) (layer "Edge.Cuts"))
      (gr_arc (start 50 40) (mid 40 40) (end 50 40) (layer "Edge.Cuts"))
      (gr_line (start 50 40) (end 0 40) (layer "Edge.Cuts"))
      (gr_line (start 0 40) (end 0 0) (layer "Edge.Cuts")))""")
    b = read_board(tmp_path / "t.kicad_pcb")
    assert b.size == pytest.approx([50.0, 40.0])
    assert [abs(_area(c)) for c in b.cutouts] == [pytest.approx(math.pi * 25, rel=0.01)]


def test_usb_kinds_with_kicads_own_footprint_names():
    # KiCad's library joins the words with _, which is a word character: a \b after the C misses it
    def kicad_kind(name):
        return next((k for rx, k in _KINDS if rx.search(name)), None)
    for name, kind in (("Connector_USB:USB_C_Receptacle_GCT_USB4085", "usb-c"), ("lib:USB-C-SMD_TEST", "usb-c"),
                       ("Connector_USB:USB_A_Molex_67643_Horizontal", "usb-a"), ("lib:USB-A", "usb-a"),
                       ("Connector_USB:USB_Micro-B_Molex-105017-0001", "usb-micro")):
        assert kicad_kind(name) == kind, name
    assert kicad_kind("lib:USB_Adapter") not in ("usb-a", "usb-c") and kicad_kind("lib:USB_Cable") != "usb-c"


def _box_with_top(tmp_path, top, more=""):
    (tmp_path / "t.kicad_pcb").write_text(f"""(kicad_pcb (general (thickness 1.6))
      (gr_line (start 0 0) (end 0 40) (layer "Edge.Cuts"))
      (gr_line (start 0 40) (end 60 40) (layer "Edge.Cuts"))
      (gr_line (start 60 40) (end 60 0) (layer "Edge.Cuts"))
      {top} {more})""")
    return read_board(tmp_path / "t.kicad_pcb")


def test_a_curved_edge_keeps_its_curve(tmp_path):
    b = _box_with_top(tmp_path, """(gr_curve (pts (xy 60 0) (xy 60 -20) (xy 0 -20) (xy 0 0)) (layer "Edge.Cuts"))""")
    # A cubic with both handles 20 out bulges three quarters of that
    assert b.size == pytest.approx([60.0, 55.0]) and not [w for w in b.warnings if "Edge.Cuts" in w]


def test_edge_cuts_drawn_in_a_footprint_count(tmp_path):
    line = """(gr_line (start 60 0) (end 0 0) (layer "Edge.Cuts"))"""
    slot = """(footprint "lib:SLOT" (layer "F.Cu") (at 30 20 90)
        (fp_rect (start -5 -1) (end 5 1) (layer "Edge.Cuts")) (fp_line (start 0 0) (end 9 0) (layer "F.SilkS")))"""
    b = _box_with_top(tmp_path, line, slot)
    (cut,) = b.cutouts
    assert (min(p[0] for p in cut), max(p[0] for p in cut)) == pytest.approx((29.0, 31.0))
    assert (min(p[1] for p in cut), max(p[1] for p in cut)) == pytest.approx((15.0, 25.0))
    # and one that closes the board's own outline (a card edge)
    edge = """(footprint "lib:CARD" (layer "F.Cu") (at 30 0) (fp_line (start 30 0) (end -30 0) (layer "Edge.Cuts")))"""
    b = _box_with_top(tmp_path, edge)
    assert b.size == pytest.approx([60.0, 40.0]) and not [w for w in b.warnings if "Edge.Cuts" in w]


def test_board_command_makes_the_output_folder(tmp_path):
    from mech.cli import main
    _box_with_top(tmp_path, """(gr_line (start 60 0) (end 0 0) (layer "Edge.Cuts"))""")
    out = tmp_path / "new" / "deep" / "board.json"
    assert main(["board", str(tmp_path / "t.kicad_pcb"), "-o", str(out)]) == 0 and out.exists()


def test_heights_the_table_knows():
    from mech.kicad import _table_height
    for name, want in (("USB_C_Receptacle_HRO_TYPE-C-31-M-12", (3.3, "table")), ("USB-C_SMD-TYPE-C-31-M-12_1", (3.3, "table")),
                       ("USB_C_Receptacle_Vertical", (5.0, "guess")), ("USB_C_Plug_Molex_105444", (5.0, "guess")),
                       ("TestPoint_Pad_D1.0mm", (0.0, "table")), ("Fiducial_1mm_Mask2mm", (0.0, "table")),
                       ("TestPoint_Loop_D2.60mm", (5.0, "guess")), ("CP_Radial_D8.0mm_P3.50mm", (5.0, "guess"))):
        assert _table_height(name) == want, name


def test_connectors_known_by_their_library():
    from mech.kicad import is_connector
    yes = [("LAN_CON1", "OLIMEX_Connectors-FP:RJLBC-060TC1"), ("MICRO_SD1", "OLIMEX_Connectors-FP:TFC-WXCP11-08-LF"),
           ("BAT1", "Connector_JST:JST_PH_S2B-PH-K_1x02_P2.00mm_Horizontal"), ("K1", "lib:RJ45-TH_HR911105A"), ("K1", "lib:Micro-SD-Card_DM3AT")]
    no = [("U1", "Package_SO:SOIC-8"), ("C1", "Capacitor_THT:CP_Radial_D8.0mm"), ("U3", "RF_Module:ESP32-WROOM-32")]
    assert [x for x in yes if not is_connector(*x)] == []
    assert [x for x in no if is_connector(*x)] == []


def _jack(tmp_path, name):
    """The tiny board with a 16 x 15.7 mm part standing 5.7 mm past its E edge."""
    fp = f'''	(footprint "{name}"
		(layer "F.Cu")
		(at 147.85 100)
		(property "Reference" "K9")
		(attr through_hole)
		(fp_rect (start -7.85 -4) (end 7.85 4) (layer "F.CrtYd"))
	)
'''
    src = (FIXTURES / "tiny.kicad_pcb").read_text().rstrip()
    b = read_board(FIXTURES / "tiny.kicad_pcb")
    ox, oy = b.kicad_origin
    fp = fp.replace("147.85 100", f"{ox + b.size[0] + 5.7 - 7.85} {oy - 15}")
    out = tmp_path / "jack.kicad_pcb"
    out.write_text(src[:-1] + fp + ")\n")
    return read_board(out)


def test_a_part_past_the_edge_is_a_port_or_is_named(tmp_path):
    from mech.kicad import past_edge
    b = _jack(tmp_path, "lib:LBC-060TC1")     # nothing in the name says connector
    assert [(p.ref, e, mm) for p, e, mm in past_edge(b)] == [("K9", "E", 5.7)]
    assert any("K9" in w and "add_port" in w for w in b.warnings)
    q = b.add_port("K9")
    assert (q.edge, q.overhang, q.plane) == ("E", 5.7, b.size[0] + 5.7) and past_edge(b) == []
    b = _jack(tmp_path, "OLIMEX_Connectors-FP:RJLBC-060TC1")
    assert b.port("K9").edge == "E" and past_edge(b) == []
    assert past_edge(_jack(tmp_path, "RF_Module:ESP32-WROOM-32")) == []     # its antenna end: inside the case


def test_a_board_json_gains_heights_learnt_since(tmp_path):
    """The Lite board's pin was written when its USB-C socket's height was still a guess."""
    pinned = ROOT / "examples/product/boards/lite-main.json"
    d = json.loads(pinned.read_text())
    j1 = next(p for p in d["parts"] if p["ref"] == "J1")
    j1.update(z=[1.6, 6.6], height_from="guess")
    d["parts"].append({**j1, "ref": "J99", "footprint": "aiee:NOBODY_KNOWS_1"})
    d["warnings"] = ["J1 (USB-C_SMD-TYPE-C-31-M-12_1): no model or known height; guessed 5.0 mm", "J99 (NOBODY_KNOWS_1): no model or known height; guessed 5.0 mm"]
    f = tmp_path / "old.json"
    f.write_text(json.dumps(d))
    b = load(f)
    assert (b.part("J1").z, b.part("J1").height_from) == ([1.6, 4.9], "table") and b.port("J1").face[2:] == [1.6, 4.9]
    assert (b.part("J99").z, b.part("J99").height_from) == ([1.6, 6.6], "guess")
    assert len(b.warnings) == 1 and b.warnings[0].startswith("J99")


def test_set_height_moves_the_port_too(tiny):
    import copy
    b = copy.deepcopy(tiny)
    b.set_height("J1", 3.26)
    assert b.part("J1").z == [1.6, 4.86] == b.port("J1").face[2:] and b.part("J1").height_from == "override"
