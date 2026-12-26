# Fit: lite-main

50/50 checks pass.

| check | result | measured |
|---|---|---|
| solid_base | pass | solids=1 |
| solid_btn_SW1 | pass | solids=1 |
| solid_btn_SW2 | pass | solids=1 |
| solid_btn_SW3 | pass | solids=1 |
| solid_lid | pass | solids=1 |
| board_clear | pass | overlap_mm3=0 |
| board_gap | pass | min_gap_mm=0.1, within_mm3=0 |
| lid_covers | pass | open_mm2=0.0, where=[] |
| parts_apart | pass | clashes=[] |
| parts_gap | pass | min_gap_mm=0.1, tight=[] |
| heights_known | pass | guessed=[] |
| edge_parts | pass | no_port=[] |
| parts_clear | pass | hits=[] |
| port_J3 | pass | edge=N, kind=generic, blocked_mm3=0, recess_mm=2.6, max_recess_mm=3.0 |
| port_J2 | pass | edge=N, kind=generic, blocked_mm3=0, recess_mm=2.6, max_recess_mm=3.0 |
| port_J1 | pass | edge=N, kind=usb-c, blocked_mm3=0, recess_mm=2.57, max_recess_mm=3.0 |
| port_J4 | pass | edge=N, kind=terminal, blocked_mm3=0, recess_mm=3.2, max_recess_mm=6.0 |
| reach_SW3 | pass | way_out=btn_SW3, play_mm=0.3, max_play_mm=1.0, stands_out_mm=1.0 |
| reach_SW2 | pass | way_out=btn_SW2, play_mm=0.3, max_play_mm=1.0, stands_out_mm=1.0 |
| reach_SW1 | pass | way_out=btn_SW1, play_mm=0.3, max_play_mm=1.0, stands_out_mm=1.0 |
| hole_H2 | pass | supported=1.0 |
| screw_H2 | pass | axis_blocked_mm3=0, peg=False |
| hole_H1 | pass | supported=1.0 |
| screw_H1 | pass | axis_blocked_mm3=0, peg=False |
| hole_H4 | pass | supported=1.0 |
| screw_H4 | pass | axis_blocked_mm3=0, peg=False |
| hole_H3 | pass | supported=1.0 |
| screw_H3 | pass | axis_blocked_mm3=0, peg=False |
| goes_in | pass | way=straight |
| lid_goes_on | pass | way=straight |
| bed_base | pass | size_mm=[105.2, 95.2, 37.6], bed_mm=[220.0, 220.0, 250.0] |
| bed_btn_SW1 | pass | size_mm=[7.0, 7.0, 30.2], bed_mm=[220.0, 220.0, 250.0] |
| bed_btn_SW2 | pass | size_mm=[7.0, 7.0, 30.2], bed_mm=[220.0, 220.0, 250.0] |
| bed_btn_SW3 | pass | size_mm=[7.0, 7.0, 30.2], bed_mm=[220.0, 220.0, 250.0] |
| bed_lid | pass | size_mm=[105.2, 95.2, 5.0], bed_mm=[220.0, 220.0, 250.0] |
| overhang_base | pass | steep_mm2=0, faces=[], max_deg=45.0 |
| bridge_base | pass | flat_faces=6, worst_bridge_mm=12.01, worst_ledge_mm=0.11, max_bridge_mm=15.0, max_ledge_mm=1.0, unsupported=[] |
| wall_base | pass | min_wall_mm=0.8, thin=[] |
| overhang_btn_SW1 | pass | steep_mm2=0, faces=[], max_deg=45.0 |
| bridge_btn_SW1 | pass | flat_faces=0, worst_bridge_mm=0.0, worst_ledge_mm=0.0, max_bridge_mm=15.0, max_ledge_mm=1.0, unsupported=[] |
| wall_btn_SW1 | pass | min_wall_mm=0.8, thin=[] |
| overhang_btn_SW2 | pass | steep_mm2=0, faces=[], max_deg=45.0 |
| bridge_btn_SW2 | pass | flat_faces=0, worst_bridge_mm=0.0, worst_ledge_mm=0.0, max_bridge_mm=15.0, max_ledge_mm=1.0, unsupported=[] |
| wall_btn_SW2 | pass | min_wall_mm=0.8, thin=[] |
| overhang_btn_SW3 | pass | steep_mm2=0, faces=[], max_deg=45.0 |
| bridge_btn_SW3 | pass | flat_faces=0, worst_bridge_mm=0.0, worst_ledge_mm=0.0, max_bridge_mm=15.0, max_ledge_mm=1.0, unsupported=[] |
| wall_btn_SW3 | pass | min_wall_mm=0.8, thin=[] |
| overhang_lid | pass | steep_mm2=0, faces=[], max_deg=45.0 |
| bridge_lid | pass | flat_faces=0, worst_bridge_mm=0.0, worst_ledge_mm=0.0, max_bridge_mm=15.0, max_ledge_mm=1.0, unsupported=[] |
| wall_lid | pass | min_wall_mm=0.8, thin=[] |

## Reached from above

- D2: open above
- U9: under lid
- SW3: under btn_SW3
- SW2: under btn_SW2
- SW1: under btn_SW1

## Material

- base: 43.6 cm3, 55.4 g PETG if solid
- btn_SW1: 0.3 cm3, 0.4 g PETG if solid
- btn_SW2: 0.3 cm3, 0.4 g PETG if solid
- btn_SW3: 0.3 cm3, 0.4 g PETG if solid
- lid: 20.9 cm3, 26.6 g PETG if solid
