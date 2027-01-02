#!/usr/bin/env python3
"""Automated unit test suite for validate_rules.py, route_auditor.py, and route_surgeon.py."""
import math
import os
import sys
import unittest

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(SCRIPT_DIR)
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import route_auditor as ra
import route_surgeon as rs
import validate_rules as vr


def make_board(segments, pads=None, vias=None, arcs=None, zones=None):
    return {
        "format": "synthetic",
        "source_path": "<memory>",
        "sha256": "0" * 64,
        "segments": segments,
        "arcs": arcs or [],
        "vias": vias or [],
        "pads": pads or [],
        "zones": zones or [],
    }


class TestRouteTools(unittest.TestCase):
    def test_rules_schema_valid(self):
        rules_path = os.path.join(SKILL_ROOT, "rules", "pcb-design-rules.json")
        self.assertEqual(vr.validate_rules_file(rules_path), [])

    def test_exact_arc_length_45deg(self):
        r = 25.4
        # Arc from angle 0 to 45 deg
        x1, y1 = r, 0.0
        xm, ym = r * math.cos(math.radians(22.5)), r * math.sin(math.radians(22.5))
        x2, y2 = r * math.cos(math.radians(45.0)), r * math.sin(math.radians(45.0))
        arc_len = ra.arc_length_3pt(x1, y1, xm, ym, x2, y2)
        self.assertAlmostEqual(arc_len, r * math.pi / 4.0, places=5)

    def test_octilinear_detour_ratio(self):
        # dx=10, dy=10 -> baseline = 10*sqrt(2) = 14.1421356
        self.assertAlmostEqual(ra.octilinear_baseline(10.0, 10.0), 10.0 * math.sqrt(2.0), places=5)
        # dx=10, dy=0 -> baseline = 10.0
        self.assertAlmostEqual(ra.octilinear_baseline(10.0, 0.0), 10.0, places=5)

    def test_seg_seg_clearance_and_intersection(self):
        # Parallel segments 0.5 mm apart, width 0.2 each -> edge clearance = 0.3 mm
        d = ra.seg_seg_dist(0, 0, 10, 0, 0, 0.5, 10, 0.5)
        self.assertAlmostEqual(d, 0.5, places=6)
        # Crossing segments -> distance 0
        self.assertAlmostEqual(ra.seg_seg_dist(0, 0, 10, 10, 0, 10, 10, 0), 0.0, places=6)

    def test_free_space_vs_pad_center_right_angle(self):
        segs = [
            {"id": "s1", "net": "SIG1", "layer": "F.Cu", "x1": 0.0, "y1": 0.0, "x2": 5.0, "y2": 0.0, "width": 0.25},
            {"id": "s2", "net": "SIG1", "layer": "F.Cu", "x1": 5.0, "y1": 0.0, "x2": 5.0, "y2": 5.0, "width": 0.25},
            {"id": "s3", "net": "SIG2", "layer": "F.Cu", "x1": 10.0, "y1": 0.0, "x2": 15.0, "y2": 0.0, "width": 0.25},
            {"id": "s4", "net": "SIG2", "layer": "F.Cu", "x1": 15.0, "y1": 0.0, "x2": 15.0, "y2": 5.0, "width": 0.25},
        ]
        # Pad at (15.0, 0.0) exempts SIG2's right angle, leaving SIG1 as 1 free-space right angle
        pads = [{"ref": "R1", "pad": "1", "net": "SIG2", "layer": "F.Cu", "type": "SMD", "x": 15.0, "y": 0.0, "w": 0.8, "h": 0.8}]
        rep = ra.audit_board(make_board(segs, pads=pads))
        self.assertEqual(rep["summary"]["free_space_right_angles"], 1)
        self.assertEqual(rep["summary"]["pad_center_right_angles"], 1)
        self.assertFalse(rep["summary"]["gate_passed"])

    def test_acute_foldback_detection(self):
        segs = [
            {"id": "s1", "net": "SIG", "layer": "F.Cu", "x1": 0.0, "y1": 0.0, "x2": 5.0, "y2": 0.0, "width": 0.25},
            {"id": "s2", "net": "SIG", "layer": "F.Cu", "x1": 5.0, "y1": 0.0, "x2": 3.0, "y2": 2.0, "width": 0.25},
        ]
        rep = ra.audit_board(make_board(segs))
        self.assertEqual(rep["summary"]["free_space_acute_foldbacks"], 1)
        self.assertEqual(rep["findings"]["acute_foldbacks_free"][0]["turn_deg"], 135.0)

    def test_surgeon_chamfers_clean_right_angle(self):
        segs = [
            {"id": "s1", "net": "SCL", "layer": "F.Cu", "x1": 0.0, "y1": 0.0, "x2": 5.0, "y2": 0.0, "width": 0.254},
            {"id": "s2", "net": "SCL", "layer": "F.Cu", "x1": 5.0, "y1": 0.0, "x2": 5.0, "y2": 5.0, "width": 0.254},
            # Neighbor SDA safely 0.8 mm away
            {"id": "n1", "net": "SDA", "layer": "F.Cu", "x1": 5.8, "y1": -1.0, "x2": 5.8, "y2": 6.0, "width": 0.254},
        ]
        res = rs.run_surgery(make_board(segs), min_clr_mm=0.15)
        self.assertEqual(res["before_summary"]["free_space_right_angles"], 1)
        self.assertEqual(res["after_summary"]["free_space_right_angles"], 0)
        self.assertEqual(res["operations"]["right_angles_chamfered"], 1)
        self.assertGreaterEqual(res["edits"][0]["min_clearance_after_mm"], 0.5)

    def test_surgeon_rejects_clearance_violating_chamfer(self):
        # Right angle at (5,0) with an obstacle foreign pad sitting right at inner diagonal (4.5, 0.5)
        segs = [
            {"id": "s1", "net": "SIG", "layer": "F.Cu", "x1": 0.0, "y1": 0.0, "x2": 5.0, "y2": 0.0, "width": 0.2},
            {"id": "s2", "net": "SIG", "layer": "F.Cu", "x1": 5.0, "y1": 0.0, "x2": 5.0, "y2": 5.0, "width": 0.2},
        ]
        # Foreign via hugging inner corner at (4.7, 0.3) with dia 0.4 -> chamfer would collide!
        vias = [{"id": "v1", "net": "OTHER", "x": 4.7, "y": 0.3, "diameter": 0.4, "hole": 0.2}]
        res = rs.run_surgery(make_board(segs, vias=vias), min_clr_mm=0.15)
        self.assertEqual(res["operations"]["right_angles_chamfered"], 0)
        self.assertEqual(res["operations"]["right_angles_skipped_for_clearance"], 1)

    def test_surgeon_eliminates_micro_jog_and_fuses_collinear(self):
        # Collinear split on horizontal + 0.02 mm vertical micro-jog into 45 deg diagonal
        segs = [
            {"id": "s1", "net": "DP", "layer": "B.Cu", "x1": 0.0, "y1": 0.0, "x2": 2.0, "y2": 0.0, "width": 0.2},
            {"id": "s2", "net": "DP", "layer": "B.Cu", "x1": 2.0, "y1": 0.0, "x2": 5.0, "y2": 0.0, "width": 0.2},
            {"id": "s3", "net": "DP", "layer": "B.Cu", "x1": 5.0, "y1": 0.0, "x2": 5.0, "y2": 0.02, "width": 0.2},
            {"id": "s4", "net": "DP", "layer": "B.Cu", "x1": 5.0, "y1": 0.02, "x2": 7.0, "y2": 2.02, "width": 0.2},
        ]
        res = rs.run_surgery(make_board(segs), min_clr_mm=0.15)
        self.assertEqual(res["operations"]["collinear_merges"], 1)
        self.assertEqual(res["operations"]["micro_jogs_eliminated"], 1)
        self.assertEqual(res["after_summary"]["free_space_right_angles"], 0)
        self.assertEqual(res["after_summary"]["short_jogs"], 0)
        self.assertEqual(res["after_summary"]["total_segments"], 2)

    def test_rect_pad_clearance_and_nested_paren_net(self):
        # Fine-pitch LQFP pad (0.3 x 1.6 mm) at (0,0), trace running parallel at x=0.5 mm (w=0.2 mm)
        # Edge-to-edge gap = (0.5 - 0.15 - 0.10) = 0.25 mm (NOT negative!)
        d = ra.seg_rect_dist(0.5, -1.0, 0.5, 1.0, 0.0, 0.0, 0.3, 1.6) - 0.1
        self.assertAlmostEqual(d, 0.25, places=6)

    def test_pad_interior_corner_not_chamfered(self):
        # Corner at (10.08, 0.02) is 0.082 mm off center of a 0.6x0.6 mm pad at (10.0, 0.0) —
        # still strictly INSIDE pad copper! Must NOT be counted as free-space or chamfered off the pad.
        segs = [
            {"id": "s1", "net": "VCC3V3", "layer": "F.Cu", "x1": 10.08, "y1": -2.0, "x2": 10.08, "y2": 0.02, "width": 0.15},
            {"id": "s2", "net": "VCC3V3", "layer": "F.Cu", "x1": 10.08, "y1": 0.02, "x2": 12.0, "y2": 0.02, "width": 0.15},
        ]
        pads = [{"ref": "C78", "pad": "2", "net": "VCC3V3", "layer": "F.Cu", "type": "SMD", "x": 10.0, "y": 0.0, "w": 0.6, "h": 0.6}]
        bd = make_board(segs, pads=pads)
        rep = ra.audit_board(bd)
        self.assertEqual(rep["summary"]["free_space_right_angles"], 0)
        self.assertEqual(rep["summary"]["pad_center_right_angles"], 1)
        res = rs.run_surgery(bd, min_clr_mm=0.10)
        self.assertEqual(res["operations"]["right_angles_chamfered"], 0)

    def test_kicad_locked_pads_and_vias(self):
        # KiCad 6-9 emits `locked` tokens inside (via locked ...) and (pad "1" smd rect locked ...)
        import tempfile
        kicad_txt = """(kicad_pcb (version 20211014)
  (net 0 "")
  (net 1 "SIG")
  (footprint "Test:BGA"
    (at 10 10)
    (property "Reference" "U1")
    (pad "A1" smd circle locked (at 0 0) (size 0.3 0.3) (layers "F.Cu" "F.Mask") (net 1 "SIG"))
  )
  (segment locked (start 10 10) (end 12 10) (width 0.1) (layer "F.Cu") (net 1))
  (via locked (at 12 10) (size 0.4) (drill 0.2) (layers "F.Cu" "B.Cu") (net 1))
)"""
        with tempfile.NamedTemporaryFile("w", suffix=".kicad_pcb", delete=False, encoding="utf-8") as tf:
            tf.write(kicad_txt)
            tpath = tf.name
        try:
            bd = ra.load_kicad(tpath)
            self.assertEqual(len(bd["pads"]), 1)
            self.assertEqual(bd["pads"][0]["ref"], "U1")
            self.assertEqual(len(bd["vias"]), 1)
            self.assertAlmostEqual(bd["vias"][0]["hole"], 0.2, places=4)
            self.assertEqual(len(bd["segments"]), 1)
        finally:
            os.remove(tpath)

    def test_kicad9_multiline_via_with_teardrops_and_capping(self):
        # KiCad 9 inserts capping/covering/plugging/filling/teardrops (>250 chars) before (net N)
        import tempfile
        kicad9_txt = """(kicad_pcb (version 20241229)
  (net 0 "")
  (net 7 "I2S_MCLK")
  (via
    (at 50.5 60.25)
    (size 0.6)
    (drill 0.3)
    (layers "F.Cu" "B.Cu")
    (free yes)
    (capping no)
    (covering (front no) (back no))
    (plugging (front no) (back no))
    (filling no)
    (teardrops
      (best_length_ratio 0.5)
      (max_length 1)
      (best_width_ratio 1)
      (max_width 2)
      (curved_edges no)
    )
    (net 7)
  )
)"""
        with tempfile.NamedTemporaryFile("w", suffix=".kicad_pcb", delete=False, encoding="utf-8") as tf:
            tf.write(kicad9_txt)
            tpath = tf.name
        try:
            bd = ra.load_kicad(tpath)
            self.assertEqual(len(bd["vias"]), 1)
            self.assertEqual(bd["vias"][0]["net"], "I2S_MCLK")
            self.assertAlmostEqual(bd["vias"][0]["hole"], 0.3, places=4)
        finally:
            os.remove(tpath)

    def test_easyeda_epru_loader_and_plane_nc_keepout_guard(self):
        import tempfile
        def _write_epru(path: str, with_keepout: bool):
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"type":"DOCHEAD"}||{"docType":"FOOTPRINT","uuid":"fp_sw"}|\n')
                f.write('{"type":"PAD","id":"p3"}||{"num":"3","centerX":0,"centerY":0,"layerId":12,"defaultPad":{"width":78.74,"height":78.74,"padType":"ROUND"},"hole":{"width":40.0,"height":40.0}}|\n')
                f.write('{"type":"DOCHEAD"}||{"docType":"PCB","uuid":"pcb1"}|\n')
                f.write('{"type":"LAYER","id":"[1,15]"}||{"layerId":15,"layerName":"Inner1","use":true}|\n')
                f.write('{"type":"COMPONENT","id":"c_sw"}||{"x":1000,"y":1000,"angle":0,"layerId":1,"attrs":{"Designator":"SW1","Footprint":"fp_sw"}}|\n')
                f.write('{"type":"POUR","id":"z1"}||{"netName":"GND","layerId":15,"path":[[0,0,2000,0,2000,2000,0,2000]]}|\n')
                if with_keepout:
                    f.write('{"type":"REGION","id":"r1"}||{"layerId":15,"regionType":"PROHIBIT","prohibitType":["COPPER"],"path":[[900,900,1100,900,1100,1100,900,1100]]}|\n')

        with tempfile.TemporaryDirectory() as td:
            p_bad = os.path.join(td, "no_keepout.epru")
            p_ok = os.path.join(td, "with_keepout.epru")
            _write_epru(p_bad, with_keepout=False)
            _write_epru(p_ok, with_keepout=True)
            rep_bad = ra.audit_board(ra.load_board(p_bad))
            rep_ok = ra.audit_board(ra.load_board(p_ok))
            self.assertEqual(rep_bad["summary"]["unprotected_nc_th_pads"], 1)
            self.assertFalse(rep_bad["summary"]["gate_passed"])
            self.assertEqual(rep_ok["summary"]["unprotected_nc_th_pads"], 0)
            self.assertTrue(rep_ok["summary"]["gate_passed"])

    def test_v45_fragment_and_short_jog_hard_gate_and_pad_branch_preserved(self):
        # 1. Board with >30% <0.5mm fragments must FAIL route_auditor v4.5 hard gate!
        segs = []
        for k in range(36):
            x = k * 0.3
            segs.append({"id": f"f{k}", "net": "N1", "layer": "F.Cu", "x1": x, "y1": 0.0, "x2": x + 0.3, "y2": 0.0, "width": 0.2})
        rep = ra.audit_board(make_board(segs))
        self.assertFalse(rep["summary"]["gate_passed"])
        self.assertTrue(any("fragments_lt_0_5mm_pct" in g for g in rep["summary"]["gate_failures"]))

        # 2. route_surgeon must NEVER disconnect a pad whose only connection is an off-center branch stub (A2_6 regression!)
        segs2 = [
            {"id": "s1", "net": "A2_6", "layer": "Top Layer", "x1": 36.731, "y1": 17.854, "x2": 36.731, "y2": 17.936, "width": 0.203},
            {"id": "s2", "net": "A2_6", "layer": "Top Layer", "x1": 36.731, "y1": 17.936, "x2": 36.731, "y2": 20.300, "width": 0.203},
            {"id": "s3", "net": "A2_6", "layer": "Top Layer", "x1": 36.731, "y1": 17.936, "x2": 36.795, "y2": 18.000, "width": 0.203},
            {"id": "s4", "net": "A2_6", "layer": "Top Layer", "x1": 36.795, "y1": 18.000, "x2": 38.250, "y2": 18.000, "width": 0.203},
        ]
        pads2 = [
            {"ref": "R39", "pad": "1", "net": "A2_6", "layer": "Top Layer", "type": "SMD", "x": 36.730, "y": 17.853, "w": 0.86, "h": 0.80},
            {"ref": "H3", "pad": "6", "net": "A2_6", "layer": "ALL", "type": "THT", "x": 36.731, "y": 20.300, "w": 1.5, "h": 1.5},
        ]
        vias2 = [{"id": "v1", "net": "A2_6", "x": 38.250, "y": 18.000, "diameter": 0.6, "hole": 0.3}]
        res2 = rs.run_surgery(make_board(segs2, pads=pads2, vias=vias2), min_clr_mm=0.16)
        # Verify at least one segment still terminates inside R39.1 copper!
        touches_r39 = any(
            (abs(s["x1"] - 36.730) <= 0.43 and abs(s["y1"] - 17.853) <= 0.40)
            or (abs(s["x2"] - 36.730) <= 0.43 and abs(s["y2"] - 17.853) <= 0.40)
            for s in res2["after_board"]["segments"]
        )
        self.assertTrue(touches_r39, "route_surgeon must never disconnect R39.1 pad!")

    def test_v50_m2_power_copper_polygon_vs_skinny_regulator(self):
        # 1. Clean polygon-first Buck (SW=11mm2 polygon, VIN/VOUT polygons, 6 GND vias within 3.5mm) -> 100/100 A+
        poly_sw = [(10, 10), (14, 10), (14, 13), (10, 13)]
        poly_vin = [(4, 8), (10, 8), (10, 14), (4, 14)]
        poly_vout = [(14, 8), (22, 8), (22, 14), (14, 14)]
        u1_pads = [
            {"ref": "U1", "pad": "1", "net": "VIN_12V", "layer": "F.Cu", "type": "SMD", "x": 9.5, "y": 11.0, "w": 0.6, "h": 0.8},
            {"ref": "U1", "pad": "2", "net": "SW_5V", "layer": "F.Cu", "type": "SMD", "x": 10.5, "y": 11.0, "w": 0.6, "h": 0.8},
            {"ref": "U1", "pad": "3", "net": "GND", "layer": "F.Cu", "type": "SMD", "x": 10.0, "y": 12.2, "w": 0.6, "h": 0.8},
        ]
        l1_pads = [
            {"ref": "L1", "pad": "1", "net": "SW_5V", "layer": "F.Cu", "type": "SMD", "x": 13.0, "y": 11.0, "w": 2.0, "h": 4.0},
            {"ref": "L1", "pad": "2", "net": "PWR_5V", "layer": "F.Cu", "type": "SMD", "x": 16.0, "y": 11.0, "w": 2.0, "h": 4.0},
        ]
        bd_good = {
            "format": "kicad_pcb", "source_path": "<good>", "sha256": "0" * 64,
            "segments": [{"id": "fb1", "net": "BUCK_FB", "layer": "F.Cu", "x1": 10, "y1": 12, "x2": 13, "y2": 12, "width": 0.2}],
            "arcs": [],
            "vias": [{"id": f"gv{i}", "net": "GND", "x": 9.0 + 0.8 * i, "y": 13.5, "diameter": 0.6, "hole": 0.3} for i in range(6)],
            "pads": u1_pads + l1_pads,
            "components": [
                {"ref": "U1", "value": "TPS54302", "fp": "SOT-23-6", "side": "TOP", "x": 10.0, "y": 11.5, "bbox": (9.2, 10.6, 10.8, 12.6), "area_mm2": 3.2, "pads": u1_pads},
                {"ref": "L1", "value": "10uH", "fp": "L_6060", "side": "TOP", "x": 14.5, "y": 11.0, "bbox": (12.0, 9.0, 17.0, 13.0), "area_mm2": 20.0, "pads": l1_pads},
            ],
            "zones": [
                {"layer": "F.Cu", "net": "SW_5V", "points": poly_sw, "bbox": (10, 10, 14, 13), "area_mm2": 12.0},
                {"layer": "F.Cu", "net": "VIN_12V", "points": poly_vin, "bbox": (4, 8, 10, 14), "area_mm2": 36.0},
                {"layer": "F.Cu", "net": "PWR_5V", "points": poly_vout, "bbox": (14, 8, 22, 14), "area_mm2": 48.0},
            ],
        }
        pc_good = ra.audit_power_copper(bd_good)
        self.assertEqual(pc_good["score"], 100)
        self.assertEqual(pc_good["p1_count"], 0)
        self.assertEqual(pc_good["sw_polygon_or_wide"], 1)

        # 2. Bad skinny-wire Buck + bare SOT-223 thermal tab + long FB trace -> flags PWR-POLY-001/002/003!
        u2_pads = [
            {"ref": "U2", "pad": "1", "net": "GND", "layer": "F.Cu", "type": "SMD", "x": 30.0, "y": 10.0, "w": 1.0, "h": 1.5},
            {"ref": "U2", "pad": "3", "net": "PWR_5V", "layer": "F.Cu", "type": "SMD", "x": 34.6, "y": 10.0, "w": 1.0, "h": 1.5},
            {"ref": "U2", "pad": "4", "net": "PWR_3V3", "layer": "F.Cu", "type": "SMD", "x": 32.3, "y": 15.0, "w": 3.2, "h": 2.2},
        ]
        bd_bad = {
            "format": "kicad_pcb", "source_path": "<bad>", "sha256": "0" * 64,
            "segments": [
                {"id": "s1", "net": "VIN_12V", "layer": "F.Cu", "x1": 0.0, "y1": 11.0, "x2": 9.5, "y2": 11.0, "width": 0.25},
                {"id": "s2", "net": "SW_5V", "layer": "F.Cu", "x1": 10.5, "y1": 11.0, "x2": 13.0, "y2": 11.0, "width": 0.30},
                {"id": "s3", "net": "PWR_5V", "layer": "F.Cu", "x1": 16.0, "y1": 11.0, "x2": 34.6, "y2": 10.0, "width": 0.30},
                {"id": "s4", "net": "PWR_3V3", "layer": "F.Cu", "x1": 32.3, "y1": 15.0, "x2": 50.0, "y2": 15.0, "width": 0.30},
                {"id": "s5", "net": "BUCK_FB", "layer": "F.Cu", "x1": 10.0, "y1": 12.0, "x2": 28.0, "y2": 12.0, "width": 0.20},
            ],
            "arcs": [], "vias": [{"id": "gv0", "net": "GND", "x": 10.0, "y": 13.0, "diameter": 0.6, "hole": 0.3}],
            "pads": u1_pads + l1_pads + u2_pads,
            "components": [
                {"ref": "U1", "value": "TPS54302", "fp": "SOT-23-6", "side": "TOP", "x": 10.0, "y": 11.5, "bbox": (9.2, 10.6, 10.8, 12.6), "area_mm2": 3.2, "pads": u1_pads},
                {"ref": "L1", "value": "10uH", "fp": "L_6060", "side": "TOP", "x": 14.5, "y": 11.0, "bbox": (12.0, 9.0, 17.0, 13.0), "area_mm2": 20.0, "pads": l1_pads},
                {"ref": "U2", "value": "TLV1117LV33", "fp": "SOT-223", "side": "TOP", "x": 32.3, "y": 12.5, "bbox": (29.5, 9.2, 35.1, 16.1), "area_mm2": 38.0, "pads": u2_pads},
            ],
            "zones": [],
        }
        pc_bad = ra.audit_power_copper(bd_bad)
        rids = {f["rule_id"] for f in pc_bad["findings"]}
        self.assertIn("PWR-POLY-001", rids)
        self.assertIn("PWR-POLY-002", rids)
        self.assertIn("PWR-POLY-003", rids)
        self.assertEqual(pc_bad["sw_skinny"], 1)
        self.assertEqual(pc_bad["bare_thermal_tab_regulators"], 1)
        self.assertEqual(pc_bad["fb_issues"], 1)
        self.assertLess(pc_bad["score"], 50)

    def test_v50_m3_bus_corridor_planner_and_route_aesthetics(self):
        import bus_corridor_planner as bcp
        # 1. Pin-swap ordering eliminates crossings monotonically
        src = [{"id": "PA0", "x": 46.0, "y": 40.0}, {"id": "PA1", "x": 42.0, "y": 40.0}, {"id": "PA2", "x": 44.0, "y": 40.0}]
        dst = [{"id": "J1", "x": 20.0, "y": 65.0}, {"id": "J3", "x": 60.0, "y": 65.0}, {"id": "J2", "x": 40.0, "y": 65.0}]
        assigned = bcp.plan_pin_swap_order(src, dst, sort_axis="x")
        self.assertEqual([(s["id"], d["id"]) for s, d in assigned], [("PA1", "J1"), ("PA2", "J2"), ("PA0", "J3")])

        # 2. River bundle produces 0-clearance-violation parallel 45-deg traces scoring >=95 in audit_route_aesthetics!
        pairs = [
            {"net": f"BUS_{i}", "start": (30.0 + i * 1.2, 10.0), "end": (45.0 + i * 4.0, 34.0)}
            for i in range(6)
        ]
        rv_segs = bcp.plan_river_bundle(pairs, trunk_coord=22.0, trunk_axis="H", pitch_mm=0.55, width_mm=0.20, layer="F.Cu")
        ok, viols = bcp.verify_bundle_clearance(rv_segs, min_clearance_mm=0.18)
        self.assertTrue(ok, f"River bundle must have 0 clearance violations, got {viols}")
        rv_pads = []
        for p in pairs:
            rv_pads.append({"ref": "U1", "pad": p["net"], "net": p["net"], "layer": "F.Cu", "type": "SMD", "x": p["start"][0], "y": p["start"][1], "w": 0.4, "h": 0.8})
            rv_pads.append({"ref": "J1", "pad": p["net"], "net": p["net"], "layer": "F.Cu", "type": "THT", "x": p["end"][0], "y": p["end"][1], "w": 1.4, "h": 1.4})
        rv_vias = bcp.plan_aligned_via_row([p["net"] for p in pairs], (20.0, 20.0), axis="H", pitch_mm=0.90)
        rep_good = ra.audit_board(make_board(rv_segs, pads=rv_pads, vias=rv_vias))
        aes_good = rep_good["summary"]["route_aesthetics"]
        self.assertEqual(rep_good["summary"]["free_space_right_angles"], 0)
        self.assertGreaterEqual(aes_good["bus_parallel_pct"], 70.0)
        self.assertLessEqual(aes_good["detour_p90"], 1.30)
        self.assertEqual(aes_good["via_align_pct"], 100.0)
        self.assertGreaterEqual(aes_good["score"], 95)

        # 3. Star backbone + channel cloning preserves 0% channel skew
        star = bcp.plan_star_backbone("VREF_2V5", (75.0, 30.0), [(15.0, 20.0), (35.0, 20.0), (55.0, 20.0)], spine_axis="H", spine_coord=25.0)
        self.assertTrue(len(star) >= 5)
        cl_s, cl_v = bcp.clone_channel_routes(rv_segs[:4], rv_vias[:2], dx_mm=20.0, dy_mm=0.0, net_map={"BUS_0": "CH2_BUS_0"})
        self.assertEqual(cl_s[0]["net"], "CH2_BUS_0")
        self.assertAlmostEqual(cl_s[0]["x1"] - rv_segs[0]["x1"], 20.0, places=4)

        # 4. Boxy high-detour A* maze (95% orthogonal, 2.5x detour) must score < 75 and flag RT-TOPO-001 & RT-TOPO-002!
        bad_segs = []
        bad_pads = []
        for k in range(6):
            net = f"BAD_{k}"
            y0 = k * 8.0
            # Pad at (0, y0) and (10, y0), routed via huge 100% orthogonal box detour up to y0+15 (len=40mm vs MST=10mm -> 4.0x!)
            bad_pads.append({"ref": "U1", "pad": str(k), "net": net, "layer": "F.Cu", "type": "SMD", "x": 0.0, "y": y0, "w": 0.5, "h": 0.5})
            bad_pads.append({"ref": "J1", "pad": str(k), "net": net, "layer": "F.Cu", "type": "SMD", "x": 10.0, "y": y0, "w": 0.5, "h": 0.5})
            pts = [(0.0, y0), (0.0, y0 + 14.0), (1.0, y0 + 15.0), (9.0, y0 + 15.0), (10.0, y0 + 14.0), (10.0, y0)]
            for m in range(len(pts) - 1):
                bad_segs.append({"id": f"b{k}_{m}", "net": net, "layer": "F.Cu", "x1": pts[m][0], "y1": pts[m][1], "x2": pts[m + 1][0], "y2": pts[m + 1][1], "width": 0.2})
        rep_bad = ra.audit_board(make_board(bad_segs, pads=bad_pads))
        aes_bad = rep_bad["summary"]["route_aesthetics"]
        rids = {f["rule_id"] for f in rep_bad["findings"]["route_aesthetics"]}
        self.assertIn("RT-TOPO-001", rids)
        self.assertIn("RT-TOPO-002", rids)
        self.assertLess(aes_bad["score"], 75)

    def test_v50_m4_archetype_guards_frontend_crossing_and_channel_symmetry(self):
        # 1. Clean 3-channel analog front-end: CH1_IN..CH3_IN clean, 0 crossings, symmetric ADC_1..3 (1.00x)
        clean_segs = [
            {"id": "a1", "net": "CH1_IN", "layer": "F.Cu", "x1": 5.0, "y1": 10.0, "x2": 15.0, "y2": 10.0, "width": 0.2},
            {"id": "a2", "net": "CH2_IN", "layer": "F.Cu", "x1": 5.0, "y1": 25.0, "x2": 15.0, "y2": 25.0, "width": 0.2},
            {"id": "a3", "net": "CH3_IN", "layer": "F.Cu", "x1": 5.0, "y1": 40.0, "x2": 15.0, "y2": 40.0, "width": 0.2},
            {"id": "d1", "net": "SPI_SCK", "layer": "F.Cu", "x1": 40.0, "y1": 5.0, "x2": 40.0, "y2": 45.0, "width": 0.2},
            {"id": "r1", "net": "VREF_1V65", "layer": "B.Cu", "x1": 25.0, "y1": 5.0, "x2": 25.0, "y2": 45.0, "width": 0.3},
            {"id": "o1", "net": "ADC_1", "layer": "F.Cu", "x1": 30.0, "y1": 10.0, "x2": 45.0, "y2": 10.0, "width": 0.2},
            {"id": "o2", "net": "ADC_2", "layer": "F.Cu", "x1": 30.0, "y1": 25.0, "x2": 45.0, "y2": 25.0, "width": 0.2},
            {"id": "o3", "net": "ADC_3", "layer": "F.Cu", "x1": 30.0, "y1": 40.0, "x2": 45.0, "y2": 40.0, "width": 0.2},
        ]
        clean_pads = [
            {"ref": "U1", "pad": str(i), "net": f"ADC_{i}", "layer": "F.Cu", "type": "SMD", "x": 30.0, "y": 10.0 + (i - 1) * 15.0, "w": 0.5, "h": 0.5}
            for i in (1, 2, 3)
        ] + [
            {"ref": "H1", "pad": str(i), "net": f"ADC_{i}", "layer": "ALL", "type": "THT", "x": 45.0, "y": 10.0 + (i - 1) * 15.0, "w": 1.4, "h": 1.4}
            for i in (1, 2, 3)
        ]
        ag_clean = ra.audit_archetype_guards(make_board(clean_segs, pads=clean_pads))
        self.assertEqual(ag_clean["fe_digital_crossings"], 0)
        self.assertEqual(ag_clean["fe_power_ref_crossings"], 0)
        self.assertEqual(ag_clean["asymmetric_channel_groups"], 0)
        self.assertEqual(ag_clean["worst_channel_raw_ratio"], 1.0)

        # 2. Bad: SPI_SCK slashes directly across CH1_IN..CH3_IN + long VREF_1V65 crosses CH1_IN + US1..3_ECHO has 4.0x spread & 2.5x detour!
        bad_segs = [
            {"id": "a1", "net": "CH1_IN", "layer": "F.Cu", "x1": 5.0, "y1": 10.0, "x2": 20.0, "y2": 10.0, "width": 0.2},
            {"id": "a2", "net": "CH2_IN", "layer": "F.Cu", "x1": 5.0, "y1": 25.0, "x2": 20.0, "y2": 25.0, "width": 0.2},
            {"id": "d1", "net": "SPI_SCK", "layer": "B.Cu", "x1": 10.0, "y1": 5.0, "x2": 10.0, "y2": 30.0, "width": 0.2},
            {"id": "r1", "net": "VREF_1V65", "layer": "B.Cu", "x1": 15.0, "y1": 5.0, "x2": 15.0, "y2": 30.0, "width": 0.3},
            # Asymmetric US1..US3_ECHO (US1=10mm straight, US2=20mm straight, US3=45mm huge 3.0x box detour!)
            {"id": "u1", "net": "US1_ECHO", "layer": "F.Cu", "x1": 40.0, "y1": 10.0, "x2": 50.0, "y2": 10.0, "width": 0.2},
            {"id": "u2", "net": "US2_ECHO", "layer": "F.Cu", "x1": 40.0, "y1": 15.0, "x2": 60.0, "y2": 15.0, "width": 0.2},
            {"id": "u3a", "net": "US3_ECHO", "layer": "F.Cu", "x1": 40.0, "y1": 20.0, "x2": 40.0, "y2": 35.0, "width": 0.2},
            {"id": "u3b", "net": "US3_ECHO", "layer": "F.Cu", "x1": 40.0, "y1": 35.0, "x2": 55.0, "y2": 35.0, "width": 0.2},
            {"id": "u3c", "net": "US3_ECHO", "layer": "F.Cu", "x1": 55.0, "y1": 35.0, "x2": 55.0, "y2": 20.0, "width": 0.2},
        ]
        bad_pads = [
            {"ref": "U3", "pad": "1", "net": "US1_ECHO", "layer": "F.Cu", "type": "SMD", "x": 40.0, "y": 10.0, "w": 0.5, "h": 0.5},
            {"ref": "J5", "pad": "1", "net": "US1_ECHO", "layer": "ALL", "type": "THT", "x": 50.0, "y": 10.0, "w": 1.4, "h": 1.4},
            {"ref": "U3", "pad": "2", "net": "US2_ECHO", "layer": "F.Cu", "type": "SMD", "x": 40.0, "y": 15.0, "w": 0.5, "h": 0.5},
            {"ref": "J6", "pad": "1", "net": "US2_ECHO", "layer": "ALL", "type": "THT", "x": 60.0, "y": 15.0, "w": 1.4, "h": 1.4},
            {"ref": "U3", "pad": "3", "net": "US3_ECHO", "layer": "F.Cu", "type": "SMD", "x": 40.0, "y": 20.0, "w": 0.5, "h": 0.5},
            {"ref": "J7", "pad": "1", "net": "US3_ECHO", "layer": "ALL", "type": "THT", "x": 55.0, "y": 20.0, "w": 1.4, "h": 1.4},
        ]
        ag_bad = ra.audit_archetype_guards(make_board(bad_segs, pads=bad_pads))
        rids = {f["rule_id"] for f in ag_bad["findings"]}
        self.assertEqual(ag_bad["fe_digital_crossings"], 2)
        self.assertEqual(ag_bad["fe_power_ref_crossings"], 2)
        self.assertEqual(ag_bad["asymmetric_channel_groups"], 1)
        self.assertIn("ANA-ARCH-001", rids)
        self.assertIn("ANA-ARCH-002", rids)

    def test_v501_preflight_clearance_smd_passthrough_and_planner_primitives(self):
        import bus_corridor_planner as bcp

        # 1. audit_smd_passthrough: catches foreign-net pass-through under 2-pin R1, ignores own-net bridge under R2
        pads = [
            {"ref": "R1", "pad": "1", "net": "NET_A", "layer": "Top Layer", "type": "SMD", "x": 10.0, "y": 10.0, "w": 0.8, "h": 0.8},
            {"ref": "R1", "pad": "2", "net": "NET_B", "layer": "Top Layer", "type": "SMD", "x": 11.6, "y": 10.0, "w": 0.8, "h": 0.8},
            {"ref": "R2", "pad": "1", "net": "OWN",   "layer": "Top Layer", "type": "SMD", "x": 20.0, "y": 10.0, "w": 0.8, "h": 0.8},
            {"ref": "R2", "pad": "2", "net": "OWN",   "layer": "Top Layer", "type": "SMD", "x": 21.6, "y": 10.0, "w": 0.8, "h": 0.8},
            # Adjacent 0.5mm-pitch QFP pads to test fine-pitch preflight grazing
            {"ref": "U3", "pad": "11", "net": "RS485_DE", "layer": "Top Layer", "type": "SMD", "x": 54.15, "y": 43.25, "w": 1.5, "h": 0.30},
            {"ref": "U3", "pad": "12", "net": "RS485_TX", "layer": "Top Layer", "type": "SMD", "x": 54.15, "y": 43.75, "w": 1.5, "h": 0.30},
        ]
        segs = [
            # Foreign net cutting right through R1 center (10.8, 10.0)
            {"id": "pt1", "net": "SIG_X", "layer": "Top Layer", "x1": 10.8, "y1": 8.0, "x2": 10.8, "y2": 12.0, "width": 0.2},
            # Own net connecting R2.1 -> R2.2 (must NOT trigger!)
            {"id": "own1", "net": "OWN", "layer": "Top Layer", "x1": 20.0, "y1": 10.0, "x2": 21.6, "y2": 10.0, "width": 0.2},
            # Premature bend inside U3.12 pad X-span (like our real SmartParking bug!)
            {"id": "bad_qfp", "net": "RS485_DE", "layer": "Top Layer", "x1": 53.65, "y1": 43.25, "x2": 53.45, "y2": 43.45, "width": 0.203},
            # Non-45 deg rogue segment (like AD8231 PWR_VCC 35.72 deg)
            {"id": "bad_ang", "net": "PWR_VCC", "layer": "Bottom Layer", "x1": 77.05, "y1": 43.35, "x2": 79.55, "y2": 41.55, "width": 0.50},
        ]
        bd = make_board(segs, pads=pads)
        pt_hits = ra.audit_smd_passthrough(bd)
        self.assertEqual(len(pt_hits), 1)
        self.assertEqual(pt_hits[0]["ref"], "R1")

        pf = ra.preflight_clearance_check(bd, min_clr_mm=0.145)
        self.assertFalse(pf["passed"])
        self.assertGreaterEqual(pf["clearance_violations"], 1)
        self.assertEqual(pf["non_45_segments"], 1)
        self.assertTrue(any(v["kind"] == "seg-pad" and "U3.12" in v["b"] for v in pf["violations"]))

        # 2. qfp_safe_fanout: exits straight PAST pad tip (x=53.40 -> 53.15) before 45 deg bend -> 0 violations!
        fpts = bcp.qfp_safe_fanout((54.15, 43.25), exit_dir="W", pad_half_len_mm=0.75, tip_clearance_mm=0.25, bend_dir="N", bend_mm=0.20)
        self.assertAlmostEqual(fpts[1][0], 53.15, places=2)
        fsegs = bcp.safe_chamfer_polyline(fpts, net="RS485_DE", layer="Top Layer", width_mm=0.203, chamfer_mm=0.0)
        pf_ok = ra.preflight_clearance_check(make_board(fsegs, pads=pads[4:]), min_clr_mm=0.145)
        self.assertTrue(pf_ok["passed"], f"qfp_safe_fanout should have 0 clearance violations: {pf_ok}")

        # 3. safe_chamfer_polyline: protects branch anchor vertex from being chamfered open!
        pts_branch = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0)]
        segs_prot = bcp.safe_chamfer_polyline(pts_branch, "PWR", "Bottom Layer", 0.5, chamfer_mm=0.5, protected_anchors=[(10.0, 0.0)])
        self.assertEqual(len(segs_prot), 2)
        self.assertEqual((segs_prot[0]["x2"], segs_prot[0]["y2"]), (10.0, 0.0))
        segs_free = bcp.safe_chamfer_polyline(pts_branch, "PWR", "Bottom Layer", 0.5, chamfer_mm=0.5, protected_anchors=[])
        self.assertEqual(len(segs_free), 3)  # chamfered cleanly!

        # 4. plan_l18_return_vias: places <=1.0 mm companion GND via while dodging NC pad (East) & fiducial (West)!
        sv = [{"id": "v1", "net": "SIG1", "x": 30.0, "y": 30.0, "diameter": 0.60, "hole": 0.30}]
        nc_pad = [{"ref": "SW1", "pad": "3", "net": "", "layer": "ALL", "type": "THT", "x": 31.2, "y": 30.0, "w": 1.2, "h": 1.2}]
        placed, unplaced = bcp.plan_l18_return_vias(sv, nc_pad, [], sv, fiducials=[{"x": 28.5, "y": 30.0, "mask_r": 0.90}])
        self.assertEqual(len(placed), 1)
        self.assertEqual(len(unplaced), 0)
        self.assertLessEqual(math.hypot(placed[0]["x"] - 30.0, placed[0]["y"] - 30.0), 1.0)
        self.assertGreaterEqual(ra.pt_rect_dist(placed[0]["x"], placed[0]["y"], 31.2, 30.0, 1.2, 1.2), 0.30 + 0.18 - 1e-3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
