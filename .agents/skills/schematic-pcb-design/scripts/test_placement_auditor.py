#!/usr/bin/env python3
"""Unit tests for placement_auditor.py (v5.0.0) covering KiCad 5-10 & EasyEDA .epru."""
import json
import os
import sys
import tempfile
import unittest

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import placement_auditor as pa


def _make_kicad_board(footprints_sexpr: str, w: float = 80.0, h: float = 60.0) -> str:
    return f"""(kicad_pcb (version 20260206) (generator "test")
  (gr_rect (start 0 0) (end {w} {h}) (stroke (width 0.15)) (layer "Edge.Cuts"))
{footprints_sexpr}
)
"""


def _fp(ref: str, val: str, fp_name: str, x: float, y: float, pads: list, rot: float = 0.0, layer: str = "F.Cu") -> str:
    pad_lines = []
    for pnum, lx, ly, pw, ph, net, ptype in pads:
        net_s = f'(net "{net}")' if net else ""
        pad_lines.append(f'    (pad "{pnum}" {ptype} rect (at {lx} {ly}) (size {pw} {ph}) (layers "{layer}") {net_s})')
    return (
        f'  (footprint "{fp_name}" (layer "{layer}") (at {x} {y} {rot})\n'
        f'    (property "Reference" "{ref}")\n'
        f'    (property "Value" "{val}")\n'
        + "\n".join(pad_lines)
        + "\n  )"
    )


class TestPlacementAuditor(unittest.TestCase):
    def _write_tmp(self, content: str, suffix: str) -> str:
        fd, path = tempfile.mkstemp(suffix=suffix)
        os.close(fd)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(content)
        self.addCleanup(lambda p=path: os.path.exists(p) and os.remove(p))
        return path

    def test_01_clean_commercial_floorplan_scores_a_plus(self):
        # Balanced 80x60 board: perimeter connectors, MCU center, crystal left (28mm from L1 right),
        # tight decaps <=2mm, QFP corner alcove decap (NOT flagged as overlap), planar bus fanout.
        fps = []
        # 4 perimeter connectors
        fps.append(_fp("J1", "USB_C", "Connector_USB:USB_C", 6, 30, [("1", 0, -2, 1, 1, "+5V", "smd"), ("2", 0, 0, 1, 1, "SIG_A", "smd"), ("3", 0, 2, 1, 1, "GND", "smd")]))
        fps.append(_fp("J2", "OUT1", "Connector_PinHeader:1x04", 40, 5, [("1", -3, 0, 1.5, 1.5, "BUS_1", "thru_hole"), ("2", -1, 0, 1.5, 1.5, "BUS_2", "thru_hole"), ("3", 1, 0, 1.5, 1.5, "BUS_3", "thru_hole"), ("4", 3, 0, 1.5, 1.5, "GND", "thru_hole")]))
        fps.append(_fp("J3", "RS485", "Connector_JST:1x03", 74, 30, [("1", 0, -2, 1.5, 1.5, "TXD", "thru_hole"), ("2", 0, 0, 1.5, 1.5, "RXD", "thru_hole"), ("3", 0, 2, 1.5, 1.5, "GND", "thru_hole")]))
        fps.append(_fp("J4", "DBG", "Connector_PinHeader:1x03", 40, 55, [("1", -2, 0, 1.5, 1.5, "SWDIO", "thru_hole"), ("2", 0, 0, 1.5, 1.5, "SWCLK", "thru_hole"), ("3", 2, 0, 1.5, 1.5, "GND", "thru_hole")]))
        # Central MCU (16-pin QFP with corner empty alcoves!)
        mcu_pads = [
            ("1", -5, -2, 1.2, 0.4, "OSC_IN", "smd"), ("2", -5, 0, 1.2, 0.4, "OSC_OUT", "smd"),
            ("3", -5, 2, 1.2, 0.4, "SIG_A", "smd"), ("4", -2, -5, 0.4, 1.2, "BUS_1", "smd"),
            ("5", 0, -5, 0.4, 1.2, "BUS_2", "smd"), ("6", 2, -5, 0.4, 1.2, "BUS_3", "smd"),
            ("7", 5, -2, 1.2, 0.4, "TXD", "smd"), ("8", 5, 0, 1.2, 0.4, "RXD", "smd"),
            ("9", 5, 2, 1.2, 0.4, "+3.3VA", "smd"), ("10", -2, 5, 0.4, 1.2, "SWDIO", "smd"),
            ("11", 0, 5, 0.4, 1.2, "SWCLK", "smd"), ("12", 2, 5, 0.4, 1.2, "GND", "smd"),
            ("13", -5, -3, 1.2, 0.4, "+3.3VA", "smd"), ("14", 5, -3, 1.2, 0.4, "GND", "smd"),
            ("15", -3, 5, 0.4, 1.2, "GND", "smd"), ("16", 3, -5, 0.4, 1.2, "+3.3VA", "smd"),
        ]
        fps.append(_fp("U1", "STM32", "Package_QFP:LQFP-48", 40, 30, mcu_pads))
        # Decaps tucked into QFP corners (inside U1 outer bbox, but NOT overlapping any U1 pad!)
        fps.append(_fp("C1", "100nF", "Capacitor_SMD:C_0402", 44.5, 34.5, [("1", -0.5, 0, 0.5, 0.5, "+3.3VA", "smd"), ("2", 0.5, 0, 0.5, 0.5, "GND", "smd")]))
        fps.append(_fp("C2", "100nF", "Capacitor_SMD:C_0402", 34.0, 26.5, [("1", -0.5, 0, 0.5, 0.5, "+3.3VA", "smd"), ("2", 0.5, 0, 0.5, 0.5, "GND", "smd")]))
        fps.append(_fp("C3", "100nF", "Capacitor_SMD:C_0402", 44.5, 24.5, [("1", -0.5, 0, 0.5, 0.5, "+3.3VA", "smd"), ("2", 0.5, 0, 0.5, 0.5, "GND", "smd")]))
        # Crystal left of MCU (x=28, y=30), SMPS Buck inductor far right-bottom (x=62, y=48 -> dist=38.5mm!)
        fps.append(_fp("Y1", "8MHz", "Crystal:SMD_3225", 28, 30, [("1", -1, 0, 0.8, 0.8, "OSC_IN", "smd"), ("2", 1, 0, 0.8, 0.8, "OSC_OUT", "smd")]))
        fps.append(_fp("L1", "10uH", "Inductor_SMD:L_6060", 62, 48, [("1", -2.5, 0, 2, 4, "SW_5V", "smd"), ("2", 2.5, 0, 2, 4, "+5V", "smd")]))
        fps.append(_fp("U2", "BUCK", "Package_SO:SOT-23-6", 56, 48, [("1", -1, -1, 0.6, 0.6, "+12V", "smd"), ("2", 1, -1, 0.6, 0.6, "SW_5V", "smd"), ("3", 0, 1, 0.6, 0.6, "GND", "smd")]))
        fps.append(_fp("C10", "100uF", "Capacitor_THT:CP_Radial", 53, 49, [("1", -1.25, 0, 1.5, 1.5, "+12V", "thru_hole"), ("2", 1.25, 0, 1.5, 1.5, "GND", "thru_hole")]))
        # Spread passives across all quadrants for uniform spatial density
        for idx, (px, py) in enumerate([(15, 12), (25, 12), (55, 12), (68, 12), (15, 48), (25, 48), (68, 18), (15, 22)], start=1):
            fps.append(_fp(f"R{idx}", "10k", "Resistor_SMD:R_0603", px, py, [("1", -0.8, 0, 0.7, 0.8, f"SIG_{idx}", "smd"), ("2", 0.8, 0, 0.7, 0.8, "GND", "smd")]))

        p = self._write_tmp(_make_kicad_board("\n".join(fps)), ".kicad_pcb")
        rep = pa.audit_placement(p, min_score=85.0)
        s = rep["summary"]
        self.assertEqual(s["courtyard_overlaps"], 0, "QFP corner alcove decap must NOT trigger false overlap")
        self.assertEqual(s["connector_edge_pct"], 100.0)
        self.assertEqual(s["intruding_headers"], 0)
        self.assertEqual(s["decap_le_4p5mm_pct"], 100.0)
        self.assertGreaterEqual(s["xtal_smps_min_mm"], 30.0)
        self.assertEqual(s["stranded_bulk_caps"], 0)
        self.assertGreaterEqual(s["score"], 95)
        self.assertTrue(s["passed"])

    def test_02_crystal_too_close_to_smps_is_p0_blocker(self):
        fps = [
            _fp("Y1", "8MHz", "Crystal:SMD_3225", 40, 30, [("1", -1, 0, 0.8, 0.8, "OSC_IN", "smd"), ("2", 1, 0, 0.8, 0.8, "OSC_OUT", "smd")]),
            _fp("L1", "10uH", "Inductor_SMD:L_6060", 45, 32, [("1", -2, 0, 2, 4, "SW_5V", "smd"), ("2", 2, 0, 2, 4, "+5V", "smd")]),
        ]
        p = self._write_tmp(_make_kicad_board("\n".join(fps)), ".kicad_pcb")
        rep = pa.audit_placement(p)
        self.assertFalse(rep["summary"]["passed"])
        self.assertGreaterEqual(rep["summary"]["p0_count"], 1)
        self.assertTrue(any(f["rule_id"] == "FLR-ISO-001" and f["severity"] == "P0" for f in rep["findings"]))

    def test_03_buried_intruding_headers_and_far_decaps_penalized(self):
        # Mimics AD8231 V2 flaw: two active ICs at Y=15 & Y=45, a 12-pin header H2 buried right between them at Y=30,
        # and IC VDD pins >5.5mm from their nearest decoupling cap.
        fps = [
            _fp("U1", "AD8231", "Package_DFN:QFN-16", 25, 15, [(str(i), -2 + (i % 4), -2 + (i // 4), 0.4, 0.4, "PWR_5V" if i == 5 else "GND", "smd") for i in range(1, 17)]),
            _fp("U2", "AD8231", "Package_DFN:QFN-16", 55, 15, [(str(i), -2 + (i % 4), -2 + (i // 4), 0.4, 0.4, "PWR_5V" if i == 5 else "GND", "smd") for i in range(1, 17)]),
            _fp("U3", "AD8231", "Package_DFN:QFN-16", 25, 45, [(str(i), -2 + (i % 4), -2 + (i // 4), 0.4, 0.4, "PWR_5V" if i == 5 else "GND", "smd") for i in range(1, 17)]),
            _fp("U4", "AD8231", "Package_DFN:QFN-16", 55, 45, [(str(i), -2 + (i % 4), -2 + (i // 4), 0.4, 0.4, "PWR_5V" if i == 5 else "GND", "smd") for i in range(1, 17)]),
            # Decaps placed 7 mm away from every IC!
            _fp("C1", "100nF", "C_0603", 17, 15, [("1", -0.8, 0, 0.7, 0.8, "PWR_5V", "smd"), ("2", 0.8, 0, 0.7, 0.8, "GND", "smd")]),
            _fp("C2", "100nF", "C_0603", 63, 45, [("1", -0.8, 0, 0.7, 0.8, "PWR_5V", "smd"), ("2", 0.8, 0, 0.7, 0.8, "GND", "smd")]),
            # Buried 8-pin header H2 literally inside the IC hull!
            _fp("H2", "CTRL", "PinHeader_1x08", 40, 30, [(str(i), (i - 4.5) * 2.54, 0, 1.5, 1.5, f"CTRL_{i}", "thru_hole") for i in range(1, 9)]),
            # One perimeter connector
            _fp("J1", "IN1", "TerminalBlock_1x02", 5, 15, [("1", 0, -1.5, 1.5, 1.5, "INP", "thru_hole"), ("2", 0, 1.5, 1.5, 1.5, "INN", "thru_hole")]),
        ]
        p = self._write_tmp(_make_kicad_board("\n".join(fps), w=80, h=60), ".kicad_pcb")
        rep = pa.audit_placement(p)
        s = rep["summary"]
        self.assertEqual(s["intruding_headers"], 1)
        self.assertEqual(s["connector_edge_pct"], 50.0)
        self.assertEqual(s["decap_le_4p5mm_pct"], 0.0)
        self.assertLess(s["score"], 75)
        self.assertFalse(s["passed"])

    def test_04_stranded_bulk_cap_and_ratline_crossing_tangle(self):
        # 10 signals crossing in exact reverse order (classic un-pin-swapped bus) + bulk 100uF 25mm away from Buck IC
        fps = [
            _fp("U1", "TPS54302", "SOT-23-6", 20, 15, [("1", -1, 0, 0.6, 0.6, "VIN_12V", "smd"), ("2", 1, 0, 0.6, 0.6, "GND", "smd")]),
            _fp("C1", "100uF/35V", "CP_Radial", 65, 15, [("1", -1.25, 0, 1.5, 1.5, "VIN_12V", "thru_hole"), ("2", 1.25, 0, 1.5, 1.5, "GND", "thru_hole")]),
            # Reversed bus between top connector J1 and bottom connector J2 -> 10*9/2 = 45 crossings across 10 edges (4.5/edge!)
            _fp("J1", "BUS_A", "HDR_10", 40, 5, [(str(i), (i - 5.5) * 2.54, 0, 1.2, 1.2, f"B{i}", "thru_hole") for i in range(1, 11)]),
            _fp("J2", "BUS_B", "HDR_10", 40, 55, [(str(i), (5.5 - i) * 2.54, 0, 1.2, 1.2, f"B{i}", "thru_hole") for i in range(1, 11)]),
        ]
        p = self._write_tmp(_make_kicad_board("\n".join(fps)), ".kicad_pcb")
        rep = pa.audit_placement(p)
        s = rep["summary"]
        self.assertEqual(s["stranded_bulk_caps"], 1)
        self.assertGreater(s["crossing_density_norm"], 3.0)
        self.assertTrue(any(f["rule_id"] == "FLR-PLANAR-001" for f in rep["findings"]))
        self.assertTrue(any("Stranded bulk" in f["message"] for f in rep["findings"]))

    def test_05_same_side_pad_collision_is_p0(self):
        # Two distinct components with colliding distinct-net pads (2 pairs -> P0)
        fps = [
            _fp("R1", "10k", "R_0603", 20, 20, [("1", -0.8, 0, 1.0, 1.0, "NET_A", "smd"), ("2", 0.8, 0, 1.0, 1.0, "NET_B", "smd")]),
            _fp("R2", "10k", "R_0603", 20.1, 20.1, [("1", -0.8, 0, 1.0, 1.0, "NET_C", "smd"), ("2", 0.8, 0, 1.0, 1.0, "NET_D", "smd")]),
            _fp("R3", "10k", "R_0603", 50, 20, [("1", -0.8, 0, 1.0, 1.0, "NET_E", "smd"), ("2", 0.8, 0, 1.0, 1.0, "NET_F", "smd")]),
            _fp("R4", "10k", "R_0603", 50.1, 20.1, [("1", -0.8, 0, 1.0, 1.0, "NET_G", "smd"), ("2", 0.8, 0, 1.0, 1.0, "NET_H", "smd")]),
        ]
        p = self._write_tmp(_make_kicad_board("\n".join(fps)), ".kicad_pcb")
        rep = pa.audit_placement(p)
        self.assertEqual(rep["summary"]["courtyard_overlaps"], 2)
        self.assertGreaterEqual(rep["summary"]["p0_count"], 1)
        self.assertFalse(rep["summary"]["passed"])

    def test_06_easyeda_epru_native_parsing(self):
        # Minimal synthetic .epru file (mil coordinates: 2000x1500 mil = 50.8x38.1 mm)
        lines = [
            '{"type":"DOCHEAD"}||{"docType":"FOOTPRINT","uuid":"fp-r"}|',
            '{"type":"META"}||{"title":"R0603"}|',
            '{"type":"PAD"}||{"num":"1","centerX":-30,"centerY":0,"defaultPad":{"width":30,"height":35},"hole":{"width":0,"height":0}}|',
            '{"type":"PAD"}||{"num":"2","centerX":30,"centerY":0,"defaultPad":{"width":30,"height":35},"hole":{"width":0,"height":0}}|',
            '{"type":"DOCHEAD"}||{"docType":"FOOTPRINT","uuid":"fp-j"}|',
            '{"type":"META"}||{"title":"HDR-TH_3P"}|',
            '{"type":"PAD"}||{"num":"1","centerX":-100,"centerY":0,"defaultPad":{"width":60,"height":60},"hole":{"width":35,"height":35}}|',
            '{"type":"PAD"}||{"num":"2","centerX":0,"centerY":0,"defaultPad":{"width":60,"height":60},"hole":{"width":35,"height":35}}|',
            '{"type":"PAD"}||{"num":"3","centerX":100,"centerY":0,"defaultPad":{"width":60,"height":60},"hole":{"width":35,"height":35}}|',
            '{"type":"DOCHEAD"}||{"docType":"PCB","uuid":"pcb1"}|',
            '{"type":"POLY"}||{"layerId":11,"path":[0,0,"L",2000,0,"L",2000,1500,"L",0,1500,"L",0,0]}|',
            '{"type":"COMPONENT","id":"c1"}||{"x":1000,"y":150,"angle":0,"layerId":1,"attrs":{"Designator":"J1","Name":"IO","Footprint":"fp-j"}}|',
            '{"type":"COMPONENT","id":"c2"}||{"x":1000,"y":750,"angle":90,"layerId":1,"attrs":{"Designator":"R1","Name":"10k","Footprint":"fp-r"}}|',
            '{"type":"PAD_NET","id":"[\\"n\\",\\"c1\\",\\"1\\"]"}||{"padNet":"SIG_1"}|',
            '{"type":"PAD_NET","id":"[\\"n\\",\\"c1\\",\\"2\\"]"}||{"padNet":"GND"}|',
            '{"type":"PAD_NET","id":"[\\"n\\",\\"c1\\",\\"3\\"]"}||{"padNet":"PWR_3V3"}|',
            '{"type":"PAD_NET","id":"[\\"n\\",\\"c2\\",\\"1\\"]"}||{"padNet":"SIG_1"}|',
            '{"type":"PAD_NET","id":"[\\"n\\",\\"c2\\",\\"2\\"]"}||{"padNet":"GND"}|',
        ]
        p = self._write_tmp("\n".join(lines) + "\n", ".epru")
        rep = pa.audit_placement(p)
        s = rep["summary"]
        self.assertEqual(rep["format"], "easyeda_epru")
        self.assertAlmostEqual(s["board_mm"][0], 50.8, places=1)
        self.assertAlmostEqual(s["board_mm"][1], 38.1, places=1)
        self.assertEqual(s["connectors"], 1)
        self.assertEqual(s["connector_edge_pct"], 100.0)
        self.assertEqual(s["signal_nets_evaluated"], 1)
        self.assertEqual(s["passive_orth_pct"], 100.0)
        self.assertGreaterEqual(s["score"], 85)

    def test_07_terminal_block_stays_connector_while_term_en_is_jumper(self):
        fps = [
            _fp("J1", "PWR_IN", "Connector_TerminalBlock:TerminalBlock_1x02", 5, 30, [("1", 0, -2, 1.5, 1.5, "+12V", "thru_hole"), ("2", 0, 2, 1.5, 1.5, "GND", "thru_hole")]),
            _fp("J11", "TERM_EN", "Connector_PinHeader:PinHeader_1x02", 40, 30, [("1", -1.27, 0, 1.5, 1.5, "A", "thru_hole"), ("2", 1.27, 0, 1.5, 1.5, "B", "thru_hole")]),
        ]
        p = self._write_tmp(_make_kicad_board("\n".join(fps)), ".kicad_pcb")
        rep = pa.audit_placement(p)
        # J1 (TerminalBlock) must be counted as CONNECTOR (on edge -> 100%), while J11 (TERM_EN) is JUMPER (excluded from buried connectors!)
        self.assertEqual(rep["summary"]["connectors"], 1)
        self.assertEqual(rep["summary"]["connector_edge_pct"], 100.0)
        self.assertEqual(rep["summary"]["buried_connectors"], 0)

    def test_08_esd_first_in_line_vs_behind_ic(self):
        # 1. Good: CN1 -> F1 -> D2 (SMBJ15A @ 8 mm from CN1) -> U1 (Buck @ 22 mm from CN1) + J12 -> D3 (SM712 @ 5 mm) -> U4 (@ 18 mm)
        fps_good = [
            _fp("CN1", "DC-005", "DC-IN-TH", 8, 25, [("1", 0, -1, 1.5, 1.5, "DC_RAW", "thru_hole"), ("2", 0, 1, 1.5, 1.5, "GND", "thru_hole")]),
            _fp("F1", "1.5A", "Fuse_1206", 12, 25, [("1", -1, 0, 0.8, 0.8, "DC_RAW", "smd"), ("2", 1, 0, 0.8, 0.8, "VIN_12V", "smd")]),
            _fp("D2", "SMBJ15A", "SMB_TVS", 16, 25, [("1", -1.5, 0, 1.2, 1.2, "VIN_12V", "smd"), ("2", 1.5, 0, 1.2, 1.2, "GND", "smd")]),
            _fp("U1", "TPS54302", "SOT-23-6", 30, 25, [("1", -1, 0, 0.6, 0.6, "VIN_12V", "smd"), ("2", 1, 0, 0.6, 0.6, "GND", "smd")]),
            _fp("J12", "RS485", "TerminalBlock_1x03", 74, 30, [("1", 0, -2, 1.5, 1.5, "BUS_A", "thru_hole"), ("2", 0, 0, 1.5, 1.5, "BUS_B", "thru_hole"), ("3", 0, 2, 1.5, 1.5, "GND", "thru_hole")]),
            _fp("D3", "SM712", "SOT-23-3", 69, 30, [("1", -1, -1, 0.6, 0.6, "BUS_A", "smd"), ("2", -1, 1, 0.6, 0.6, "BUS_B", "smd"), ("3", 1, 0, 0.6, 0.6, "GND", "smd")]),
            _fp("U4", "THVD1450", "SOIC-8", 55, 30, [("6", 1, -1, 0.6, 0.6, "BUS_A", "smd"), ("7", 1, 1, 0.6, 0.6, "BUS_B", "smd"), ("5", -1, 0, 0.6, 0.6, "GND", "smd")]),
        ]
        p_good = self._write_tmp(_make_kicad_board("\n".join(fps_good)), ".kicad_pcb")
        r_good = pa.audit_placement(p_good)
        self.assertEqual(r_good["summary"]["tvs_checked"], 2)
        self.assertEqual(r_good["summary"]["tvs_first_in_line_pct"], 100.0)
        self.assertEqual(r_good["summary"]["misplaced_tvs_count"], 0)

        # 2. Bad: D2 placed BEHIND U1 (28 mm from CN1 vs U1 at 14 mm from CN1) -> must flag MCU-ARCH-001 P1!
        fps_bad = [
            _fp("CN1", "DC-005", "DC-IN-TH", 8, 25, [("1", 0, -1, 1.5, 1.5, "DC_RAW", "thru_hole"), ("2", 0, 1, 1.5, 1.5, "GND", "thru_hole")]),
            _fp("F1", "1.5A", "Fuse_1206", 12, 25, [("1", -1, 0, 0.8, 0.8, "DC_RAW", "smd"), ("2", 1, 0, 0.8, 0.8, "VIN_12V", "smd")]),
            _fp("U1", "TPS54302", "SOT-23-6", 22, 25, [("1", -1, 0, 0.6, 0.6, "VIN_12V", "smd"), ("2", 1, 0, 0.6, 0.6, "GND", "smd")]),
            _fp("D2", "SMBJ15A", "SMB_TVS", 36, 25, [("1", -1.5, 0, 1.2, 1.2, "VIN_12V", "smd"), ("2", 1.5, 0, 1.2, 1.2, "GND", "smd")]),
        ]
        p_bad = self._write_tmp(_make_kicad_board("\n".join(fps_bad)), ".kicad_pcb")
        r_bad = pa.audit_placement(p_bad)
        self.assertEqual(r_bad["summary"]["tvs_checked"], 1)
        self.assertEqual(r_bad["summary"]["tvs_first_in_line_pct"], 0.0)
        self.assertEqual(r_bad["summary"]["misplaced_tvs_count"], 1)
        self.assertTrue(any(f["rule_id"] == "MCU-ARCH-001" and f["severity"] == "P1" for f in r_bad["findings"]))

    def test_09_device_name_json_fallback_and_courtyard_fiducial_mask_guard(self):
        # 1. EasyEDA .epru where importChanges() cleared attrs['Name'] leaving only DeviceName JSON -> D2 SMBJ15A MUST still be audited!
        #    Plus standalone FID2 at (10.5, 4.5) encroaching on J1.1 at (11.5, 4.5) MUST trigger FLR-COURT-001!
        lines = [
            '{"type":"DOCHEAD"}||{"docType":"FOOTPRINT","uuid":"fp-dc"}|',
            '{"type":"META"}||{"title":"DC-IN-TH"}|',
            '{"type":"PAD"}||{"num":"1","centerX":0,"centerY":0,"defaultPad":{"width":60,"height":60},"hole":{"width":35,"height":35}}|',
            '{"type":"PAD"}||{"num":"2","centerX":100,"centerY":0,"defaultPad":{"width":60,"height":60},"hole":{"width":35,"height":35}}|',
            '{"type":"DOCHEAD"}||{"docType":"FOOTPRINT","uuid":"fp-tvs"}|',
            '{"type":"META"}||{"title":"SMB_L4.6-W3.6"}|',
            '{"type":"PAD"}||{"num":"1","centerX":-80,"centerY":0,"defaultPad":{"width":60,"height":60},"hole":{"width":0,"height":0}}|',
            '{"type":"PAD"}||{"num":"2","centerX":80,"centerY":0,"defaultPad":{"width":60,"height":60},"hole":{"width":0,"height":0}}|',
            '{"type":"DOCHEAD"}||{"docType":"PCB","uuid":"pcb-v501"}|',
            '{"type":"POLY"}||{"layerId":11,"path":[0,0,"L",3000,0,"L",3000,2000,"L",0,2000,"L",0,0]}|',
            '{"type":"PAD","id":"fid2"}||{"num":"FID2","layerId":1,"centerX":450,"centerY":200,"defaultPad":{"width":39.37,"height":39.37}}|',
            '{"type":"COMPONENT","id":"c_cn1"}||{"x":400,"y":200,"angle":0,"layerId":1,"attrs":{"Designator":"CN1","Name":"DC-005","Footprint":"fp-dc"}}|',
            '{"type":"COMPONENT","id":"c_d2"}||{"x":700,"y":200,"angle":0,"layerId":1,"attrs":{"Designator":"D2","Footprint":"fp-tvs","DeviceName":"{\\"name\\":\\"SMBJ15A\\",\\"uuid\\":\\"u1\\"}"}}|',
            '{"type":"PAD_NET","id":"[\\"n\\",\\"c_cn1\\",\\"1\\"]"}||{"padNet":"VIN_12V"}|',
            '{"type":"PAD_NET","id":"[\\"n\\",\\"c_cn1\\",\\"2\\"]"}||{"padNet":"GND"}|',
            '{"type":"PAD_NET","id":"[\\"n\\",\\"c_d2\\",\\"1\\"]"}||{"padNet":"VIN_12V"}|',
            '{"type":"PAD_NET","id":"[\\"n\\",\\"c_d2\\",\\"2\\"]"}||{"padNet":"GND"}|',
        ]
        p_ep = self._write_tmp("\n".join(lines) + "\n", ".epru")
        rep = pa.audit_placement(p_ep)
        self.assertEqual(rep["summary"]["tvs_checked"], 1)
        self.assertEqual(rep["summary"]["tvs_first_in_line_pct"], 100.0)
        self.assertGreaterEqual(rep["summary"]["fiducial_mask_conflicts"], 1)
        self.assertTrue(any(f["rule_id"] == "FLR-COURT-001" for f in rep["findings"]))

        # 2. KiCad F.CrtYd overlapping body boxes (no pad overlap, pure body collision!) MUST trigger FLR-COURT-001!
        kc_fp1 = (
            '(footprint "Cap:CP_Elec_8x10" (layer "F.Cu") (at 30 30)\n'
            '  (fp_text reference "C1" (at 0 -5))\n'
            '  (fp_text value "470uF" (at 0 5))\n'
            '  (fp_rect (start -4 -4) (end 4 4) (layer "F.CrtYd"))\n'
            '  (pad "1" thru_hole circle (at -1.5 0) (size 1.4 1.4) (drill 0.8) (net 1 "VIN"))\n'
            '  (pad "2" thru_hole circle (at 1.5 0) (size 1.4 1.4) (drill 0.8) (net 2 "GND"))\n'
            ')'
        )
        kc_fp2 = (
            '(footprint "Inductor:L_7x7" (layer "F.Cu") (at 36 30)\n'
            '  (fp_text reference "L1" (at 0 -5))\n'
            '  (fp_text value "10uH" (at 0 5))\n'
            '  (fp_rect (start -3.5 -3.5) (end 3.5 3.5) (layer "F.CrtYd"))\n'
            '  (pad "1" smd rect (at -2.5 0) (size 1.2 2.0) (net 3 "SW"))\n'
            '  (pad "2" smd rect (at 2.5 0) (size 1.2 2.0) (net 4 "VOUT"))\n'
            ')'
        )
        p_kc = self._write_tmp(_make_kicad_board(kc_fp1 + "\n" + kc_fp2), ".kicad_pcb")
        rep_kc = pa.audit_placement(p_kc)
        self.assertEqual(rep_kc["summary"]["courtyard_overlaps"], 0)
        self.assertEqual(rep_kc["summary"]["body_courtyard_overlaps"], 1)
        self.assertTrue(any(f["rule_id"] == "FLR-COURT-001" for f in rep_kc["findings"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
