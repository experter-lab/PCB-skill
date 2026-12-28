#!/usr/bin/env python3
"""Regression unit tests for scripts/sch_auditor.py (KiCad 5-9 & EasyEDA Pro .esch2)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sch_auditor as sa


class TestSchAuditor(unittest.TestCase):
    def test_clean_kicad_hierarchical_schematic_scores_A_plus(self):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.join(td, "top.kicad_sch")
            sub = os.path.join(td, "power.kicad_sch")
            with open(root, "w", encoding="utf-8") as f:
                f.write("""(kicad_sch (version 20231120)
  (lib_symbols (symbol "Device:R" (property "Reference" "R")))
  (sheet (at 10 10) (size 20 20)
    (property "Sheetname" "Power")
    (property "Sheetfile" "power.kicad_sch")
    (pin "VOUT" output (at 30 15 0))
  )
  (text "System Power Budget: 5V @ 2A")
)""")
            with open(sub, "w", encoding="utf-8") as f:
                f.write("""(kicad_sch (version 20231120)
  (lib_symbols)
  (hierarchical_label "VOUT")
  (no_connect (at 1 1))
  (symbol (lib_id "power:PWR_FLAG") (property "Reference" "#FLG01") (property "Value" "PWR_FLAG"))
  (symbol (lib_id "Device:C") (unit 1)
    (property "Reference" "C1")
    (property "Value" "10uF 25V X7R")
    (property "Footprint" "Capacitor_SMD:C_0805")
    (property "Datasheet" "https://example.com/c1.pdf")
    (property "MPN" "GRM21BR71E106KA73L")
  )
  (symbol (lib_id "Device:R") (unit 1)
    (property "Reference" "R1")
    (property "Value" "10k 1%")
    (property "Footprint" "Resistor_SMD:R_0603")
    (property "Datasheet" "https://example.com/r1.pdf")
    (property "MPN" "RC0603FR-0710KL")
  )
)""")
            rep = sa.audit_schematic(root)
            s = rep["summary"]
            self.assertEqual(s["referenced_sheets"], 2)
            self.assertEqual(s["orphan_sch_files"], 0)
            self.assertEqual(s["p0_count"], 0)
            self.assertEqual(s["footprint_pct"], 100.0)
            self.assertEqual(s["mpn_bom_pct"], 100.0)
            self.assertEqual(s["cap_rated_pct"], 100.0)
            self.assertEqual(s["res_rated_pct"], 100.0)
            self.assertGreaterEqual(s["score"], 95)

    def test_detects_orphan_unannotated_duplicate_and_missing_footprint(self):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.join(td, "main.kicad_sch")
            orphan = os.path.join(td, "decopling_old.kicad_sch")
            with open(orphan, "w", encoding="utf-8") as f:
                f.write("(kicad_sch (version 20231120))")
            with open(root, "w", encoding="utf-8") as f:
                f.write("""(kicad_sch (version 20231120)
  (symbol (lib_id "Device:R") (unit 1) (property "Reference" "R?") (property "Value" "10k") (property "Footprint" ""))
  (symbol (lib_id "Device:R") (unit 1) (property "Reference" "R1") (property "Value" "10k") (property "Footprint" "R_0603"))
  (symbol (lib_id "Device:R") (unit 1) (property "Reference" "R1") (property "Value" "10k") (property "Footprint" "R_0603"))
)""")
            rep = sa.audit_schematic(root)
            s = rep["summary"]
            self.assertEqual(s["orphan_sch_files"], 1)
            self.assertGreaterEqual(s["p0_count"], 3)

    def test_multi_unit_ic_not_flagged_as_duplicate(self):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.join(td, "mcu.kicad_sch")
            with open(root, "w", encoding="utf-8") as f:
                f.write("""(kicad_sch (version 20231120)
  (symbol (lib_id "MCU:STM32") (unit 1) (property "Reference" "U1") (property "Value" "STM32H7") (property "Footprint" "LQFP-100") (property "MPN" "STM32H753"))
  (symbol (lib_id "MCU:STM32") (unit 2) (property "Reference" "U1") (property "Value" "STM32H7") (property "Footprint" "LQFP-100") (property "MPN" "STM32H753"))
)""")
            rep = sa.audit_schematic(root)
            self.assertEqual(rep["summary"]["p0_count"], 0)
            self.assertEqual(rep["summary"]["unique_parts"], 1)
            self.assertEqual(rep["summary"]["symbol_instances"], 2)

    def test_circuit_pitfall_triggers_txb0104_usbc_and_pandore_targets(self):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.join(td, "mixed.kicad_sch")
            with open(root, "w", encoding="utf-8") as f:
                f.write("""(kicad_sch (version 20231120)
  (label "I2C_SDA")
  (label "I2C_SCL")
  (symbol (lib_id "Logic:TXB0104") (unit 1) (property "Reference" "U1") (property "Value" "TXB0104") (property "Footprint" "TSSOP-14") (property "MPN" "TXB0104PWR"))
  (symbol (lib_id "Conn:USB_C_Receptacle") (unit 1) (property "Reference" "J1") (property "Value" "USB_C") (property "Footprint" "USB_C") (property "MPN" "TYPEC16P"))
  (symbol (lib_id "Isolator:ISO1640") (unit 1) (property "Reference" "U2") (property "Value" "ISO1640") (property "Footprint" "SOIC-8") (property "MPN" "ISO1640BDR"))
  (symbol (lib_id "Device:R_Pack04") (unit 1) (property "Reference" "RN1") (property "Value" "YC124-0R") (property "Footprint" "R_Array_4x0402") (property "MPN" "YC124-JR-070RL"))
  (symbol (lib_id "Conn:RJ45") (unit 1) (property "Reference" "J2") (property "Value" "RJ45") (property "Footprint" "RJ45") (property "MPN" "RJE58"))
)""")
            rep = sa.audit_schematic(root)
            rule_ids = {f["rule_id"] for f in rep["findings"]}
            self.assertIn("SCH-LEVEL-001", rule_ids)
            self.assertIn("EMB-USBC-001", rule_ids)
            self.assertIn("SCH-PINFUNC-001", rule_ids)

    def test_legacy_kicad5_global_label_soup_detection(self):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.join(td, "top.sch")
            with open(root, "w", encoding="utf-8") as f:
                f.write('EESchema Schematic File Version 4\n$Sheet\nF1 "s1.sch"\n$EndSheet\n$Sheet\nF1 "s2.sch"\n$EndSheet\n')
            for idx, nm in enumerate(("s1.sch", "s2.sch"), 1):
                with open(os.path.join(td, nm), "w", encoding="utf-8") as f:
                    glabels = "".join(f"Text GLabel 100 {i*100} 0 50 Input\nSIG_{idx}_{i}\n" for i in range(12))
                    f.write(
                        f'EESchema Schematic File Version 4\n{glabels}'
                        f'$Comp\nL Device:R R{idx}\nU 1 1\nF 1 "10k 1%" H 0 0 50\nF 2 "R_0603" H 0 0 50\nF 4 "RC0603" H 0 0 50 "MPN"\n$EndComp\n'
                    )
            rep = sa.audit_schematic(root)
            self.assertEqual(rep["summary"]["referenced_sheets"], 3)
            self.assertTrue(any(f["rule_id"] == "SCH-HIER-001" for f in rep["findings"]))

    def test_easyeda_esch2_audit(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "1_PWR.esch2")
            with open(p, "w", encoding="utf-8") as f:
                f.write('{"type":"DOCHEAD"}||{"docType":"SCH"}\n')
                f.write('{"type":"COMPONENT","id":"c1"}||{"componentType":"NORMAL"}\n')
                f.write('{"type":"ATTR","id":"a1"}||{"parentId":"c1","key":"Designator","value":"C1"}\n')
                f.write('{"type":"ATTR","id":"a2"}||{"parentId":"c1","key":"Name","value":"10uF 25V X7R"}\n')
                f.write('{"type":"ATTR","id":"a3"}||{"parentId":"c1","key":"Footprint","value":"C0805"}\n')
                f.write('{"type":"ATTR","id":"a4"}||{"parentId":"c1","key":"MPN","value":"CL21B106KAFNNNE"}\n')
            rep = sa.audit_schematic(p)
            self.assertEqual(rep["format"], "easyeda_pro (.esch2)")
            self.assertEqual(rep["summary"]["p0_count"], 0)
            self.assertEqual(rep["summary"]["unique_parts"], 1)
            self.assertEqual(rep["summary"]["cap_rated_pct"], 100.0)

    def test_easyeda_v3_sch_page_detects_two_pin_short(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "1_BUCK.esch2")
            with open(p, "w", encoding="utf-8") as f:
                f.write('{"type":"DOCHEAD"}||{"docType":"SYMBOL","uuid":"sym_cap"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"C_0603","docType":2}\n')
                f.write('{"type":"PIN","id":"p1"}||{"x":-10,"y":0,"partId":""}\n')
                f.write('{"type":"PIN","id":"p2"}||{"x":10,"y":0,"partId":""}\n')
                f.write('{"type":"DOCHEAD"}||{"docType":"SCH_PAGE","uuid":"pg1"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"1_BUCK"}\n')
                f.write('{"type":"COMPONENT","id":"c1"}||{"x":100,"y":100,"rotation":0,"isMirror":false}\n')
                f.write('{"type":"ATTR","id":"a0"}||{"parentId":"c1","key":"Symbol","value":"sym_cap"}\n')
                f.write('{"type":"ATTR","id":"a1"}||{"parentId":"c1","key":"Designator","value":"Cff"}\n')
                f.write('{"type":"ATTR","id":"a2"}||{"parentId":"c1","key":"Name","value":"22pF 50V C0G"}\n')
                f.write('{"type":"ATTR","id":"a3"}||{"parentId":"c1","key":"Footprint","value":"C0603"}\n')
                f.write('{"type":"ATTR","id":"a4"}||{"parentId":"c1","key":"Manufacturer Part","value":"CL10C220JB8NNNC"}\n')
                # Wire drawn straight across both pins (-10..+10 around x=100 -> 90..110)
                f.write('{"type":"LINE","id":"l1"}||{"lineGroup":"w1","startX":80,"startY":100,"endX":120,"endY":100}\n')
            rep = sa.audit_schematic(p)
            self.assertGreaterEqual(rep["summary"]["p0_count"], 1)
            self.assertTrue(any("shorted to the same net" in f["message"] for f in rep["findings"]))

    def test_txb0104_package_suffix_triggers_level_rule(self):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.join(td, "tr.kicad_sch")
            with open(root, "w", encoding="utf-8") as f:
                f.write("""(kicad_sch (version 20231120)
  (hierarchical_label "CAM_I2C1_SDA")
  (symbol (lib_id "Logic:TXB0104RUTR") (unit 1) (property "Reference" "U9") (property "Value" "TXB0104RUTR") (property "Footprint" "UQFN-12") (property "MPN" "TXB0104RUTR"))
)""")
            rep = sa.audit_schematic(root)
            self.assertTrue(any(f["rule_id"] == "SCH-LEVEL-001" for f in rep["findings"]))

    def test_eagle_hash_power_and_spice_on_board_no_ignored(self):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.join(td, "spice_eagle.kicad_sch")
            with open(root, "w", encoding="utf-8") as f:
                f.write("""(kicad_sch (version 20231120)
  (symbol (lib_id "eagle:GND") (unit 1) (property "Reference" "#GND18") (property "Value" "GND") (property "Footprint" ""))
  (symbol (lib_id "Simulation_SPICE:VDC") (in_bom no) (on_board no) (unit 1) (property "Reference" "V1") (property "Value" "5V") (property "Footprint" ""))
  (symbol (lib_id "Device:R") (unit 1) (property "Reference" "R1") (property "Value" "10k 1%") (property "Footprint" "R_0603") (property "MPN" "RC0603"))
)""")
            rep = sa.audit_schematic(root)
            self.assertEqual(rep["summary"]["p0_count"], 0)
            self.assertEqual(rep["summary"]["electrical_parts"], 1)
            self.assertEqual(rep["summary"]["footprint_pct"], 100.0)

    def test_kicad5_ar_f0_annotated_ref_overrides_l_question_mark(self):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.join(td, "mppt.sch")
            with open(root, "w", encoding="utf-8") as f:
                f.write("""EESchema Schematic File Version 4
$Comp
L Project:C C?
U 1 1 5DADB2C3
P 8700 2100
AR Path="/58A68DC9/5DADB2C3" Ref="C?" Part="1"
AR Path="/5DADB2C3" Ref="C8" Part="1"
F 0 "C8" H 8720 2170 50 0000 L CNN
F 1 "10nF" H 8720 2030 50 0000 L CNN
F 2 "LibreSolar:C_0603" H 8700 2100 50 0001 C CNN
F 5 "C0603X7R" H 6600 350 50 0001 C CNN "PartNumber"
F 6 "100V, X7R" H 6100 0 60 0001 C CNN "Remarks"
$EndComp
""")
            rep = sa.audit_schematic(root)
            self.assertEqual(rep["summary"]["p0_count"], 0)
            self.assertEqual(rep["summary"]["unique_parts"], 1)
            self.assertEqual(rep["summary"]["cap_rated_pct"], 100.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
