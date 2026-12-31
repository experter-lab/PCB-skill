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

    def test_easyeda_catches_tps54302_en_single_pullup_absmax(self):
        with tempfile.TemporaryDirectory() as td:
            p_bad = os.path.join(td, "bad_en.esch2")
            with open(p_bad, "w", encoding="utf-8") as f:
                f.write('{"type":"DOCHEAD"}||{"docType":"SYMBOL","uuid":"sym_u1"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"TPS54302DDCR","docType":2}\n')
                f.write('{"type":"PIN","id":"pu_en"}||{"x":20,"y":0,"partId":""}\n')
                f.write('{"type":"ATTR","id":"ae1"}||{"parentId":"pu_en","key":"Pin Number","value":"5"}\n')
                f.write('{"type":"ATTR","id":"ae2"}||{"parentId":"pu_en","key":"Pin Name","value":"EN"}\n')
                f.write('{"type":"DOCHEAD"}||{"docType":"SYMBOL","uuid":"sym_r"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"R_0603","docType":2}\n')
                f.write('{"type":"PIN","id":"pr1"}||{"x":-10,"y":0,"partId":""}\n')
                f.write('{"type":"ATTR","id":"ar1"}||{"parentId":"pr1","key":"Pin Number","value":"1"}\n')
                f.write('{"type":"PIN","id":"pr2"}||{"x":10,"y":0,"partId":""}\n')
                f.write('{"type":"ATTR","id":"ar2"}||{"parentId":"pr2","key":"Pin Number","value":"2"}\n')
                f.write('{"type":"DOCHEAD"}||{"docType":"SYMBOL","uuid":"sym_pwr"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"Power","docType":18}\n')
                f.write('{"type":"PIN","id":"pp1"}||{"x":0,"y":0,"partId":""}\n')
                f.write('{"type":"DOCHEAD"}||{"docType":"SCH_PAGE","uuid":"pg1"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"1_PWR"}\n')
                f.write('{"type":"COMPONENT","id":"u1"}||{"x":100,"y":100,"rotation":0,"isMirror":false}\n')
                f.write('{"type":"ATTR","id":"u1s"}||{"parentId":"u1","key":"Symbol","value":"sym_u1"}\n')
                f.write('{"type":"ATTR","id":"u1d"}||{"parentId":"u1","key":"Designator","value":"U1"}\n')
                f.write('{"type":"ATTR","id":"u1n"}||{"parentId":"u1","key":"Name","value":"TPS54302"}\n')
                f.write('{"type":"ATTR","id":"u1f"}||{"parentId":"u1","key":"Footprint","value":"SOT-23-6"}\n')
                f.write('{"type":"ATTR","id":"u1m"}||{"parentId":"u1","key":"Manufacturer Part","value":"TPS54302DDCR"}\n')
                f.write('{"type":"COMPONENT","id":"r3"}||{"x":150,"y":100,"rotation":0,"isMirror":false}\n')
                f.write('{"type":"ATTR","id":"r3s"}||{"parentId":"r3","key":"Symbol","value":"sym_r"}\n')
                f.write('{"type":"ATTR","id":"r3d"}||{"parentId":"r3","key":"Designator","value":"R3"}\n')
                f.write('{"type":"ATTR","id":"r3n"}||{"parentId":"r3","key":"Name","value":"100K"}\n')
                f.write('{"type":"ATTR","id":"r3f"}||{"parentId":"r3","key":"Footprint","value":"R0603"}\n')
                f.write('{"type":"ATTR","id":"r3m"}||{"parentId":"r3","key":"Manufacturer Part","value":"RC0603"}\n')
                f.write('{"type":"COMPONENT","id":"pf1"}||{"x":180,"y":100,"rotation":0,"isMirror":false}\n')
                f.write('{"type":"ATTR","id":"pf1s"}||{"parentId":"pf1","key":"Symbol","value":"sym_pwr"}\n')
                f.write('{"type":"ATTR","id":"pf1n"}||{"parentId":"pf1","key":"Net","value":"VIN_12V"}\n')
                f.write('{"type":"LINE","id":"w1"}||{"lineGroup":"g1","startX":120,"startY":100,"endX":140,"endY":100}\n')
                f.write('{"type":"LINE","id":"w2"}||{"lineGroup":"g2","startX":160,"startY":100,"endX":180,"endY":100}\n')
            rep = sa.audit_schematic(p_bad)
            self.assertGreaterEqual(rep["summary"]["p0_count"], 1)
            self.assertTrue(any(f["rule_id"] == "SCH-ABSMAX-001" and f["severity"] == "P0" for f in rep["findings"]))

    def test_easyeda_catches_crystal_cl_mismatch(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "xtal.esch2")
            with open(p, "w", encoding="utf-8") as f:
                f.write('{"type":"DOCHEAD"}||{"docType":"SYMBOL","uuid":"sym_y"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"XTAL_4P","docType":2}\n')
                f.write('{"type":"PIN","id":"py1"}||{"x":-10,"y":0,"partId":""}\n')
                f.write('{"type":"ATTR","id":"ay1"}||{"parentId":"py1","key":"Pin Number","value":"1"}\n')
                f.write('{"type":"PIN","id":"py3"}||{"x":10,"y":0,"partId":""}\n')
                f.write('{"type":"ATTR","id":"ay3"}||{"parentId":"py3","key":"Pin Number","value":"3"}\n')
                f.write('{"type":"DOCHEAD"}||{"docType":"SYMBOL","uuid":"sym_c"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"C_0603","docType":2}\n')
                f.write('{"type":"PIN","id":"pc1"}||{"x":0,"y":10,"partId":""}\n')
                f.write('{"type":"ATTR","id":"ac1"}||{"parentId":"pc1","key":"Pin Number","value":"1"}\n')
                f.write('{"type":"PIN","id":"pc2"}||{"x":0,"y":-10,"partId":""}\n')
                f.write('{"type":"ATTR","id":"ac2"}||{"parentId":"pc2","key":"Pin Number","value":"2"}\n')
                f.write('{"type":"DOCHEAD"}||{"docType":"SCH_PAGE","uuid":"pg1"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"2_MCU"}\n')
                f.write('{"type":"COMPONENT","id":"y1"}||{"x":100,"y":100,"rotation":0,"isMirror":false}\n')
                f.write('{"type":"ATTR","id":"y1s"}||{"parentId":"y1","key":"Symbol","value":"sym_y"}\n')
                f.write('{"type":"ATTR","id":"y1d"}||{"parentId":"y1","key":"Designator","value":"Y1"}\n')
                f.write('{"type":"ATTR","id":"y1n"}||{"parentId":"y1","key":"Name","value":"8MHz 20pF"}\n')
                f.write('{"type":"ATTR","id":"y1f"}||{"parentId":"y1","key":"Footprint","value":"SMD3225"}\n')
                f.write('{"type":"ATTR","id":"y1m"}||{"parentId":"y1","key":"Manufacturer Part","value":"X32258MSB4SI"}\n')
                for cid, des, x in (("c15", "C15", 80), ("c16", "C16", 120)):
                    f.write(f'{{"type":"COMPONENT","id":"{cid}"}}||{{"x":{x},"y":80,"rotation":0,"isMirror":false}}\n')
                    f.write(f'{{"type":"ATTR","id":"{cid}s"}}||{{"parentId":"{cid}","key":"Symbol","value":"sym_c"}}\n')
                    f.write(f'{{"type":"ATTR","id":"{cid}d"}}||{{"parentId":"{cid}","key":"Designator","value":"{des}"}}\n')
                    f.write(f'{{"type":"ATTR","id":"{cid}n"}}||{{"parentId":"{cid}","key":"Name","value":"18pF/50V"}}\n')
                    f.write(f'{{"type":"ATTR","id":"{cid}f"}}||{{"parentId":"{cid}","key":"Footprint","value":"C0603"}}\n')
                    f.write(f'{{"type":"ATTR","id":"{cid}m"}}||{{"parentId":"{cid}","key":"Manufacturer Part","value":"CL10C180"}}\n')
                f.write('{"type":"LINE","id":"w1"}||{"lineGroup":"g1","startX":90,"startY":100,"endX":80,"endY":100}\n')
                f.write('{"type":"LINE","id":"w2"}||{"lineGroup":"g1","startX":80,"startY":100,"endX":80,"endY":90}\n')
                f.write('{"type":"LINE","id":"w3"}||{"lineGroup":"g2","startX":110,"startY":100,"endX":120,"endY":100}\n')
                f.write('{"type":"LINE","id":"w4"}||{"lineGroup":"g2","startX":120,"startY":100,"endX":120,"endY":90}\n')
            rep = sa.audit_schematic(p)
            self.assertTrue(any(f["rule_id"] == "SCH-XTAL-001" and f["severity"] == "P0" for f in rep["findings"]))

    def test_easyeda_catches_reverse_led_and_inverted_pin1_symbol(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "led.esch2")
            with open(p, "w", encoding="utf-8") as f:
                f.write('{"type":"DOCHEAD"}||{"docType":"SYMBOL","uuid":"sym_led"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"KT-0603R","docType":2}\n')
                f.write('{"type":"PIN","id":"pl1"}||{"x":0,"y":10,"partId":""}\n')
                f.write('{"type":"ATTR","id":"al1"}||{"parentId":"pl1","key":"Pin Number","value":"1"}\n')
                f.write('{"type":"ATTR","id":"al2"}||{"parentId":"pl1","key":"Pin Name","value":"A"}\n')
                f.write('{"type":"PIN","id":"pl2"}||{"x":0,"y":-10,"partId":""}\n')
                f.write('{"type":"ATTR","id":"al3"}||{"parentId":"pl2","key":"Pin Number","value":"2"}\n')
                f.write('{"type":"ATTR","id":"al4"}||{"parentId":"pl2","key":"Pin Name","value":"K"}\n')
                f.write('{"type":"DOCHEAD"}||{"docType":"SYMBOL","uuid":"sym_gnd"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"GND","docType":18}\n')
                f.write('{"type":"PIN","id":"pg1"}||{"x":0,"y":0,"partId":""}\n')
                f.write('{"type":"DOCHEAD"}||{"docType":"SCH_PAGE","uuid":"pg1"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"3_LED"}\n')
                f.write('{"type":"COMPONENT","id":"l5"}||{"x":100,"y":100,"rotation":0,"isMirror":false}\n')
                f.write('{"type":"ATTR","id":"l5s"}||{"parentId":"l5","key":"Symbol","value":"sym_led"}\n')
                f.write('{"type":"ATTR","id":"l5d"}||{"parentId":"l5","key":"Designator","value":"LED5"}\n')
                f.write('{"type":"ATTR","id":"l5n"}||{"parentId":"l5","key":"Name","value":"RED"}\n')
                f.write('{"type":"ATTR","id":"l5f"}||{"parentId":"l5","key":"Footprint","value":"LED0603"}\n')
                f.write('{"type":"ATTR","id":"l5m"}||{"parentId":"l5","key":"Supplier Part","value":"C2286"}\n')
                f.write('{"type":"COMPONENT","id":"g1"}||{"x":100,"y":120,"rotation":0,"isMirror":false}\n')
                f.write('{"type":"ATTR","id":"g1s"}||{"parentId":"g1","key":"Symbol","value":"sym_gnd"}\n')
                f.write('{"type":"ATTR","id":"g1n"}||{"parentId":"g1","key":"Net","value":"GND"}\n')
                f.write('{"type":"LINE","id":"w1"}||{"lineGroup":"g1","startX":100,"startY":110,"endX":100,"endY":120}\n')
            rep = sa.audit_schematic(p)
            r_sevs = [(f["rule_id"], f["severity"]) for f in rep["findings"]]
            self.assertIn(("SCH-POLARITY-001", "P0"), r_sevs)
            self.assertIn(("SCH-POLARITY-001", "P1"), r_sevs)

    def test_easyeda_catches_4pin_switch_split_net_and_pcb_parity_drift(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "sw.esch2")
            with open(p, "w", encoding="utf-8") as f:
                f.write('{"type":"DOCHEAD"}||{"docType":"SYMBOL","uuid":"sym_sw"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"SW_4P","docType":2}\n')
                for num, px, py in (("1", -10, 10), ("2", 10, 10), ("3", -10, -10), ("4", 10, -10)):
                    f.write(f'{{"type":"PIN","id":"ps{num}"}}||{{"x":{px},"y":{py},"partId":""}}\n')
                    f.write(f'{{"type":"ATTR","id":"as{num}"}}||{{"parentId":"ps{num}","key":"Pin Number","value":"{num}"}}\n')
                f.write('{"type":"DOCHEAD"}||{"docType":"SYMBOL","uuid":"sym_nf"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"NetPort","docType":19}\n')
                f.write('{"type":"PIN","id":"pn1"}||{"x":0,"y":0,"partId":""}\n')
                f.write('{"type":"DOCHEAD"}||{"docType":"SCH_PAGE","uuid":"pg1"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"2_SW"}\n')
                f.write('{"type":"COMPONENT","id":"sw2"}||{"x":100,"y":100,"rotation":0,"isMirror":false}\n')
                f.write('{"type":"ATTR","id":"s2s"}||{"parentId":"sw2","key":"Symbol","value":"sym_sw"}\n')
                f.write('{"type":"ATTR","id":"s2d"}||{"parentId":"sw2","key":"Designator","value":"SW2"}\n')
                f.write('{"type":"ATTR","id":"s2n"}||{"parentId":"sw2","key":"Name","value":"KEY1"}\n')
                f.write('{"type":"ATTR","id":"s2f"}||{"parentId":"sw2","key":"Footprint","value":"SW4P"}\n')
                f.write('{"type":"ATTR","id":"s2m"}||{"parentId":"sw2","key":"Supplier Part","value":"C318884"}\n')
                f.write('{"type":"COMPONENT","id":"np1"}||{"x":80,"y":110,"rotation":0,"isMirror":false}\n')
                f.write('{"type":"ATTR","id":"np1s"}||{"parentId":"np1","key":"Symbol","value":"sym_nf"}\n')
                f.write('{"type":"ATTR","id":"np1n"}||{"parentId":"np1","key":"Net","value":"KEY1"}\n')
                f.write('{"type":"COMPONENT","id":"np2"}||{"x":120,"y":110,"rotation":0,"isMirror":false}\n')
                f.write('{"type":"ATTR","id":"np2s"}||{"parentId":"np2","key":"Symbol","value":"sym_nf"}\n')
                f.write('{"type":"ATTR","id":"np2n"}||{"parentId":"np2","key":"Net","value":"SPLIT_NET"}\n')
                f.write('{"type":"LINE","id":"w1"}||{"lineGroup":"g1","startX":80,"startY":110,"endX":90,"endY":110}\n')
                f.write('{"type":"LINE","id":"w2"}||{"lineGroup":"g2","startX":110,"startY":110,"endX":120,"endY":110}\n')
            # Also create a PCB board.json that secretly patched pin 2 to KEY1 (forbidden parity drift!)
            pcb_json = os.path.join(td, "board.json")
            with open(pcb_json, "w", encoding="utf-8") as bf:
                bf.write('{"pads":[{"designator":"SW2","pad_num":"1","net":"KEY1"},{"designator":"SW2","pad_num":"2","net":"KEY1"}]}')
            rep = sa.audit_schematic(p, pcb_board_path=pcb_json)
            rule_ids = {f["rule_id"] for f in rep["findings"]}
            self.assertIn("SCH-PINFUNC-001", rule_ids)
            self.assertIn("SCH-PARITY-001", rule_ids)

    def test_easyeda_catches_spdt_power_switch_gnd_short(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "sw_short.esch2")
            with open(p, "w", encoding="utf-8") as f:
                f.write('{"type":"DOCHEAD"}||{"docType":"SYMBOL","uuid":"sym_sw3"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"SS-12D10L5","docType":2}\n')
                for num, px in (("1", -10), ("2", 0), ("3", 10)):
                    f.write(f'{{"type":"PIN","id":"p{num}"}}||{{"x":{px},"y":0,"partId":""}}\n')
                    f.write(f'{{"type":"ATTR","id":"a{num}"}}||{{"parentId":"p{num}","key":"Pin Number","value":"{num}"}}\n')
                f.write('{"type":"DOCHEAD"}||{"docType":"SYMBOL","uuid":"sym_dc"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"DC-005","docType":2}\n')
                f.write('{"type":"PIN","id":"pd1"}||{"x":10,"y":0,"partId":""}\n')
                f.write('{"type":"ATTR","id":"ad1"}||{"parentId":"pd1","key":"Pin Number","value":"1"}\n')
                f.write('{"type":"DOCHEAD"}||{"docType":"SYMBOL","uuid":"sym_pwr"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"Power","docType":18}\n')
                f.write('{"type":"PIN","id":"pp1"}||{"x":0,"y":0,"partId":""}\n')
                f.write('{"type":"DOCHEAD"}||{"docType":"SCH_PAGE","uuid":"pg1"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"1_PWR"}\n')
                f.write('{"type":"COMPONENT","id":"dc1"}||{"x":50,"y":100,"rotation":0,"isMirror":false}\n')
                f.write('{"type":"ATTR","id":"dc1s"}||{"parentId":"dc1","key":"Symbol","value":"sym_dc"}\n')
                f.write('{"type":"ATTR","id":"dc1d"}||{"parentId":"dc1","key":"Designator","value":"DC1"}\n')
                f.write('{"type":"ATTR","id":"dc1n"}||{"parentId":"dc1","key":"Name","value":"DC-005"}\n')
                f.write('{"type":"ATTR","id":"dc1f"}||{"parentId":"dc1","key":"Footprint","value":"DC-005"}\n')
                f.write('{"type":"ATTR","id":"dc1m"}||{"parentId":"dc1","key":"Supplier Part","value":"C381116"}\n')
                f.write('{"type":"COMPONENT","id":"sw1"}||{"x":100,"y":100,"rotation":0,"isMirror":false}\n')
                f.write('{"type":"ATTR","id":"sw1s"}||{"parentId":"sw1","key":"Symbol","value":"sym_sw3"}\n')
                f.write('{"type":"ATTR","id":"sw1d"}||{"parentId":"sw1","key":"Designator","value":"SW1"}\n')
                f.write('{"type":"ATTR","id":"sw1n"}||{"parentId":"sw1","key":"Name","value":"SS-12D10L5"}\n')
                f.write('{"type":"ATTR","id":"sw1f"}||{"parentId":"sw1","key":"Footprint","value":"SW-TH"}\n')
                f.write('{"type":"ATTR","id":"sw1m"}||{"parentId":"sw1","key":"Supplier Part","value":"C319012"}\n')
                f.write('{"type":"COMPONENT","id":"n_vcc"}||{"x":90,"y":120,"rotation":0,"isMirror":false}\n')
                f.write('{"type":"ATTR","id":"nv1"}||{"parentId":"n_vcc","key":"Symbol","value":"sym_pwr"}\n')
                f.write('{"type":"ATTR","id":"nv2"}||{"parentId":"n_vcc","key":"Net","value":"VCC_IN"}\n')
                f.write('{"type":"COMPONENT","id":"n_gnd"}||{"x":110,"y":120,"rotation":0,"isMirror":false}\n')
                f.write('{"type":"ATTR","id":"ng1"}||{"parentId":"n_gnd","key":"Symbol","value":"sym_pwr"}\n')
                f.write('{"type":"ATTR","id":"ng2"}||{"parentId":"n_gnd","key":"Net","value":"GND"}\n')
                # Pin 2 (common at 100,100) connected to DC1.1 (60,100); Pin 1 (90,100) -> VCC_IN; Pin 3 (110,100) -> GND
                f.write('{"type":"LINE","id":"w1"}||{"lineGroup":"g1","startX":60,"startY":100,"endX":60,"endY":80}\n')
                f.write('{"type":"LINE","id":"w2"}||{"lineGroup":"g1","startX":60,"startY":80,"endX":100,"endY":80}\n')
                f.write('{"type":"LINE","id":"w3"}||{"lineGroup":"g1","startX":100,"startY":80,"endX":100,"endY":100}\n')
                f.write('{"type":"LINE","id":"w4"}||{"lineGroup":"g2","startX":90,"startY":100,"endX":90,"endY":120}\n')
                f.write('{"type":"LINE","id":"w5"}||{"lineGroup":"g3","startX":110,"startY":100,"endX":110,"endY":120}\n')
            rep = sa.audit_schematic(p)
            self.assertTrue(any(f["rule_id"] == "SCH-SW-001" and f["severity"] == "P0" for f in rep["findings"]))

    def test_easyeda_inamp_ref_open_loop_blocked_and_dual_feedback_passes(self):
        def _build_sch(path: str, dual_fb: bool):
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"type":"DOCHEAD"}||{"docType":"SYMBOL","uuid":"sym_inamp"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"AD8231","docType":2}\n')
                f.write('{"type":"PIN","id":"pi_ref"}||{"x":0,"y":-10,"partId":""}\n')
                f.write('{"type":"ATTR","id":"ai1"}||{"parentId":"pi_ref","key":"Pin Number","value":"9"}\n')
                f.write('{"type":"ATTR","id":"ai2"}||{"parentId":"pi_ref","key":"Pin Name","value":"REF"}\n')
                f.write('{"type":"DOCHEAD"}||{"docType":"SYMBOL","uuid":"sym_op"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"OPA365","docType":2}\n')
                f.write('{"type":"PIN","id":"po_out"}||{"x":10,"y":0,"partId":""}\n')
                f.write('{"type":"ATTR","id":"ao1"}||{"parentId":"po_out","key":"Pin Number","value":"1"}\n')
                f.write('{"type":"ATTR","id":"ao2"}||{"parentId":"po_out","key":"Pin Name","value":"OUT"}\n')
                f.write('{"type":"PIN","id":"po_inm"}||{"x":-10,"y":10,"partId":""}\n')
                f.write('{"type":"ATTR","id":"ao3"}||{"parentId":"po_inm","key":"Pin Number","value":"4"}\n')
                f.write('{"type":"ATTR","id":"ao4"}||{"parentId":"po_inm","key":"Pin Name","value":"IN-"}\n')
                f.write('{"type":"DOCHEAD"}||{"docType":"SYMBOL","uuid":"sym_r"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"R_0603","docType":2}\n')
                f.write('{"type":"PIN","id":"pr1"}||{"x":-10,"y":0,"partId":""}\n')
                f.write('{"type":"ATTR","id":"ar1"}||{"parentId":"pr1","key":"Pin Number","value":"1"}\n')
                f.write('{"type":"PIN","id":"pr2"}||{"x":10,"y":0,"partId":""}\n')
                f.write('{"type":"ATTR","id":"ar2"}||{"parentId":"pr2","key":"Pin Number","value":"2"}\n')
                f.write('{"type":"DOCHEAD"}||{"docType":"SCH_PAGE","uuid":"pg1"}\n')
                f.write('{"type":"META","id":"META"}||{"title":"1_REF"}\n')
                f.write('{"type":"COMPONENT","id":"u14"}||{"x":50,"y":100,"rotation":0,"isMirror":false}\n')
                f.write('{"type":"ATTR","id":"u14s"}||{"parentId":"u14","key":"Symbol","value":"sym_op"}\n')
                f.write('{"type":"ATTR","id":"u14d"}||{"parentId":"u14","key":"Designator","value":"U14"}\n')
                f.write('{"type":"ATTR","id":"u14n"}||{"parentId":"u14","key":"Name","value":"OPA365"}\n')
                f.write('{"type":"ATTR","id":"u14f"}||{"parentId":"u14","key":"Footprint","value":"SOT-23-5"}\n')
                f.write('{"type":"ATTR","id":"u14m"}||{"parentId":"u14","key":"Manufacturer Part","value":"OPA365AIDBVR"}\n')
                f.write('{"type":"COMPONENT","id":"r34"}||{"x":90,"y":100,"rotation":0,"isMirror":false}\n')
                f.write('{"type":"ATTR","id":"r34s"}||{"parentId":"r34","key":"Symbol","value":"sym_r"}\n')
                f.write('{"type":"ATTR","id":"r34d"}||{"parentId":"r34","key":"Designator","value":"R34"}\n')
                f.write('{"type":"ATTR","id":"r34n"}||{"parentId":"r34","key":"Name","value":"22R"}\n')
                f.write('{"type":"ATTR","id":"r34f"}||{"parentId":"r34","key":"Footprint","value":"R0603"}\n')
                f.write('{"type":"ATTR","id":"r34m"}||{"parentId":"r34","key":"Manufacturer Part","value":"RC0603"}\n')
                f.write('{"type":"COMPONENT","id":"u3"}||{"x":140,"y":110,"rotation":0,"isMirror":false}\n')
                f.write('{"type":"ATTR","id":"u3s"}||{"parentId":"u3","key":"Symbol","value":"sym_inamp"}\n')
                f.write('{"type":"ATTR","id":"u3d"}||{"parentId":"u3","key":"Designator","value":"U3"}\n')
                f.write('{"type":"ATTR","id":"u3n"}||{"parentId":"u3","key":"Name","value":"AD8231"}\n')
                f.write('{"type":"ATTR","id":"u3f"}||{"parentId":"u3","key":"Footprint","value":"LFCSP-16(4X4)"}\n')
                f.write('{"type":"ATTR","id":"u3m"}||{"parentId":"u3","key":"Manufacturer Part","value":"AD8231ACPZ"}\n')
                # U14.OUT (60,100) -> R34.1 (80,100); R34.2 (100,100) -> U3.REF (140,100)
                f.write('{"type":"LINE","id":"w1"}||{"lineGroup":"g1","startX":60,"startY":100,"endX":80,"endY":100}\n')
                f.write('{"type":"LINE","id":"w2"}||{"lineGroup":"g2","startX":100,"startY":100,"endX":140,"endY":100}\n')
                if not dual_fb:
                    # Open-loop: U14.IN- (40,110) tied directly to U14.OUT (60,100) BEFORE R34!
                    f.write('{"type":"LINE","id":"w3"}||{"lineGroup":"g1","startX":40,"startY":110,"endX":60,"endY":110}\n')
                    f.write('{"type":"LINE","id":"w4"}||{"lineGroup":"g1","startX":60,"startY":110,"endX":60,"endY":100}\n')
                else:
                    # In-the-Loop Dual Feedback: R62 (1K) connects U3.REF load side (100,100) back to U14.IN- (40,110)
                    f.write('{"type":"COMPONENT","id":"r62"}||{"x":70,"y":120,"rotation":0,"isMirror":false}\n')
                    f.write('{"type":"ATTR","id":"r62s"}||{"parentId":"r62","key":"Symbol","value":"sym_r"}\n')
                    f.write('{"type":"ATTR","id":"r62d"}||{"parentId":"r62","key":"Designator","value":"R62"}\n')
                    f.write('{"type":"ATTR","id":"r62n"}||{"parentId":"r62","key":"Name","value":"1K"}\n')
                    f.write('{"type":"ATTR","id":"r62f"}||{"parentId":"r62","key":"Footprint","value":"R0603"}\n')
                    f.write('{"type":"ATTR","id":"r62m"}||{"parentId":"r62","key":"Manufacturer Part","value":"RC0603"}\n')
                    f.write('{"type":"LINE","id":"w3"}||{"lineGroup":"g3","startX":40,"startY":110,"endX":40,"endY":120}\n')
                    f.write('{"type":"LINE","id":"w4"}||{"lineGroup":"g3","startX":40,"startY":120,"endX":60,"endY":120}\n')
                    f.write('{"type":"LINE","id":"w5"}||{"lineGroup":"g2","startX":80,"startY":120,"endX":100,"endY":120}\n')
                    f.write('{"type":"LINE","id":"w6"}||{"lineGroup":"g2","startX":100,"startY":120,"endX":100,"endY":100}\n')

        with tempfile.TemporaryDirectory() as td:
            p_bad = os.path.join(td, "openloop.esch2")
            p_ok = os.path.join(td, "dualfb.esch2")
            _build_sch(p_bad, dual_fb=False)
            _build_sch(p_ok, dual_fb=True)
            rep_bad = sa.audit_schematic(p_bad)
            rep_ok = sa.audit_schematic(p_ok)
            self.assertTrue(any(f["rule_id"] == "SCH-ANA-001" and f["severity"] == "P0" for f in rep_bad["findings"]))
            self.assertEqual(rep_ok["summary"]["p0_count"], 0)
            # Also verify LFCSP-16(4X4) does NOT trigger multi-element resistor array false positive!
            self.assertFalse(any("multi-element resistor array" in f["message"] for f in rep_ok["findings"]))

    def test_kicad6_catches_tps54302_en_absmax_and_inamp_openloop_ref(self):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.join(td, "kicad_phys.kicad_sch")
            with open(root, "w", encoding="utf-8") as f:
                f.write("""(kicad_sch (version 20231120)
  (lib_symbols
    (symbol "Reg:TPS54302"
      (symbol "TPS54302_1_1"
        (pin input line (at 10 0 180) (length 2.54) (name "EN") (number "5"))
      )
    )
    (symbol "Device:R"
      (symbol "R_1_1"
        (pin passive line (at -5 0 0) (length 2.54) (name "~") (number "1"))
        (pin passive line (at 5 0 180) (length 2.54) (name "~") (number "2"))
      )
    )
    (symbol "power:+12V"
      (symbol "+12V_1_1"
        (pin power_in line (at 0 0 90) (length 0) (name "+12V") (number "1"))
      )
    )
    (symbol "Amp:AD8231"
      (symbol "AD8231_1_1"
        (pin input line (at 0 -5 90) (length 2.54) (name "REF") (number "9"))
      )
    )
    (symbol "Amp:OPA365"
      (symbol "OPA365_1_1"
        (pin output line (at 5 0 180) (length 2.54) (name "OUT") (number "1"))
        (pin input line (at -5 5 0) (length 2.54) (name "IN-") (number "4"))
      )
    )
  )
  (symbol (lib_id "Reg:TPS54302") (at 50 50 0) (unit 1)
    (property "Reference" "U1") (property "Value" "TPS54302") (property "Footprint" "SOT-23-6") (property "MPN" "TPS54302DDCR")
  )
  (symbol (lib_id "Device:R") (at 75 50 0) (unit 1)
    (property "Reference" "R3") (property "Value" "100k") (property "Footprint" "R_0603") (property "MPN" "RC0603")
  )
  (symbol (lib_id "power:+12V") (at 90 50 0) (unit 1)
    (property "Reference" "#PWR01") (property "Value" "+12V")
  )
  (wire (pts (xy 60 50) (xy 70 50)))
  (wire (pts (xy 80 50) (xy 90 50)))

  (symbol (lib_id "Amp:OPA365") (at 50 100 0) (unit 1)
    (property "Reference" "U14") (property "Value" "OPA365") (property "Footprint" "SOT-23-5") (property "MPN" "OPA365AIDBVR")
  )
  (symbol (lib_id "Device:R") (at 70 100 0) (unit 1)
    (property "Reference" "R34") (property "Value" "100R") (property "Footprint" "R_0603") (property "MPN" "RC0603")
  )
  (symbol (lib_id "Amp:AD8231") (at 90 95 0) (unit 1)
    (property "Reference" "U3") (property "Value" "AD8231") (property "Footprint" "LFCSP-16") (property "MPN" "AD8231ACPZ")
  )
  (wire (pts (xy 55 100) (xy 65 100)))
  (wire (pts (xy 45 95) (xy 55 95)))
  (wire (pts (xy 55 95) (xy 55 100)))
  (wire (pts (xy 75 100) (xy 90 100)))
  (label "VREF_1V65" (at 82 100 0))
)""")
            rep = sa.audit_schematic(root)
            p0_rules = {f["rule_id"] for f in rep["findings"] if f["severity"] == "P0"}
            self.assertIn("SCH-ABSMAX-001", p0_rules)
            self.assertIn("SCH-ANA-001", p0_rules)


if __name__ == "__main__":
    unittest.main(verbosity=2)
