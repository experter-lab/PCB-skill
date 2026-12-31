#!/usr/bin/env python3
"""Regression unit tests for scripts/dfa_auditor.py (MLCC flex-crack orientation, V-Cut & screw keepout)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dfa_auditor as da


class TestDfaAuditor(unittest.TestCase):
    def test_parallel_vs_perpendicular_0805_mlcc_near_edge(self):
        with tempfile.TemporaryDirectory() as td:
            pcb = os.path.join(td, "edge_orient.kicad_pcb")
            with open(pcb, "w", encoding="utf-8") as f:
                f.write("""(kicad_pcb (version 20231120)
  (gr_rect (start 0 0) (end 50 50) (layer "Edge.Cuts"))
  (footprint "Capacitor_SMD:C_0805_2012Metric" (layer "F.Cu") (at 20 2.4 0)
    (property "Reference" "C1") (property "Value" "10uF")
    (pad "1" smd roundrect (at -0.95 0) (size 1.0 1.45))
    (pad "2" smd roundrect (at 0.95 0) (size 1.0 1.45))
  )
  (footprint "Capacitor_SMD:C_0805_2012Metric" (layer "F.Cu") (at 30 2.4 90)
    (property "Reference" "C2") (property "Value" "10uF")
    (pad "1" smd roundrect (at -0.95 0) (size 1.0 1.45))
    (pad "2" smd roundrect (at 0.95 0) (size 1.0 1.45))
  )
)""")
            rep = da.audit_dfa(pcb)
            s = rep["summary"]
            # C1 is parallel to top horizontal edge at 2.4 mm -> SAFE; C2 is perpendicular at 2.4 mm -> P1!
            self.assertEqual(s["mlcc_edge_p0"], 0)
            self.assertEqual(s["mlcc_edge_p1"], 1)
            self.assertEqual(rep["flagged_mlccs"]["edge_p1"][0]["ref"], "C2")

    def test_large_mlcc_in_p0_edge_and_screw_fracture_zones(self):
        with tempfile.TemporaryDirectory() as td:
            pcb = os.path.join(td, "fracture.kicad_pcb")
            with open(pcb, "w", encoding="utf-8") as f:
                f.write("""(kicad_pcb (version 20231120)
  (gr_rect (start 0 0) (end 50 50) (layer "Edge.Cuts"))
  (footprint "MountingHole:MountingHole_3.2mm_M3" (layer "F.Cu") (at 5 5)
    (property "Reference" "H1") (property "Value" "M3")
    (pad "" np_thru_hole circle (at 0 0) (size 3.2 3.2) (drill 3.2))
  )
  (footprint "Capacitor_SMD:C_1206_3216Metric" (layer "F.Cu") (at 25 0.9 0)
    (property "Reference" "C10") (property "Value" "22uF")
    (pad "1" smd roundrect (at -1.45 0) (size 1.1 1.7))
    (pad "2" smd roundrect (at 1.45 0) (size 1.1 1.7))
  )
  (footprint "Capacitor_SMD:C_0805_2012Metric" (layer "F.Cu") (at 7.8 5.0 0)
    (property "Reference" "C11") (property "Value" "10uF")
    (pad "1" smd roundrect (at -0.95 0) (size 1.0 1.45))
    (pad "2" smd roundrect (at 0.95 0) (size 1.0 1.45))
  )
  (footprint "Capacitor_SMD:CP_Elec_8x10" (layer "F.Cu") (at 20 0.8 0)
    (property "Reference" "C12") (property "Value" "470uF")
    (pad "1" smd roundrect (at -2.5 0) (size 2.0 2.0))
    (pad "2" smd roundrect (at 2.5 0) (size 2.0 2.0))
  )
)""")
            rep = da.audit_dfa(pcb)
            s = rep["summary"]
            # C12 electrolytic must NOT be counted as ceramic MLCC; C10 -> edge P0; C11 -> screw P0 (2.8 mm from M3)
            self.assertEqual(s["mlcc_total"], 2)
            self.assertEqual(s["mlcc_edge_p0"], 1)
            self.assertEqual(s["mlcc_screw_p0"], 1)
            self.assertEqual(s["p0_count"], 2)

    def test_clean_board_with_fiducials_and_testpoints_passes(self):
        with tempfile.TemporaryDirectory() as td:
            pcb = os.path.join(td, "clean.kicad_pcb")
            with open(pcb, "w", encoding="utf-8") as f:
                f.write("""(kicad_pcb (version 20231120)
  (gr_rect (start 0 0) (end 80 80) (layer "Edge.Cuts"))
  (footprint "MountingHole:MountingHole_3.2mm_M3" (layer "F.Cu") (at 5 5)
    (property "Reference" "H1") (property "Value" "M3")
    (pad "" np_thru_hole circle (at 0 0) (size 3.2 3.2) (drill 3.2))
  )
  (footprint "Fiducial:Fiducial_1mm" (layer "F.Cu") (at 3 75) (property "Reference" "FID1") (property "Value" "FID"))
  (footprint "Fiducial:Fiducial_1mm" (layer "F.Cu") (at 77 75) (property "Reference" "FID2") (property "Value" "FID"))
  (footprint "Fiducial:Fiducial_1mm" (layer "F.Cu") (at 77 10) (property "Reference" "FID3") (property "Value" "FID"))
  (footprint "TestPoint:TestPoint_Pad_1.0mm" (layer "F.Cu") (at 40 40) (property "Reference" "TP1") (property "Value" "3V3"))
  (footprint "Capacitor_SMD:C_0805_2012Metric" (layer "F.Cu") (at 35 35 0)
    (property "Reference" "C1") (property "Value" "10uF")
    (pad "1" smd roundrect (at -0.95 0) (size 1.0 1.45))
    (pad "2" smd roundrect (at 0.95 0) (size 1.0 1.45))
  )
)""")
            rep = da.audit_dfa(pcb)
            s = rep["summary"]
            self.assertEqual(s["p0_count"], 0)
            self.assertEqual(s["p1_count"], 0)
            self.assertEqual(s["fiducials"], 3)
            self.assertEqual(s["test_points"], 1)

    def test_vertical_default_library_pads_true_orientation_immune(self):
        """Even if a library draws 0805 vertically at rot=0, rotating 90 deg makes pads horizontal (parallel to top edge)."""
        with tempfile.TemporaryDirectory() as td:
            pcb = os.path.join(td, "vert_lib.kicad_pcb")
            with open(pcb, "w", encoding="utf-8") as f:
                f.write("""(kicad_pcb (version 20231120)
  (gr_rect (start 0 0) (end 50 50) (layer "Edge.Cuts"))
  (footprint "Custom:C_0805_VertDefault" (layer "F.Cu") (at 20 2.4 90)
    (property "Reference" "C1") (property "Value" "10uF")
    (pad "1" smd roundrect (at 0 -0.95) (size 1.45 1.0))
    (pad "2" smd roundrect (at 0 0.95) (size 1.45 1.0))
  )
)""")
            rep = da.audit_dfa(pcb)
            self.assertEqual(rep["summary"]["mlcc_edge_p1"], 0)

    def test_easyeda_epru_dfa_mlcc_and_fiducials(self):
        with tempfile.TemporaryDirectory() as td:
            epru = os.path.join(td, "sample.epru")
            # 1000 mil = 25.4 mm; board 0..2000 x 0..2000 mil (50.8 x 50.8 mm)
            with open(epru, "w", encoding="utf-8") as f:
                f.write('{"type":"DOCHEAD"}||{"docType":"FOOTPRINT","uuid":"fp_0805"}|\n')
                f.write('{"type":"META","id":"META"}||{"title":"C0805"}|\n')
                f.write('{"type":"PAD","id":"p1"}||{"num":"1","centerX":-37.4,"centerY":0,"layerId":1,"defaultPad":{"width":40,"height":55},"hole":{"width":0,"height":0}}|\n')
                f.write('{"type":"PAD","id":"p2"}||{"num":"2","centerX":37.4,"centerY":0,"layerId":1,"defaultPad":{"width":40,"height":55},"hole":{"width":0,"height":0}}|\n')
                f.write('{"type":"DOCHEAD"}||{"docType":"PCB","uuid":"pcb1"}|\n')
                f.write('{"type":"POLY","id":"edge"}||{"layerId":11,"path":[[0,0,2000,0,2000,2000,0,2000]]}|\n')
                f.write('{"type":"PAD","id":"mh1"}||{"num":"MH1","centerX":196.85,"centerY":196.85,"layerId":12,"hole":{"width":126.0,"height":126.0}}|\n')
                for idx, (fx, fy) in enumerate(((100, 1900), (1900, 1900), (1900, 100)), 1):
                    f.write(f'{{"type":"PAD","id":"fid{idx}"}}||{{"num":"FID{idx}","centerX":{fx},"centerY":{fy},"layerId":1,"hole":{{"width":0,"height":0}}}}|\n')
                # C1 at (1000, 94.5 mil = 2.40 mm) rot=90 -> perpendicular to bottom edge -> P1!
                f.write('{"type":"COMPONENT","id":"c1"}||{"x":1000,"y":94.5,"angle":90,"layerId":1,"attrs":{"Designator":"C1","Name":"10uF","Footprint":"fp_0805"}}|\n')
            rep = da.audit_dfa(epru)
            s = rep["summary"]
            self.assertEqual(s["mounting_holes"], 1)
            self.assertEqual(s["fiducials"], 3)
            self.assertEqual(s["mlcc_total"], 1)
            self.assertEqual(s["mlcc_edge_p1"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
