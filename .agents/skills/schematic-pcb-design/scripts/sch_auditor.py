#!/usr/bin/env python3
"""
Multi-format schematic architecture, hygiene & circuit-risk auditor (zero third-party dependencies).
Supports:
  - KiCad 6/7/8/9 hierarchical schematics (.kicad_sch)
  - KiCad 5 legacy hierarchical schematics (.sch)
  - EasyEDA Pro native schematics (.esch2, .epru, .epro2 archive, or directory containing *.esch2)

Exit codes:
  0: Zero P0 blocking findings
  1: One or more P0 blocking findings (unannotated refs, duplicate refs, 2-pin same-net shorts, missing footprints)
  2: Invalid or unreadable input path
"""
import argparse
import collections
import glob
import hashlib
import json
import math
import os
import re
import sys
import zipfile

AUDITOR_VERSION = "4.5.0"

LOW_EN_ABSMAX_ICS = (
    "TPS54302", "TPS54202", "TPS54331", "TPS54231", "TPS54560", "TPS54360",
    "LMR14030", "LMR14020", "LMR14050",
)
INAMP_ICS = (
    "AD8231", "AD8221", "AD8220", "AD8226", "AD8421", "AD8429", "AD620", "AD623",
    "INA128", "INA129", "INA333", "INA826", "INA828", "INA849", "LT1167",
)
OPAMP_HINTS = (
    "OPA", "LMV", "TLV", "AD86", "AD85", "AD80", "MCP6", "TSV", "LM358", "LM324",
    "TL07", "TL08", "NE5532", "LMC6", "MAX4", "ISL28", "LT1", "LTC6", "ADA4",
)
HIGH_VOLT_NET_RE = re.compile(r'(?:^|[^0-9])(?:9|1[0-9]|2[0-9]|3[0-9]|4[0-9]|5[0-9]|60)\s*V(?:$|[^A-Z0-9])', re.I)
POS_PWR_NET_RE = re.compile(r'(?:^|[_-])(?:VCC|VDD|PWR|VIN|VBUS|3V3|5V|12V|24V|\+3V3|\+5V|\+12V)', re.I)
GND_NET_RE = re.compile(r'^(?:GND|AGND|PGND|DGND|VSS|VSSA|GNDA|GNDP)(?:$|[_0-9])', re.I)
PF_VAL_RE = re.compile(r'(\d+(?:\.\d+)?)\s*pF\b', re.I)
CL_ANNOT_RE = re.compile(r'(?:CL\s*[=:]?\s*|\b)(\d+(?:\.\d+)?)\s*pF\b', re.I)
FERRO_DIEL_RE = re.compile(r'\b(?:X7R|X5R|X6S|X7S|Y5V|Z5U)\b', re.I)
C0G_DIEL_RE = re.compile(r'\b(?:C0G|NP0|NPO|FILM|PPS|PP)\b', re.I)


def _parse_ohms(val_str: str) -> float | None:
    """Parse common resistor value strings like '100Ω', '22R', '10k', '4.7K', '49.9kΩ', '1M' -> Ohms."""
    if not val_str:
        return None
    s = val_str.strip().replace("Ω", "OHM").replace("Ω", "OHM")
    m_sh = re.search(r'(?:^|[^A-Z0-9])(\d+)([RKM])(\d+)(?:$|[^A-Z0-9])', s, re.I)
    if m_sh:
        num = float(f"{m_sh.group(1)}.{m_sh.group(3)}")
        mult = {"R": 1.0, "K": 1e3, "M": 1e6}[m_sh.group(2).upper()]
        return num * mult
    m = re.search(r'(?:^|[^A-Z0-9.])(\d+(?:\.\d+)?)\s*(M|K|R|OHM)\b', s, re.I)
    if m:
        num = float(m.group(1))
        u = m.group(2).upper()
        mult = {"R": 1.0, "OHM": 1.0, "K": 1e3, "M": 1e6}.get(u, 1.0)
        return num * mult
    m_plain = re.match(r'^(\d+(?:\.\d+)?)$', s)
    if m_plain:
        return float(m_plain.group(1))
    return None

MPN_KEYS = (
    "MPN", "PART", "MANF", "MFG", "MFR", "LCSC", "DIGIKEY", "MOUSER",
    "ORDER", "SUPPLIER", "SKU", "VENDOR", "PN", "BOM", "JLCPCB",
)

VOLT_RE = re.compile(r'\b\d+(?:\.\d+)?\s*(?:kV|V|VDC|VAC)\b', re.I)
DIEL_RE = re.compile(r'\b(?:C0G|NP0|X7R|X5R|X6S|X7S|X8R|Y5V|FILM|POLY|TANT)\b', re.I)
TOL_PWR_RE = re.compile(r'(?:\b\d+(?:\.\d+)?%|\b\d+/\d+\s*W\b|\b\d+(?:\.\d+)?\s*(?:mW|W)\b)', re.I)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _extract_sexpr_block(src: str, start_idx: int) -> tuple:
    """Return (block_str, end_idx_exclusive) for balanced S-expression starting at start_idx."""
    depth = 0
    in_str = False
    esc = False
    n = len(src)
    for j in range(start_idx, n):
        ch = src[j]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return src[start_idx:j + 1], j + 1
    return src[start_idx:], n


def _strip_lib_symbols(txt: str) -> str:
    idx = txt.find("(lib_symbols")
    if idx == -1:
        return txt
    _, end_idx = _extract_sexpr_block(txt, idx)
    return txt[:idx] + txt[end_idx:]


def _is_ref_unannotated(ref: str) -> bool:
    return bool(re.search(r'\?$', (ref or "").strip()))


def _is_capacitor(ref: str, lib_id: str) -> bool:
    r = (ref or "").upper()
    l = (lib_id or "").upper()
    return (r.startswith("C") and len(r) >= 2 and r[1].isdigit()) or ":C" in l or ":CP" in l or "CAP" in l


def _is_resistor(ref: str, lib_id: str) -> bool:
    r = (ref or "").upper()
    l = (lib_id or "").upper()
    return (r.startswith("R") and len(r) >= 2 and r[1].isdigit()) or ":R" in l or "RES" in l


def _is_mechanical_or_virtual(ref: str, lib_id: str, val: str) -> bool:
    u = f"{ref} {lib_id} {val}".upper()
    if re.match(r'^(?:H|MH|FID|TP|NT|G|LOGO|MECH)\d', (ref or "").upper()):
        return True
    return any(k in u for k in ("MOUNTINGHOLE", "FIDUCIAL", "TESTPOINT", "NET_TIE", "NETTIE", "GRAPHIC", "LOGO", "MECHANICAL"))


def _run_circuit_physics_guards(global_comp_details: dict, global_net_to_pins: dict) -> list:
    """
    Unified cross-EDA (EasyEDA Pro + KiCad 6-9) circuit-physics guard engine (v4.5.0):
      - SCH-ABSMAX-001: Low-AbsMax Buck EN (<=7V) single pull-up to >=9V rail
      - SCH-XTAL-001  : Crystal rated CL vs load cap C1/C2 mismatch (>15% P0)
      - SCH-POLARITY-001: Reverse-biased LED & inverted SMD Pin 1=A / Pin 2=K library swap
      - SCH-PINFUNC-001: 4-pin tactile switch internally-shorted pin split-net
      - SCH-SW-001    : 3-pin SPDT power switch OFF throw shorted to GND
      - SCH-ANA-001   : In-Amp REF open-loop series R > 1 Ohm vs valid TI In-the-Loop Dual Feedback & X7R input caps
    """
    findings = []
    checked_inamp_ref_nets = set()

    for ref, info in global_comp_details.items():
        sname = info.get("sheet", "")
        ref_u = ref.upper()
        txt_u = f"{info['val']} {info['mpn']} {info['sym_title']}".upper()
        pdetails = info["pins"]

        # 1. SCH-POLARITY-001: Semantic LED polarity & inverted SMD LED Pin 1=A / Pin 2=K
        if re.match(r'^LED\d+', ref_u) and len(pdetails) == 2:
            by_name = {pd["name"].upper(): pd for pd in pdetails if pd["name"]}
            by_num = {pd["num"]: pd for pd in pdetails if pd["num"]}
            pa_pin = by_name.get("A") or by_name.get("ANODE") or by_name.get("+")
            pk_pin = by_name.get("K") or by_name.get("C") or by_name.get("CATHODE") or by_name.get("-")
            if pa_pin and pk_pin:
                if pa_pin["net"] and not pa_pin["net"].startswith("$") and GND_NET_RE.match(pa_pin["net"]):
                    findings.append({
                        "severity": "P0", "rule_id": "SCH-POLARITY-001",
                        "message": f"{sname}:{ref} ({info['val']}) LED Anode (Pin {pa_pin['num']}) connected directly to GND ({pa_pin['net']}) — reverse-biased LED!",
                    })
                if pk_pin["net"] and not pk_pin["net"].startswith("$") and POS_PWR_NET_RE.search(pk_pin["net"]):
                    findings.append({
                        "severity": "P0", "rule_id": "SCH-POLARITY-001",
                        "message": f"{sname}:{ref} ({info['val']}) LED Cathode (Pin {pk_pin['num']}) connected directly to positive supply ({pk_pin['net']}) — reverse-biased LED!",
                    })
            p1_nm = (by_num.get("1") or {}).get("name", "").upper()
            p2_nm = (by_num.get("2") or {}).get("name", "").upper()
            if p1_nm in ("A", "ANODE", "+") and p2_nm in ("K", "C", "CATHODE", "-"):
                lcsc_id = info.get("attrs", {}).get("Supplier Part", "")
                findings.append({
                    "severity": "P1", "rule_id": "SCH-POLARITY-001",
                    "message": (
                        f"{sname}:{ref} ({info['val']}, {lcsc_id or info['mpn']}) SMD LED symbol defines Pin 1=A / Pin 2=K "
                        f"(opposite standard JEDEC/datasheet Pin 1=K / Pin 2=A) — verify PCB footprint cathode silkscreen & JLCPCB CPL rotation!"
                    ),
                })

        # 2. SCH-PINFUNC-001: 4-pin tactile switch split-net check
        if re.match(r'^SW\d+', ref_u) and len(pdetails) == 4:
            by_num = {pd["num"]: pd["net"] for pd in pdetails if pd["num"]}
            n1, n2, n3, n4 = by_num.get("1", ""), by_num.get("2", ""), by_num.get("3", ""), by_num.get("4", "")
            if (n1 and n2 and n1 != n2) or (n3 and n4 and n3 != n4):
                findings.append({
                    "severity": "P0", "rule_id": "SCH-PINFUNC-001",
                    "message": f"{sname}:{ref} ({info['val']}) 4-pin switch internally-shorted pair has conflicting nets (1={n1}, 2={n2}, 3={n3}, 4={n4})!",
                })

        # 3. SCH-ABSMAX-001: Buck IC low-AbsMax EN pin pulled up to >=9V rail via single resistor (no lower divider!)
        if any(ic in txt_u for ic in LOW_EN_ABSMAX_ICS):
            for pd in pdetails:
                if pd["name"].upper() in ("EN", "ENABLE", "EN/UVLO") and pd["net"]:
                    en_net = pd["net"]
                    if HIGH_VOLT_NET_RE.search(en_net):
                        findings.append({
                            "severity": "P0", "rule_id": "SCH-ABSMAX-001",
                            "message": f"{sname}:{ref} ({info['val']}) EN pin directly tied to high-voltage rail '{en_net}' (exceeds 7V EN AbsMax! Leave EN floating or use 2-resistor UVLO divider).",
                        })
                    else:
                        peers = [x for x in global_net_to_pins.get(en_net, []) if x[0] != ref]
                        res_peers = [x for x in peers if re.match(r'^R\d+', x[0].upper())]
                        if len(res_peers) == 1:
                            r_ref = res_peers[0][0]
                            r_info = global_comp_details.get(r_ref)
                            if r_info:
                                other_nets = [rp["net"] for rp in r_info["pins"] if rp["net"] and rp["net"] != en_net]
                                if any(HIGH_VOLT_NET_RE.search(on) for on in other_nets):
                                    findings.append({
                                        "severity": "P0", "rule_id": "SCH-ABSMAX-001",
                                        "message": (
                                            f"{sname}:{ref} ({info['val']}) EN pin pulled to high-voltage rail {other_nets} via single resistor "
                                            f"{r_ref} ({r_info['val']}) with NO lower divider to GND — violates EN <=7V AbsMax! "
                                            f"(Run `pcb_calc.py pin-absmax`; float EN if internally pulled up or add lower divider resistor.)"
                                        ),
                                    })

        # 4. SCH-XTAL-001: Crystal CL annotation & load-cap consistency check (ST AN2867)
        if re.match(r'^(?:Y|X|XTAL)\d+', ref_u) and ("MHZ" in txt_u or "KHZ" in txt_u or "XTAL" in txt_u or "CRYSTAL" in txt_u):
            all_xtal_txt = " ".join([info["val"], info["mpn"]] + [str(v) for v in info.get("attrs", {}).values()])
            m_cl = CL_ANNOT_RE.search(all_xtal_txt)
            load_caps = []
            for pd in pdetails:
                if pd["net"] and not GND_NET_RE.match(pd["net"]):
                    for pref, pval, _, _ in global_net_to_pins.get(pd["net"], []):
                        if re.match(r'^C\d+', pref.upper()):
                            m_pf = PF_VAL_RE.search(pval)
                            if m_pf:
                                load_caps.append((pref, float(m_pf.group(1))))
            if not m_cl:
                if load_caps:
                    cap_desc = ", ".join(f"{r}={v:g}pF" for r, v in load_caps)
                    findings.append({
                        "severity": "P1", "rule_id": "SCH-XTAL-001",
                        "message": (
                            f"{sname}:{ref} ({info['val']}, MPN={info['mpn'] or 'N/A'}) omits rated load capacitance CL on schematic "
                            f"(connected load caps: {cap_desc}) — verify MPN datasheet CL via `pcb_calc.py crystal-cl` to prevent habit mismatch!"
                        ),
                    })
            elif len(load_caps) >= 2:
                cl_rated = float(m_cl.group(1))
                c1_v, c2_v = load_caps[0][1], load_caps[1][1]
                cl_eff = (c1_v * c2_v) / (c1_v + c2_v) + 4.5
                err_pct = 100.0 * (cl_eff - cl_rated) / max(cl_rated, 1e-6)
                if abs(err_pct) > 15.0:
                    findings.append({
                        "severity": "P0", "rule_id": "SCH-XTAL-001",
                        "message": (
                            f"{sname}:{ref} rated CL={cl_rated:g}pF but load caps {load_caps[0][0]}/{load_caps[1][0]} ({c1_v:g}/{c2_v:g}pF) "
                            f"yield CL_eff={cl_eff:.1f}pF ({err_pct:+.1f}% > 15% limit; recommended ~{2*(cl_rated-4.5):.0f}pF C0G)!"
                        ),
                    })

        # 5. SCH-SW-001: 3-pin SPDT power switch shorting supply/DC input directly to GND in OFF position
        if re.match(r'^SW\d+', ref_u) and len(pdetails) == 3:
            by_num = {pd["num"]: pd["net"] for pd in pdetails if pd["num"]}
            n1, n2, n3 = by_num.get("1", ""), by_num.get("2", ""), by_num.get("3", "")
            gnd_pins = [pn for pn, nt in (("1", n1), ("2", n2), ("3", n3)) if nt and GND_NET_RE.match(nt)]
            if gnd_pins:
                def _is_power_feed_net(nt: str) -> bool:
                    if not nt or GND_NET_RE.match(nt):
                        return False
                    if POS_PWR_NET_RE.search(nt) or re.search(r'(?:VIN|VCC|VBUS|BATT|DC_?IN|PWR)', nt, re.I):
                        return True
                    for pref, pval, pnum, pname in global_net_to_pins.get(nt, []):
                        if pref == ref:
                            continue
                        pu = pref.upper()
                        if re.match(r'^(?:DC|PWR|BAT)\d*', pu):
                            return True
                        if re.match(r'^D\d+', pu) and not pu.startswith("DNP"):
                            return True
                        if re.match(r'^U\d+', pu) and pname.upper() in ("IN", "VIN", "VI", "VCC", "VDD"):
                            return True
                    return False

                pwr_pins = [pn for pn, nt in (("1", n1), ("2", n2), ("3", n3)) if pn not in gnd_pins and _is_power_feed_net(nt)]
                if "2" in pwr_pins and ("1" in gnd_pins or "3" in gnd_pins):
                    findings.append({
                        "severity": "P0", "rule_id": "SCH-SW-001",
                        "message": (
                            f"{sname}:{ref} ({info['val']}) 3-pin SPDT power switch connects Common Pin 2 ({n2}) to power feed "
                            f"while throw Pin {gnd_pins[0]} is tied to GND — flipping switch OFF dead-shorts supply to GND! "
                            f"(Leave unused throw NC and add inner-plane NO_POURS keepout.)"
                        ),
                    })
                elif "2" in gnd_pins and len(pwr_pins) >= 1:
                    findings.append({
                        "severity": "P0", "rule_id": "SCH-SW-001",
                        "message": (
                            f"{sname}:{ref} ({info['val']}) 3-pin SPDT switch ties Common Pin 2 to GND while Pin {pwr_pins[0]} connects directly to power rail!"
                        ),
                    })

        # 6. SCH-ANA-001: Instrumentation Amplifier REF pin (< 1 Ohm) & input cap dielectric (C0G/NP0)
        if any(ic in txt_u for ic in INAMP_ICS):
            for pd in pdetails:
                pnm_u = pd["name"].upper().strip()
                net_nm = pd["net"]
                if not net_nm:
                    continue
                if pnm_u in ("REF", "VREF") and not GND_NET_RE.match(net_nm) and net_nm not in checked_inamp_ref_nets:
                    checked_inamp_ref_nets.add(net_nm)
                    peers = [
                        x for x in global_net_to_pins.get(net_nm, [])
                        if not any(ic in f"{global_comp_details.get(x[0], {}).get('val', '')} {global_comp_details.get(x[0], {}).get('mpn', '')}".upper() for ic in INAMP_ICS)
                    ]
                    direct_driver = False
                    for pref, pval, pnum, pname in peers:
                        if re.match(r'^U\d+', pref.upper()):
                            p_u = pname.upper()
                            if any(tok in p_u for tok in ("OUT", "VOUT", "VO")) or p_u in ("1", "6"):
                                direct_driver = True
                    if not direct_driver:
                        res_peers = [x for x in peers if re.match(r'^R\d+', x[0].upper())]
                        for r_ref, r_val, _, _ in res_peers:
                            r_info = global_comp_details.get(r_ref)
                            if not r_info:
                                continue
                            r_ohms = _parse_ohms(r_val)
                            if r_ohms is None:
                                r_ohms = _parse_ohms(r_info.get("attrs", {}).get("Value", "") or r_info.get("attrs", {}).get("Resistance", ""))
                            if r_ohms is None or r_ohms <= 1.0:
                                continue
                            other_nets = [rp["net"] for rp in r_info["pins"] if rp["net"] and rp["net"] != net_nm]
                            for onet in other_nets:
                                for uref, uval, upnum, upname in global_net_to_pins.get(onet, []):
                                    if not re.match(r'^U\d+', uref.upper()):
                                        continue
                                    uinfo = global_comp_details.get(uref, {})
                                    u_txt = f"{uinfo.get('val', '')} {uinfo.get('mpn', '')} {uinfo.get('sym_title', '')}".upper()
                                    if not any(h in u_txt for h in OPAMP_HINTS):
                                        continue
                                    up_u = (upname or "").upper().strip()
                                    is_opamp_out = any(tok in up_u for tok in ("OUT", "VOUT", "VO")) or (not up_u and upnum in ("1", "6"))
                                    if not is_opamp_out:
                                        continue
                                    inv_nets = [
                                        up["net"] for up in uinfo.get("pins", [])
                                        if up["net"] and (
                                            any(k in up["name"].upper() for k in ("IN-", "-IN", "INV", "V-IN", "FB"))
                                            or up["name"].strip() == "-"
                                        )
                                    ]
                                    in_loop = False
                                    for inet in inv_nets:
                                        if inet == net_nm:
                                            in_loop = True
                                            break
                                        for fref, _, _, _ in global_net_to_pins.get(inet, []):
                                            if re.match(r'^R\d+', fref.upper()) and fref != r_ref:
                                                finfo = global_comp_details.get(fref, {})
                                                if any(fp["net"] == net_nm for fp in finfo.get("pins", [])):
                                                    in_loop = True
                                                    break
                                        if in_loop:
                                            break
                                    if not in_loop:
                                        findings.append({
                                            "severity": "P0", "rule_id": "SCH-ANA-001",
                                            "message": (
                                                f"{sname}:{ref} ({info['val']}) REF net '{net_nm}' is driven OPEN-LOOP through series resistor "
                                                f"{r_ref} ({r_val or f'{r_ohms:g}R'} = {r_ohms:g} Ohm >> 1 Ohm limit) from {uref} ({uinfo.get('val', '') or uinfo.get('sym_title', '')}) — "
                                                f"collapses In-Amp CMRR! Use TI In-the-Loop Dual Feedback (Kelvin feedback resistor from '{net_nm}' back to {uref}.IN-) "
                                                f"and verify with `pcb_calc.py ref-cmrr`."
                                            ),
                                        })
                        if len(res_peers) >= 2 and all((_parse_ohms(rv) or 0) >= 100.0 for _, rv, _, _ in res_peers):
                            has_opamp_upstream = False
                            for r_ref, _, _, _ in res_peers:
                                r_info = global_comp_details.get(r_ref, {})
                                for rp in r_info.get("pins", []):
                                    if rp["net"] and rp["net"] != net_nm:
                                        for uref, _, _, _ in global_net_to_pins.get(rp["net"], []):
                                            if re.match(r'^U\d+', uref.upper()):
                                                uinfo = global_comp_details.get(uref, {})
                                                u_txt = f"{uinfo.get('val', '')} {uinfo.get('mpn', '')}".upper()
                                                if any(h in u_txt for h in OPAMP_HINTS):
                                                    has_opamp_upstream = True
                            if not has_opamp_upstream:
                                findings.append({
                                    "severity": "P0", "rule_id": "SCH-ANA-001",
                                    "message": (
                                        f"{sname}:{ref} ({info['val']}) REF net '{net_nm}' driven directly by passive resistive divider "
                                        f"{[x[0] for x in res_peers]} with no low-Z (<1 Ohm) buffer op-amp — severely degrades CMRR!"
                                    ),
                                })

                if pnm_u in ("+IN", "-IN", "IN+", "IN-", "+INA", "-INA", "VIN+", "VIN-"):
                    for cref, cval, _, _ in global_net_to_pins.get(net_nm, []):
                        if re.match(r'^C\d+', cref.upper()):
                            cinfo = global_comp_details.get(cref, {})
                            c_txt = " ".join([cval] + list(cinfo.get("attrs", {}).values())).upper()
                            m_uf = re.search(r'(\d+(?:\.\d+)?)\s*(?:U|µ)F\b', c_txt)
                            m_v = re.search(r'(\d+(?:\.\d+)?)\s*V\b', c_txt)
                            is_derated_bulk_ac = bool(m_uf and float(m_uf.group(1)) >= 1.0 and m_v and float(m_v.group(1)) >= 50.0)
                            if FERRO_DIEL_RE.search(c_txt) and not C0G_DIEL_RE.search(c_txt) and not is_derated_bulk_ac:
                                findings.append({
                                    "severity": "P1", "rule_id": "SCH-ANA-001",
                                    "message": (
                                        f"{sname}:{cref} ({cval}) on precision In-Amp {ref}.{pd['name']} uses ferroelectric dielectric (X7R/X5R/Y5V) "
                                        f"instead of C0G/NP0 — degrades CMRR and adds microphonics/DC-bias distortion!"
                                    ),
                                })
    return findings


def _extract_kicad_modern_sheet_graph(txt: str, sh_name: str, global_comp_details: dict, global_net_to_pins: dict, two_pin_shorts: list) -> None:
    """Extract pin-to-net topology from a KiCad 6-9 .kicad_sch sheet (wires + labels + power symbols + lib_symbols pins)."""
    lib_pins = {}  # lib_id -> list of {num, name, x, y}
    idx_ls = txt.find("(lib_symbols")
    if idx_ls != -1:
        ls_blk, _ = _extract_sexpr_block(txt, idx_ls)
        # Walk top-level (symbol "LIB:NAME" ...) inside lib_symbols
        pos = len("(lib_symbols")
        while True:
            m = re.search(r'\(symbol\s+"([^"]+)"', ls_blk[pos:])
            if not m:
                break
            sym_start = pos + m.start()
            sym_blk, sym_end = _extract_sexpr_block(ls_blk, sym_start)
            sym_id = m.group(1)
            pins = []
            for pm in re.finditer(r'\(pin\s+\S+\s+\S+\s+', sym_blk):
                pblk, _ = _extract_sexpr_block(sym_blk, pm.start())
                mat = re.search(r'\(at\s+([-\d.]+)\s+([-\d.]+)', pblk)
                mnm = re.search(r'\(name\s+"([^"]*)"', pblk)
                mnb = re.search(r'\(number\s+"([^"]*)"', pblk)
                if mat:
                    pins.append({
                        "x": float(mat.group(1)),
                        "y": float(mat.group(2)),
                        "name": (mnm.group(1) if mnm else "").strip(),
                        "num": (mnb.group(1) if mnb else "").strip(),
                    })
            if pins:
                lib_pins[sym_id] = pins
            pos = sym_end

    if not lib_pins:
        return

    no_lib = _strip_lib_symbols(txt)
    wires = []
    for wm in re.finditer(r'\(wire\s+', no_lib):
        wblk, _ = _extract_sexpr_block(no_lib, wm.start())
        xys = [(float(a), float(b)) for a, b in re.findall(r'\(xy\s+([-\d.]+)\s+([-\d.]+)\)', wblk)]
        for k in range(len(xys) - 1):
            x1, y1 = xys[k]
            x2, y2 = xys[k + 1]
            if math.hypot(x2 - x1, y2 - y1) > 1e-4:
                wires.append((f"kw{len(wires)}", x1, y1, x2, y2))

    # Build wire + point union-find
    parent_uf = {}

    def uf_find(x):
        parent_uf.setdefault(x, x)
        while parent_uf[x] != x:
            parent_uf[x] = parent_uf[parent_uf[x]]
            x = parent_uf[x]
        return x

    def uf_union(a, b):
        ra, rb = uf_find(a), uf_find(b)
        if ra != rb:
            parent_uf[ra] = rb

    for idx_a, (wa, x1, y1, x2, y2) in enumerate(wires):
        uf_find(("W", wa))
        for idx_b in range(idx_a + 1, len(wires)):
            wb, u1, v1, u2, v2 = wires[idx_b]
            if (
                _pt_on_seg(u1, v1, x1, y1, x2, y2, tol=0.12)
                or _pt_on_seg(u2, v2, x1, y1, x2, y2, tol=0.12)
                or _pt_on_seg(x1, y1, u1, v1, u2, v2, tol=0.12)
                or _pt_on_seg(x2, y2, u1, v1, u2, v2, tol=0.12)
            ):
                uf_union(("W", wa), ("W", wb))

    def _pt_key(x, y):
        return ("P", round(x, 2), round(y, 2))

    def _bind_point(x, y, node):
        uf_union(node, _pt_key(x, y))
        for wa, x1, y1, x2, y2 in wires:
            if _pt_on_seg(x, y, x1, y1, x2, y2, tol=0.12):
                uf_union(node, ("W", wa))

    # Bind local, global, hierarchical labels
    for lm in re.finditer(r'\((?:label|global_label|hierarchical_label)\s+"([^"]+)"', no_lib):
        lblk, _ = _extract_sexpr_block(no_lib, lm.start())
        mat = re.search(r'\(at\s+([-\d.]+)\s+([-\d.]+)', lblk)
        if mat:
            _bind_point(float(mat.group(1)), float(mat.group(2)), ("N", lm.group(1).strip()))

    def _kicad_pin_to_sheet(px, py, cx, cy, rot_deg, mirror):
        if mirror == "x":
            py = -py
        elif mirror == "y":
            px = -px
        rad = math.radians(rot_deg)
        ca, sa = math.cos(rad), math.sin(rad)
        rx = px * ca - py * sa
        ry = px * sa + py * ca
        # KiCad symbol space is Y-up; schematic sheet space is Y-down
        return (cx + rx, cy - ry)

    sym_instances = []
    for sm in re.finditer(r'\(symbol\s+\(lib_id\s+"([^"]+)"\)', no_lib):
        sblk, _ = _extract_sexpr_block(no_lib, sm.start())
        lib_id = sm.group(1)
        mat = re.search(r'\(at\s+([-\d.]+)\s+([-\d.]+)(?:\s+([-\d.]+))?\)', sblk)
        if not mat:
            continue
        cx, cy, rot = float(mat.group(1)), float(mat.group(2)), float(mat.group(3) or 0.0)
        mmir = re.search(r'\(mirror\s+([xy])\)', sblk)
        mirror = mmir.group(1) if mmir else ""
        props = dict(re.findall(r'\(property\s+"([^"]+)"\s+"([^"]*)"', sblk))
        ref = props.get("Reference", "").strip()
        val = props.get("Value", "").strip()
        fp = props.get("Footprint", "").strip()
        pins = lib_pins.get(lib_id, [])

        if ref.startswith("#") or lib_id.lower().startswith("power:"):
            if val and "PWR_FLAG" not in val.upper():
                for p in pins:
                    wx, wy = _kicad_pin_to_sheet(p["x"], p["y"], cx, cy, rot, mirror)
                    _bind_point(wx, wy, ("N", val))
            continue
        if "(on_board no)" in sblk or "(in_bom no)" in sblk:
            continue
        if not ref or not pins:
            continue
        mapped_pts = []
        for p in pins:
            wx, wy = _kicad_pin_to_sheet(p["x"], p["y"], cx, cy, rot, mirror)
            pk = _pt_key(wx, wy)
            _bind_point(wx, wy, pk)
            mapped_pts.append((p, pk))
        sym_instances.append((ref, val, fp, lib_id, props, mapped_pts))

    # Map every UF root to canonical net label
    root_names = collections.defaultdict(set)
    for node in list(parent_uf.keys()):
        if isinstance(node, tuple) and node[0] == "N":
            root_names[uf_find(node)].add(node[1])

    for ref, val, fp, lib_id, props, mapped_pts in sym_instances:
        pdetails = []
        roots_list = []
        for p, pk in mapped_pts:
            rt = uf_find(pk)
            nms = sorted(root_names.get(rt, ()))
            net_nm = nms[0] if nms else f"$KLOCAL_{sh_name}_{rt}"
            pdetails.append({"num": p["num"], "name": p["name"], "net": net_nm})
            roots_list.append(rt)
            global_net_to_pins[net_nm].append((ref, val, p["num"], p["name"]))

        mpn = next((v.strip() for k, v in props.items() if any(mk in k.upper() for mk in MPN_KEYS) and v.strip()), "")
        global_comp_details[ref] = {
            "val": val, "fp": fp, "mpn": mpn, "sym_title": lib_id, "attrs": props, "pins": pdetails, "sheet": sh_name,
        }
        ref_u = ref.upper()
        is_passive_ref = bool(re.match(r'^(?:R|C|L|D|FB)\d+', ref_u))
        if is_passive_ref and len(roots_list) == 2 and roots_list[0] == roots_list[1] and wires:
            two_pin_shorts.append(f"{sh_name}:{ref}({val})")


def _audit_kicad_project(root_path: str) -> dict:
    folder = os.path.dirname(os.path.abspath(root_path))
    ext = os.path.splitext(root_path)[1].lower()
    is_modern = (ext == ".kicad_sch")

    all_files = sorted(f for f in os.listdir(folder) if f.lower().endswith(ext))
    root_name = os.path.basename(root_path)

    def resolve_ci(fname):
        for af in all_files:
            if af.lower() == fname.lower():
                return af
        return None

    visited = set()
    queue = [root_name]
    referenced_sheets = []
    sheet_pin_connections = 0

    while queue:
        cur = queue.pop(0)
        real_cur = resolve_ci(cur)
        if not real_cur or real_cur.lower() in visited:
            continue
        visited.add(real_cur.lower())
        referenced_sheets.append(real_cur)
        with open(os.path.join(folder, real_cur), encoding="utf-8", errors="ignore") as f:
            txt = f.read()
        if is_modern:
            no_lib = _strip_lib_symbols(txt)
            for m in re.finditer(r'\(property\s+"Sheet\s*file"\s+"([^"]+)"', no_lib, re.I):
                queue.append(os.path.basename(m.group(1)))
            sheet_pin_connections += len(re.findall(r'\(pin\s+"[^"]+"\s+(?:input|output|bidirectional|tri_state|passive)', no_lib))
        else:
            for m in re.finditer(r'\$Sheet[\s\S]*?\$EndSheet', txt):
                blk = m.group(0)
                mf = re.search(r'^F1\s+"([^"]+)"', blk, re.M)
                if mf:
                    queue.append(os.path.basename(mf.group(1)))
                sheet_pin_connections += len(re.findall(r'^F[2-9]\d*\s+"', blk, re.M))

    orphan_files = [f for f in all_files if f.lower() not in visited]

    components = []
    power_symbols = 0
    pwr_flags = 0
    no_connects = 0
    hier_labels = []
    global_labels = []
    local_labels = []
    text_notes = 0

    # Track ref + unit per sheet instance to catch true duplicate designators (not multi-unit ICs)
    ref_unit_seen = collections.defaultdict(list)
    unannotated_refs = []
    kicad_global_comps = {}
    kicad_global_nets = collections.defaultdict(list)
    kicad_two_pin_shorts = []

    for sh in referenced_sheets:
        with open(os.path.join(folder, sh), encoding="utf-8", errors="ignore") as f:
            txt = f.read()
        if is_modern:
            _extract_kicad_modern_sheet_graph(txt, sh, kicad_global_comps, kicad_global_nets, kicad_two_pin_shorts)
            no_lib = _strip_lib_symbols(txt)
            no_connects += len(re.findall(r'\(no_connect\s+\(at\s+', no_lib))
            hier_labels.extend(re.findall(r'\(hierarchical_label\s+"([^"]+)"', no_lib))
            global_labels.extend(re.findall(r'\(global_label\s+"([^"]+)"', no_lib))
            local_labels.extend(re.findall(r'\(label\s+"([^"]+)"', no_lib))
            text_notes += len(re.findall(r'\((?:text|text_box)\s+"', no_lib))

            for m in re.finditer(r'\(symbol\s+\(lib_id\s+"([^"]+)"\)', no_lib):
                blk, _ = _extract_sexpr_block(no_lib, m.start())
                lib_id = m.group(1)
                props = dict(re.findall(r'\(property\s+"([^"]+)"\s+"([^"]*)"', blk))
                ref = props.get("Reference", "").strip()
                val = props.get("Value", "").strip()
                fp = props.get("Footprint", "").strip()
                ds = props.get("Datasheet", "").strip()
                m_u = re.search(r'\(unit\s+(\d+)\)', blk)
                unit = int(m_u.group(1)) if m_u else 1
                # Multi-instance sheets in KiCad 6-9 store per-instance refs under (instances ...)
                inst_refs = re.findall(r'\(reference\s+"([^"]+)"\)', blk)
                eff_ref = inst_refs[0].strip() if inst_refs and not ref else ref

                if eff_ref.startswith("#FLG") or "PWR_FLAG" in lib_id.upper() or "PWR_FLAG" in val.upper():
                    pwr_flags += 1
                    continue
                if eff_ref.startswith("#") or lib_id.lower().startswith("power:"):
                    power_symbols += 1
                    continue
                if "(on_board no)" in blk or "(in_bom no)" in blk or "SIMULATION_SPICE" in lib_id.upper():
                    continue
                if not eff_ref and not val:
                    continue

                dnp = ("(dnp yes)" in blk) or ("DNP" in val.upper()) or any(
                    "DNP" in k.upper() and v.strip().lower() not in ("", "0", "no", "false")
                    for k, v in props.items()
                )
                has_mpn = any(
                    any(mk in k.upper() for mk in MPN_KEYS) and v.strip() and v.strip() != "~"
                    for k, v in props.items()
                )
                all_prop_txt = " ".join([val] + [v for k, v in props.items() if k not in ("Reference", "Footprint", "Datasheet")])

                components.append({
                    "sheet": sh, "ref": eff_ref, "unit": unit, "lib_id": lib_id, "value": val,
                    "footprint": fp, "datasheet": ds, "dnp": dnp, "has_mpn": has_mpn,
                    "prop_text": all_prop_txt, "multi_instance_count": max(1, len(set(inst_refs))),
                })
                if _is_ref_unannotated(eff_ref):
                    unannotated_refs.append((sh, eff_ref, val))
                elif eff_ref and len(set(inst_refs)) <= 1:
                    ref_unit_seen[(eff_ref, unit)].append(sh)
        else:
            no_connects += len(re.findall(r'^NoConn\s+', txt, re.M))
            hier_labels.extend(re.findall(r'^Text\s+HLabel[^\r\n]*\r?\n([^\r\n]+)', txt, re.M))
            global_labels.extend(re.findall(r'^Text\s+GLabel[^\r\n]*\r?\n([^\r\n]+)', txt, re.M))
            local_labels.extend(re.findall(r'^Text\s+Label[^\r\n]*\r?\n([^\r\n]+)', txt, re.M))
            text_notes += len(re.findall(r'^Text\s+Notes\s+', txt, re.M))

            for cm in re.finditer(r'\$Comp[\s\S]*?\$EndComp', txt):
                blk = cm.group(0)
                ml = re.search(r'^L\s+(\S+)\s+(\S+)', blk, re.M)
                lib_id = ml.group(1) if ml else ""
                l_ref = ml.group(2) if ml else ""
                mu = re.search(r'^U\s+(\d+)\s+', blk, re.M)
                unit = int(mu.group(1)) if mu else 1
                fields = {}
                for fm in re.finditer(r'^F\s+(\d+)\s+"([^"]*)"[^\r\n]*?(?:"([^"]*)")?\s*$', blk, re.M):
                    fields[int(fm.group(1))] = (fm.group(3) or f"F{fm.group(1)}", fm.group(2))
                f0_ref = fields.get(0, ("Reference", ""))[1].strip()
                ar_refs = [r.strip() for r in re.findall(r'^AR\s+[^\r\n]*Ref="([^"]+)"', blk, re.M) if r.strip() and not r.strip().endswith("?")]
                if f0_ref and not f0_ref.endswith("?"):
                    ref = f0_ref
                elif ar_refs:
                    ref = ar_refs[0]
                else:
                    ref = f0_ref or l_ref
                val = fields.get(1, ("Value", ""))[1].strip()
                fp = fields.get(2, ("Footprint", ""))[1].strip()
                ds = fields.get(3, ("Datasheet", ""))[1].strip()

                if ref.startswith("#FLG") or "PWR_FLAG" in lib_id.upper() or "PWR_FLAG" in val.upper():
                    pwr_flags += 1
                    continue
                if ref.startswith("#") or lib_id.lower().startswith("power:"):
                    power_symbols += 1
                    continue
                dnp = ("DNP" in val.upper()) or any("DNP" in fn.upper() and fv.strip() for fn, fv in fields.values())
                has_mpn = any(
                    fnum >= 4 and fv.strip() and fv.strip() != "~"
                    and (any(mk in fn.upper() for mk in MPN_KEYS) or len(fv.strip()) >= 4)
                    for fnum, (fn, fv) in fields.items()
                )
                all_prop_txt = " ".join([val] + [fv for fnum, (_, fv) in fields.items() if fnum >= 4])

                components.append({
                    "sheet": sh, "ref": ref, "unit": unit, "lib_id": lib_id, "value": val,
                    "footprint": fp, "datasheet": ds, "dnp": dnp, "has_mpn": has_mpn,
                    "prop_text": all_prop_txt, "multi_instance_count": 1,
                })
                if _is_ref_unannotated(ref):
                    unannotated_refs.append((sh, ref, val))
                elif ref:
                    ref_unit_seen[(ref, unit)].append(sh)

    # Deduplicate multi-unit ICs into unique physical parts for BOM percentages
    unique_parts = {}
    for c in components:
        key = (c["ref"], c["sheet"]) if not c["ref"] else (c["ref"],)
        if key not in unique_parts:
            unique_parts[key] = c
        else:
            # Merge metadata if another unit carries footprint/MPN
            if not unique_parts[key]["footprint"] and c["footprint"]:
                unique_parts[key]["footprint"] = c["footprint"]
            if not unique_parts[key]["has_mpn"] and c["has_mpn"]:
                unique_parts[key]["has_mpn"] = True
            if (not unique_parts[key]["datasheet"] or unique_parts[key]["datasheet"] == "~") and c["datasheet"] not in ("", "~"):
                unique_parts[key]["datasheet"] = c["datasheet"]

    parts = list(unique_parts.values())
    duplicate_refs = [
        {"ref": r, "unit": u, "sheets": shs}
        for (r, u), shs in ref_unit_seen.items()
        if len(shs) > 1
    ]

    kicad_circuit_findings = _run_circuit_physics_guards(kicad_global_comps, kicad_global_nets) if is_modern else []

    return _finalize_audit(
        source_path=os.path.abspath(root_path),
        fmt="kicad_sch (v6-9)" if is_modern else "legacy .sch (v5)",
        referenced_sheets=referenced_sheets,
        orphan_files=orphan_files,
        sheet_pin_connections=sheet_pin_connections,
        parts=parts,
        all_instances=components,
        power_symbols=power_symbols,
        pwr_flags=pwr_flags,
        no_connects=no_connects,
        hier_labels=hier_labels,
        global_labels=global_labels,
        local_labels=local_labels,
        text_notes=text_notes,
        unannotated_refs=unannotated_refs,
        duplicate_refs=duplicate_refs,
        two_pin_shorts=kicad_two_pin_shorts,
        extra_findings=kicad_circuit_findings,
    )


def _transform_pt(px: float, py: float, cx: float, cy: float, rot_deg: float, mirror: bool) -> tuple:
    rad = math.radians(rot_deg or 0.0)
    ca, sa = math.cos(rad), math.sin(rad)
    rx = px * ca - py * sa
    ry = px * sa + py * ca
    if mirror:
        rx = -rx
    return (round(rx + cx, 2), round(ry + cy, 2))


def _pt_on_seg(px: float, py: float, x1: float, y1: float, x2: float, y2: float, tol: float = 0.6) -> bool:
    if min(x1, x2) - tol <= px <= max(x1, x2) + tol and min(y1, y2) - tol <= py <= max(y1, y2) + tol:
        dx, dy = x2 - x1, y2 - y1
        if abs(dx) < 1e-6 and abs(dy) < 1e-6:
            return math.hypot(px - x1, py - y1) <= tol
        return abs(dy * px - dx * py + x2 * y1 - y2 * x1) / math.hypot(dx, dy) <= tol
    return False


def _parse_easyeda_v3_lines(lines) -> list:
    docs = []
    cur_head = None
    cur_recs = None
    for raw in lines:
        line = raw.strip()
        if not line or "||" not in line:
            continue
        o_s, i_s = line.split("||", 1)
        if i_s.endswith("|"):
            i_s = i_s[:-1]
        try:
            o = json.loads(o_s)
            i = json.loads(i_s) if i_s else ""
        except Exception:
            continue
        if o.get("type") == "DOCHEAD":
            cur_head = i if isinstance(i, dict) else {}
            cur_recs = {}
            docs.append((cur_head, cur_recs))
        elif cur_recs is not None:
            k = (o.get("type"), o.get("id", o.get("type")))
            tk = o.get("ticket", 0)
            if k not in cur_recs or tk >= cur_recs[k][0]:
                cur_recs[k] = (tk, i)
    return [
        (h, {k: v[1] for k, v in r.items() if v[1] != "" and v[1] is not None})
        for h, r in docs
    ]


def _audit_easyeda_esch2(path_or_dir: str) -> dict:
    """Audit EasyEDA Pro .esch2 / .epru / .epro2 archive or directory containing *.esch2 files."""
    sources = []  # list of (display_name, text_lines)
    primary_source = os.path.abspath(path_or_dir)

    if os.path.isdir(path_or_dir):
        files = sorted(glob.glob(os.path.join(path_or_dir, "**", "*.esch2"), recursive=True))
        if not files:
            raise FileNotFoundError(f"No .esch2 files found under {path_or_dir}")
        primary_source = os.path.abspath(files[0])
        for fp in files:
            with open(fp, encoding="utf-8", errors="ignore") as f:
                sources.append((os.path.basename(fp), f.readlines()))
    elif path_or_dir.lower().endswith(".epro2"):
        with zipfile.ZipFile(path_or_dir, "r") as zf:
            members = [n for n in zf.namelist() if n.lower().endswith((".epru", ".esch2", ".esch"))]
            if not members:
                raise ValueError(f"No .epru/.esch2 schematic stream inside archive: {path_or_dir}")
            for nm in sorted(members):
                text = zf.read(nm).decode("utf-8", errors="ignore")
                sources.append((nm, text.splitlines()))
    else:
        with open(path_or_dir, encoding="utf-8", errors="ignore") as f:
            sources.append((os.path.basename(path_or_dir), f.readlines()))

    parts = []
    sheet_names = []
    power_symbols = 0
    no_connects = 0
    local_labels = []
    text_notes = 0
    unannotated_refs = []
    ref_seen = collections.defaultdict(list)
    two_pin_shorts = []
    symbols = {}
    devices = {}

    # First pass across all streams to collect SYMBOL & DEVICE definitions (cross-sheet in .epro2/.epru)
    parsed_streams = []
    for src_name, lines in sources:
        docs = _parse_easyeda_v3_lines(lines)
        for head, recs in docs:
            dt = head.get("docType")
            if dt == "DEVICE":
                uid = head.get("uuid")
                meta = recs.get(("META", "META"), {})
                dev_attrs = meta.get("attributes") if isinstance(meta.get("attributes"), dict) else {}
                if uid:
                    clean_dev = {k: ("" if v is None else str(v)) for k, v in dev_attrs.items()}
                    if meta.get("title") and not clean_dev.get("DeviceTitle"):
                        clean_dev["DeviceTitle"] = str(meta["title"])
                    devices[uid] = clean_dev
            elif dt == "SYMBOL":
                meta = recs.get(("META", "META"), {})
                pins = {}
                pin_attrs = collections.defaultdict(dict)
                for (t, rid), d in recs.items():
                    if t == "PIN" and isinstance(d, dict):
                        pins[rid] = {
                            "x": d.get("x", 0), "y": d.get("y", 0), "partId": d.get("partId", ""),
                            "num": "", "name": "",
                        }
                    elif t == "ATTR" and isinstance(d, dict):
                        pid = d.get("parentId")
                        k = d.get("key")
                        if pid and k:
                            pin_attrs[pid][k] = str(d.get("value", ""))
                for pid, pinfo in pins.items():
                    pa = pin_attrs.get(pid, {})
                    pinfo["num"] = (pa.get("Pin Number") or pa.get("Number") or "").strip()
                    pinfo["name"] = (pa.get("Pin Name") or pa.get("Name") or "").strip()
                uid = head.get("uuid")
                if uid:
                    symbols[uid] = {"title": meta.get("title", ""), "docType": meta.get("docType"), "pins": pins}
        parsed_streams.append((src_name, docs))

    circuit_findings = []
    sch_pin_net_map = {}  # (ref, pin_num) -> canonical net name across sheets
    global_net_to_pins = collections.defaultdict(list)
    global_comp_details = {}

    def _match_pins_to_wires(act_pins, cx, cy, rot, mir, seg_list, is_ydown=False):
        """Transform symbol pins to sheet coordinates using exact EasyEDA Y-down (-rot) or Y-up (+rot) convention."""
        eff_rot = -(rot or 0.0) if is_ydown else (rot or 0.0)
        out = []
        for p in act_pins:
            wx, wy = _transform_pt(p["x"], p["y"], cx, cy, eff_rot, mir)
            hit_wa = []
            for wa, x1, y1, x2, y2 in seg_list:
                if _pt_on_seg(wx, wy, x1, y1, x2, y2):
                    hit_wa.append(wa)
            out.append((p, wx, wy, hit_wa))
        return out

    page_idx = 0
    for src_name, docs in parsed_streams:
        for head, recs in docs:
            dt = head.get("docType")
            if dt not in ("SCH_PAGE", "SCH"):
                continue
            # Skip deleted/empty tombstone SCH_PAGE records (0 components and 0 wires)
            has_content = any(t in ("COMPONENT", "LINE") for (t, _) in recs.keys())
            if not has_content:
                continue
            page_idx += 1
            meta = recs.get(("META", "META"), {})
            sname = meta.get("title") or (src_name if page_idx == 1 else f"{src_name}#page{page_idx}")
            sheet_names.append(sname)

            comps = {}
            attrs_by_parent = collections.defaultdict(dict)
            wire_lines = collections.defaultdict(list)
            for (t, rid), d in recs.items():
                if not isinstance(d, dict):
                    continue
                if t == "COMPONENT":
                    comps[rid] = d
                elif t == "ATTR":
                    pid = d.get("parentId")
                    k = d.get("key")
                    if pid and k:
                        raw_v = d.get("value")
                        attrs_by_parent[pid][k] = "" if raw_v is None else str(raw_v)
                elif t == "LINE":
                    lg = d.get("lineGroup")
                    if lg:
                        wire_lines[lg].append(d)
                elif t == "TEXT":
                    text_notes += 1

            # Collect wire segments and build union-find for connected electrical nodes (including same-name netflags)
            seg_list = []
            for wid, segs in wire_lines.items():
                for s in segs:
                    x1, y1, x2, y2 = s.get("startX", 0), s.get("startY", 0), s.get("endX", 0), s.get("endY", 0)
                    if abs(x2 - x1) > 1e-4 or abs(y2 - y1) > 1e-4:
                        seg_list.append((wid, x1, y1, x2, y2))

            parent_uf = {}

            def uf_find(x):
                parent_uf.setdefault(x, x)
                while parent_uf[x] != x:
                    parent_uf[x] = parent_uf[parent_uf[x]]
                    x = parent_uf[x]
                return x

            def uf_union(a, b):
                ra, rb = uf_find(a), uf_find(b)
                if ra != rb:
                    parent_uf[ra] = rb

            # Connect segments sharing an endpoint or T-junction
            for idx_a, (wa, x1, y1, x2, y2) in enumerate(seg_list):
                uf_find(("W", wa))
                for idx_b in range(idx_a + 1, len(seg_list)):
                    wb, u1, v1, u2, v2 = seg_list[idx_b]
                    if wa == wb:
                        continue
                    if (
                        _pt_on_seg(u1, v1, x1, y1, x2, y2)
                        or _pt_on_seg(u2, v2, x1, y1, x2, y2)
                        or _pt_on_seg(x1, y1, u1, v1, u2, v2)
                        or _pt_on_seg(x2, y2, u1, v1, u2, v2)
                    ):
                        uf_union(("W", wa), ("W", wb))

            # Detect native EasyEDA Y-down storage (wire/component Y < 0) vs Y-up normalized sheets
            ys_sample = [y1 for _, _, y1, _, _ in seg_list] + [c.get("y", 0) for c in comps.values() if isinstance(c.get("y"), (int, float))]
            neg_y = sum(1 for y in ys_sample if y < -1.0)
            pos_y = sum(1 for y in ys_sample if y > 1.0)
            is_ydown = neg_y > pos_y

            # Pass 1: Bind all NetFlag/NetPort symbols to wire graph & record named roots
            root_net_names = collections.defaultdict(set)
            sheet_elec_comps = []
            for cid, c in comps.items():
                inst_a = attrs_by_parent.get(cid, {})
                dev_a = devices.get(inst_a.get("Device", ""), {})
                a = dict(dev_a)
                for k, v in inst_a.items():
                    if v or k not in a:
                        a[k] = v
                sym = symbols.get(a.get("Symbol", ""), {})
                sym_dt = sym.get("docType")
                ctype = str(c.get("componentType", "")).upper()
                ref = a.get("Designator", "").strip()
                val = (a.get("Name") or a.get("Value") or a.get("Resistance") or a.get("Capacitance") or a.get("DeviceTitle") or "").strip()
                if val.startswith("={") and val.endswith("}"):
                    val = (a.get(val[2:-1]) or a.get("Value") or a.get("Manufacturer Part") or a.get("DeviceTitle") or "").strip()

                if sym_dt == 20 or "DRAWING-SYMBOL" in sym.get("title", "").upper():
                    continue

                is_net_sym = (sym_dt in (18, 19)) or ("NETFLAG" in ctype) or ("NETPORT" in ctype) or (not ref)
                if is_net_sym:
                    net_nm = (a.get("Net") or val or sym.get("title", "")).strip()
                    if net_nm:
                        local_labels.append(net_nm)
                        if any(k in net_nm.upper() for k in ("GND", "VSS", "VCC", "VDD", "3V3", "5V", "12V")):
                            power_symbols += 1
                        cx, cy = c.get("x", 0), c.get("y", 0)
                        rot = c.get("rotation", 0)
                        mir = bool(c.get("isMirror", False))
                        matched = _match_pins_to_wires(list(sym.get("pins", {}).values()), cx, cy, rot, mir, seg_list, is_ydown=is_ydown)
                        for _, _, _, hit_wa in matched:
                            for wa in hit_wa:
                                uf_union(("N", net_nm), ("W", wa))
                    continue

                fp = (a.get("Footprint") or a.get("FootprintName") or a.get("Supplier Footprint") or "").strip()
                mpn = (a.get("Manufacturer Part") or a.get("Supplier Part") or a.get("MPN") or "").strip()
                dnp = "DNP" in val.upper() or a.get("Add into BOM", "").lower() == "no"
                part_rec = {
                    "sheet": sname, "ref": ref, "unit": 1, "lib_id": sym.get("title", ctype), "value": val,
                    "footprint": fp, "datasheet": a.get("Datasheet", ""), "dnp": dnp,
                    "has_mpn": bool(mpn), "prop_text": " ".join(a.values()), "multi_instance_count": 1,
                }
                parts.append(part_rec)
                if _is_ref_unannotated(ref):
                    unannotated_refs.append((sname, ref, val))
                else:
                    ref_seen[(ref, 1)].append(sname)
                sheet_elec_comps.append((cid, c, a, sym, ref, val, fp, mpn))

            # Collect canonical net names for every UF root
            for node in list(parent_uf.keys()):
                if isinstance(node, tuple) and node[0] == "N":
                    root_net_names[uf_find(node)].add(node[1])

            def _root_label(rt):
                nms = sorted(root_net_names.get(rt, ()))
                return nms[0] if nms else f"$LOCAL_{sname}_{rt[1]}"

            # Pass 2: Map every component's pins to nets & run net-level electrical-principle checks!
            net_to_comp_pins = collections.defaultdict(list)
            comp_pin_details = {}
            for cid, c, a, sym, ref, val, fp, mpn in sheet_elec_comps:
                act_pins = [
                    p for p in sym.get("pins", {}).values()
                    if not (c.get("partId") and p["partId"] and p["partId"] != c.get("partId"))
                ]
                cx, cy = c.get("x", 0), c.get("y", 0)
                rot = c.get("rotation", 0)
                mir = bool(c.get("isMirror", False))
                matched = _match_pins_to_wires(act_pins, cx, cy, rot, mir, seg_list, is_ydown=is_ydown)
                pdetails = []
                for p, _, _, hit_wa in matched:
                    roots = {uf_find(("W", wa)) for wa in hit_wa}
                    net_lbl = _root_label(next(iter(roots))) if roots else ""
                    pdetails.append({"num": p["num"], "name": p["name"], "net": net_lbl, "roots": roots})
                    if p["num"] and net_lbl:
                        sch_pin_net_map[(ref, p["num"])] = net_lbl
                    if net_lbl:
                        net_to_comp_pins[net_lbl].append((ref, val, p["num"], p["name"]))
                        global_net_to_pins[net_lbl].append((ref, val, p["num"], p["name"]))
                comp_pin_details[ref] = {"val": val, "fp": fp, "mpn": mpn, "sym_title": sym.get("title", ""), "attrs": a, "pins": pdetails, "sheet": sname}
                global_comp_details[ref] = comp_pin_details[ref]

                # 2a. Check 2-terminal passives (R/C/L/D/FB) for same-net pass-through short!
                ref_u = ref.upper()
                is_passive_ref = bool(re.match(r'^(?:R|C|L|D|FB)\d+', ref_u)) or (
                    bool(re.match(r'^(?:R|C|L|D|FB)[A-Z]{1,4}\d*$', ref_u))
                    and not ref_u.startswith(("CN", "CON", "CLK", "LED", "LCD", "DB", "DC"))
                )
                if is_passive_ref and len(pdetails) == 2 and seg_list:
                    r0, r1 = pdetails[0]["roots"], pdetails[1]["roots"]
                    if r0 and r1 and (r0 & r1):
                        two_pin_shorts.append(f"{sname}:{ref}({val})")

                # 2b. SCH-POLARITY-001: Semantic LED/diode polarity & SMD LED Pin-1/Pin-2 library swap check!
                if re.match(r'^LED\d+', ref_u) and len(pdetails) == 2:
                    by_name = {pd["name"].upper(): pd for pd in pdetails if pd["name"]}
                    by_num = {pd["num"]: pd for pd in pdetails if pd["num"]}
                    pa_pin = by_name.get("A") or by_name.get("ANODE") or by_name.get("+")
                    pk_pin = by_name.get("K") or by_name.get("C") or by_name.get("CATHODE") or by_name.get("-")
                    if pa_pin and pk_pin:
                        if pa_pin["net"] and not pa_pin["net"].startswith("$") and GND_NET_RE.match(pa_pin["net"]):
                            circuit_findings.append({
                                "severity": "P0", "rule_id": "SCH-POLARITY-001",
                                "message": f"{sname}:{ref} ({val}) LED Anode (Pin {pa_pin['num']}) connected directly to GND ({pa_pin['net']}) — reverse-biased LED!",
                            })
                        if pk_pin["net"] and not pk_pin["net"].startswith("$") and POS_PWR_NET_RE.search(pk_pin["net"]):
                            circuit_findings.append({
                                "severity": "P0", "rule_id": "SCH-POLARITY-001",
                                "message": f"{sname}:{ref} ({val}) LED Cathode (Pin {pk_pin['num']}) connected directly to positive supply ({pk_pin['net']}) — reverse-biased LED!",
                            })
                    # Detect inverted SMD LED library numbering (Pin 1 = A, Pin 2 = K vs standard Pin 1 = K, Pin 2 = A)
                    p1_nm = (by_num.get("1") or {}).get("name", "").upper()
                    p2_nm = (by_num.get("2") or {}).get("name", "").upper()
                    if p1_nm in ("A", "ANODE", "+") and p2_nm in ("K", "C", "CATHODE", "-"):
                        lcsc_id = a.get("Supplier Part", "")
                        circuit_findings.append({
                            "severity": "P1", "rule_id": "SCH-POLARITY-001",
                            "message": (
                                f"{sname}:{ref} ({val}, {lcsc_id or mpn}) SMD LED symbol defines Pin 1=A / Pin 2=K "
                                f"(opposite standard JEDEC/datasheet Pin 1=K / Pin 2=A) — verify PCB footprint cathode silkscreen & JLCPCB CPL rotation!"
                            ),
                        })

                # 2c. SCH-PINFUNC-001: 4-pin tactile switch split-net check (SW1/SW2/SW3)
                if re.match(r'^SW\d+', ref_u) and len(pdetails) == 4:
                    by_num = {pd["num"]: pd["net"] for pd in pdetails if pd["num"]}
                    n1, n2, n3, n4 = by_num.get("1", ""), by_num.get("2", ""), by_num.get("3", ""), by_num.get("4", "")
                    if (n1 and n2 and n1 != n2) or (n3 and n4 and n3 != n4):
                        circuit_findings.append({
                            "severity": "P0", "rule_id": "SCH-PINFUNC-001",
                            "message": f"{sname}:{ref} ({val}) 4-pin switch internally-shorted pair has conflicting nets (1={n1}, 2={n2}, 3={n3}, 4={n4})!",
                        })

            # Pass 3: Cross-component circuit-physics checks on this sheet!
            for ref, info in comp_pin_details.items():
                txt_u = f"{info['val']} {info['mpn']} {info['sym_title']}".upper()
                # 3a. SCH-ABSMAX-001: Buck IC low-AbsMax EN pin pulled up to >=9V rail via single resistor (no lower divider!)
                if any(ic in txt_u for ic in LOW_EN_ABSMAX_ICS):
                    for pd in info["pins"]:
                        if pd["name"].upper() in ("EN", "ENABLE", "EN/UVLO") and pd["net"]:
                            en_net = pd["net"]
                            if HIGH_VOLT_NET_RE.search(en_net):
                                circuit_findings.append({
                                    "severity": "P0", "rule_id": "SCH-ABSMAX-001",
                                    "message": f"{sname}:{ref} ({info['val']}) EN pin directly tied to high-voltage rail '{en_net}' (exceeds 7V EN AbsMax! Leave EN floating or use 2-resistor UVLO divider).",
                                })
                            else:
                                peers = [x for x in net_to_comp_pins.get(en_net, []) if x[0] != ref]
                                res_peers = [x for x in peers if re.match(r'^R\d+', x[0].upper())]
                                if len(res_peers) == 1:
                                    r_ref = res_peers[0][0]
                                    r_info = comp_pin_details.get(r_ref)
                                    if r_info:
                                        other_nets = [rp["net"] for rp in r_info["pins"] if rp["net"] and rp["net"] != en_net]
                                        if any(HIGH_VOLT_NET_RE.search(on) for on in other_nets):
                                            circuit_findings.append({
                                                "severity": "P0", "rule_id": "SCH-ABSMAX-001",
                                                "message": (
                                                    f"{sname}:{ref} ({info['val']}) EN pin pulled to high-voltage rail {other_nets} via single resistor "
                                                    f"{r_ref} ({r_info['val']}) with NO lower divider to GND — violates EN <=7V AbsMax! "
                                                    f"(Run `pcb_calc.py pin-absmax`; float EN if internally pulled up or add lower divider resistor.)"
                                                ),
                                            })

                # 3b. SCH-XTAL-001: Crystal CL annotation & load-cap consistency check (ST AN2867)
                if re.match(r'^(?:Y|X|XTAL)\d+', ref.upper()) and ("MHZ" in txt_u or "KHZ" in txt_u or "XTAL" in txt_u or "CRYSTAL" in txt_u):
                    all_xtal_txt = " ".join(str(v) for v in info["attrs"].values())
                    m_cl = CL_ANNOT_RE.search(all_xtal_txt)
                    # Find pF load caps connected to crystal pins
                    load_caps = []
                    for pd in info["pins"]:
                        if pd["net"] and not GND_NET_RE.match(pd["net"]):
                            for pref, pval, _, _ in net_to_comp_pins.get(pd["net"], []):
                                if re.match(r'^C\d+', pref.upper()):
                                    m_pf = PF_VAL_RE.search(pval)
                                    if m_pf:
                                        load_caps.append((pref, float(m_pf.group(1))))
                    if not m_cl:
                        cap_desc = ", ".join(f"{r}={v:g}pF" for r, v in load_caps) if load_caps else "none detected"
                        circuit_findings.append({
                            "severity": "P1", "rule_id": "SCH-XTAL-001",
                            "message": (
                                f"{sname}:{ref} ({info['val']}, MPN={info['mpn'] or 'N/A'}) omits rated load capacitance CL on schematic "
                                f"(connected load caps: {cap_desc}) — verify MPN datasheet CL via `pcb_calc.py crystal-cl` to prevent habit mismatch!"
                            ),
                        })
                    elif len(load_caps) >= 2:
                        cl_rated = float(m_cl.group(1))
                        c1_v, c2_v = load_caps[0][1], load_caps[1][1]
                        cl_eff = (c1_v * c2_v) / (c1_v + c2_v) + 4.5
                        err_pct = 100.0 * (cl_eff - cl_rated) / max(cl_rated, 1e-6)
                        if abs(err_pct) > 15.0:
                            circuit_findings.append({
                                "severity": "P0", "rule_id": "SCH-XTAL-001",
                                "message": (
                                    f"{sname}:{ref} rated CL={cl_rated:g}pF but load caps {load_caps[0][0]}/{load_caps[1][0]} ({c1_v:g}/{c2_v:g}pF) "
                                    f"yield CL_eff={cl_eff:.1f}pF ({err_pct:+.1f}% > 15% limit; recommended ~{2*(cl_rated-4.5):.0f}pF C0G)!"
                                ),
                            })

    # Pass 4: Project-wide cross-sheet circuit-physics guards (v4.4: SPDT power switch short, In-Amp REF open-loop & X7R input cap)
    checked_inamp_ref_nets = set()
    for ref, info in global_comp_details.items():
        sname = info.get("sheet", "")
        ref_u = ref.upper()
        txt_u = f"{info['val']} {info['mpn']} {info['sym_title']}".upper()
        pdetails = info["pins"]

        # 4a. SCH-SW-001: 3-pin SPDT power switch shorting supply/DC input directly to GND in OFF position
        if re.match(r'^SW\d+', ref_u) and len(pdetails) == 3:
            by_num = {pd["num"]: pd["net"] for pd in pdetails if pd["num"]}
            n1, n2, n3 = by_num.get("1", ""), by_num.get("2", ""), by_num.get("3", "")
            gnd_pins = [pn for pn, nt in (("1", n1), ("2", n2), ("3", n3)) if nt and GND_NET_RE.match(nt)]
            if gnd_pins:
                def _is_power_feed_net(nt: str) -> bool:
                    if not nt or GND_NET_RE.match(nt):
                        return False
                    if POS_PWR_NET_RE.search(nt) or re.search(r'(?:VIN|VCC|VBUS|BATT|DC_?IN|PWR)', nt, re.I):
                        return True
                    for pref, pval, pnum, pname in global_net_to_pins.get(nt, []):
                        if pref == ref:
                            continue
                        pu = pref.upper()
                        if re.match(r'^(?:DC|PWR|BAT)\d*', pu):
                            return True
                        if re.match(r'^D\d+', pu) and not pu.startswith("DNP"):
                            return True
                        if re.match(r'^U\d+', pu) and pname.upper() in ("IN", "VIN", "VI", "VCC", "VDD"):
                            return True
                    return False

                pwr_pins = [pn for pn, nt in (("1", n1), ("2", n2), ("3", n3)) if pn not in gnd_pins and _is_power_feed_net(nt)]
                if "2" in pwr_pins and ("1" in gnd_pins or "3" in gnd_pins):
                    circuit_findings.append({
                        "severity": "P0", "rule_id": "SCH-SW-001",
                        "message": (
                            f"{sname}:{ref} ({info['val']}) 3-pin SPDT power switch connects Common Pin 2 ({n2}) to power feed "
                            f"while throw Pin {gnd_pins[0]} is tied to GND — flipping switch OFF dead-shorts supply to GND! "
                            f"(Leave unused throw NC and add inner-plane NO_POURS keepout.)"
                        ),
                    })
                elif "2" in gnd_pins and len(pwr_pins) >= 1:
                    circuit_findings.append({
                        "severity": "P0", "rule_id": "SCH-SW-001",
                        "message": (
                            f"{sname}:{ref} ({info['val']}) 3-pin SPDT switch ties Common Pin 2 to GND while Pin {pwr_pins[0]} connects directly to power rail!"
                        ),
                    })

        # 4b. SCH-ANA-001: Instrumentation Amplifier REF pin source impedance (< 1 Ohm) & input cap dielectric (C0G/NP0)
        if any(ic in txt_u for ic in INAMP_ICS):
            for pd in pdetails:
                pnm_u = pd["name"].upper().strip()
                net_nm = pd["net"]
                if not net_nm:
                    continue
                if pnm_u in ("REF", "VREF") and not GND_NET_RE.match(net_nm) and net_nm not in checked_inamp_ref_nets:
                    checked_inamp_ref_nets.add(net_nm)
                    peers = [
                        x for x in global_net_to_pins.get(net_nm, [])
                        if not any(ic in f"{global_comp_details.get(x[0], {}).get('val', '')} {global_comp_details.get(x[0], {}).get('mpn', '')}".upper() for ic in INAMP_ICS)
                    ]
                    direct_driver = False
                    for pref, pval, pnum, pname in peers:
                        if re.match(r'^U\d+', pref.upper()):
                            p_u = pname.upper()
                            if any(tok in p_u for tok in ("OUT", "VOUT", "VO")) or p_u in ("1", "6"):
                                direct_driver = True
                    if not direct_driver:
                        res_peers = [x for x in peers if re.match(r'^R\d+', x[0].upper())]
                        for r_ref, r_val, _, _ in res_peers:
                            r_info = global_comp_details.get(r_ref)
                            if not r_info:
                                continue
                            r_ohms = _parse_ohms(r_val)
                            if r_ohms is None:
                                r_ohms = _parse_ohms(r_info.get("attrs", {}).get("Value", "") or r_info.get("attrs", {}).get("Resistance", ""))
                            if r_ohms is None or r_ohms <= 1.0:
                                continue
                            other_nets = [rp["net"] for rp in r_info["pins"] if rp["net"] and rp["net"] != net_nm]
                            for onet in other_nets:
                                for uref, uval, upnum, upname in global_net_to_pins.get(onet, []):
                                    if not re.match(r'^U\d+', uref.upper()):
                                        continue
                                    uinfo = global_comp_details.get(uref, {})
                                    u_txt = f"{uinfo.get('val', '')} {uinfo.get('mpn', '')} {uinfo.get('sym_title', '')}".upper()
                                    if not any(h in u_txt for h in OPAMP_HINTS):
                                        continue
                                    # Must actually be driven by the op-amp's OUTPUT pin (not its IN- feedback pin!)
                                    up_u = (upname or "").upper().strip()
                                    is_opamp_out = any(tok in up_u for tok in ("OUT", "VOUT", "VO")) or (not up_u and upnum in ("1", "6"))
                                    if not is_opamp_out:
                                        continue
                                    inv_nets = [
                                        up["net"] for up in uinfo.get("pins", [])
                                        if up["net"] and (
                                            any(k in up["name"].upper() for k in ("IN-", "-IN", "INV", "V-IN", "FB"))
                                            or up["name"].strip() == "-"
                                        )
                                    ]
                                    in_loop = False
                                    for inet in inv_nets:
                                        if inet == net_nm:
                                            in_loop = True
                                            break
                                        for fref, _, _, _ in global_net_to_pins.get(inet, []):
                                            if re.match(r'^R\d+', fref.upper()) and fref != r_ref:
                                                finfo = global_comp_details.get(fref, {})
                                                if any(fp["net"] == net_nm for fp in finfo.get("pins", [])):
                                                    in_loop = True
                                                    break
                                        if in_loop:
                                            break
                                    if not in_loop:
                                        circuit_findings.append({
                                            "severity": "P0", "rule_id": "SCH-ANA-001",
                                            "message": (
                                                f"{sname}:{ref} ({info['val']}) REF net '{net_nm}' is driven OPEN-LOOP through series resistor "
                                                f"{r_ref} ({r_val or f'{r_ohms:g}R'} = {r_ohms:g} Ohm >> 1 Ohm limit) from {uref} ({uinfo.get('val', '') or uinfo.get('sym_title', '')}) — "
                                                f"collapses In-Amp CMRR! Use TI In-the-Loop Dual Feedback (Kelvin feedback resistor from '{net_nm}' back to {uref}.IN-) "
                                                f"and verify with `pcb_calc.py ref-cmrr`."
                                            ),
                                        })
                        if len(res_peers) >= 2 and all((_parse_ohms(rv) or 0) >= 100.0 for _, rv, _, _ in res_peers):
                            has_opamp_upstream = False
                            for r_ref, _, _, _ in res_peers:
                                r_info = global_comp_details.get(r_ref, {})
                                for rp in r_info.get("pins", []):
                                    if rp["net"] and rp["net"] != net_nm:
                                        for uref, _, _, _ in global_net_to_pins.get(rp["net"], []):
                                            if re.match(r'^U\d+', uref.upper()):
                                                uinfo = global_comp_details.get(uref, {})
                                                u_txt = f"{uinfo.get('val', '')} {uinfo.get('mpn', '')}".upper()
                                                if any(h in u_txt for h in OPAMP_HINTS):
                                                    has_opamp_upstream = True
                            if not has_opamp_upstream:
                                circuit_findings.append({
                                    "severity": "P0", "rule_id": "SCH-ANA-001",
                                    "message": (
                                        f"{sname}:{ref} ({info['val']}) REF net '{net_nm}' driven directly by passive resistive divider "
                                        f"{[x[0] for x in res_peers]} with no low-Z (<1 Ohm) buffer op-amp — severely degrades CMRR!"
                                    ),
                                })

                if pnm_u in ("+IN", "-IN", "IN+", "IN-", "+INA", "-INA", "VIN+", "VIN-"):
                    for cref, cval, _, _ in global_net_to_pins.get(net_nm, []):
                        if re.match(r'^C\d+', cref.upper()):
                            cinfo = global_comp_details.get(cref, {})
                            c_txt = " ".join([cval] + list(cinfo.get("attrs", {}).values())).upper()
                            # Large (>=1uF) high-voltage (>=50V) bulk AC-coupling caps cannot practically be 0603/0805 C0G;
                            # filter/small-signal caps (<=100nF or low-voltage X7R) MUST be C0G/NP0!
                            m_uf = re.search(r'(\d+(?:\.\d+)?)\s*(?:U|µ)F\b', c_txt)
                            m_v = re.search(r'(\d+(?:\.\d+)?)\s*V\b', c_txt)
                            is_derated_bulk_ac = bool(m_uf and float(m_uf.group(1)) >= 1.0 and m_v and float(m_v.group(1)) >= 50.0)
                            if FERRO_DIEL_RE.search(c_txt) and not C0G_DIEL_RE.search(c_txt) and not is_derated_bulk_ac:
                                circuit_findings.append({
                                    "severity": "P1", "rule_id": "SCH-ANA-001",
                                    "message": (
                                        f"{sname}:{cref} ({cval}) on precision In-Amp {ref}.{pd['name']} uses ferroelectric dielectric (X7R/X5R/Y5V) "
                                        f"instead of C0G/NP0 — degrades CMRR and adds microphonics/DC-bias distortion!"
                                    ),
                                })

    duplicate_refs = [
        {"ref": r, "unit": u, "sheets": shs}
        for (r, u), shs in ref_seen.items()
        if len(shs) > 1
    ]

    return _finalize_audit(
        source_path=primary_source,
        fmt="easyeda_pro (.epro2)" if primary_source.lower().endswith(".epro2") else "easyeda_pro (.esch2)",
        referenced_sheets=sheet_names or [s[0] for s in sources],
        orphan_files=[],
        sheet_pin_connections=0,
        parts=parts,
        all_instances=parts,
        power_symbols=power_symbols,
        pwr_flags=0,
        no_connects=no_connects,
        hier_labels=[],
        global_labels=[],
        local_labels=local_labels,
        text_notes=text_notes,
        unannotated_refs=unannotated_refs,
        duplicate_refs=duplicate_refs,
        two_pin_shorts=two_pin_shorts,
        extra_findings=circuit_findings,
        sch_pin_net_map=sch_pin_net_map,
    )


def _detect_label_typos(labels: list) -> list:
    """Detect probable 1-char typo pairs among distinct non-indexed net labels."""
    uniq = sorted(set(lb.strip() for lb in labels if lb and len(lb.strip()) >= 6))
    # Ignore pure indexed/channel variants like DATA0/DATA1, RX_P/RX_N, AUX1_A/AUX1_C, USB_DM/USB_DP
    def skeleton(s):
        u = s.upper()
        u = re.sub(r'[0-9]+', '#', u)
        u = re.sub(r'(?:[+-]|_[PNM]|_[A-F]|_TX|_RX)$', '_#', u)
        return u

    known_valid_pairs = {
        frozenset({"CAS", "RAS"}), frozenset({"DM", "DQ"}), frozenset({"SCK", "SCL"}),
        frozenset({"CE", "LE"}), frozenset({"LD", "LE"}), frozenset({"CK", "CKE"}),
        frozenset({"MISO", "MOSI"}), frozenset({"SDA", "SCL"}), frozenset({"DM", "DP"}),
    }

    by_len = collections.defaultdict(list)
    for lb in uniq:
        by_len[len(lb)].append(lb)

    suspects = []
    for length, group in by_len.items():
        if len(group) > 120:
            continue
        for i in range(len(group)):
            a = group[i]
            sa = skeleton(a)
            for j in range(i + 1, len(group)):
                b = group[j]
                if sa == skeleton(b):
                    continue
                diffs = [(k, a[k], b[k]) for k in range(length) if a[k].upper() != b[k].upper()]
                if len(diffs) == 1:
                    idx, ca, cb = diffs[0]
                    pair = {ca.upper(), cb.upper()}
                    if pair in (
                        {"P", "N"}, {"P", "M"}, {"R", "T"}, {"A", "B"}, {"L", "R"}, {"H", "L"},
                        {"I", "O"}, {"X", "Y"}, {"U", "D"}, {"M", "S"}, {"C", "D"}, {"G", "Y"},
                    ):
                        continue
                    if ca.isdigit() or cb.isdigit():
                        continue
                    ta = re.split(r'[^A-Z0-9]+', a.upper())
                    tb = re.split(r'[^A-Z0-9]+', b.upper())
                    if len(ta) == len(tb):
                        diff_toks = [frozenset({x.rstrip('0123456789'), y.rstrip('0123456789')}) for x, y in zip(ta, tb) if x != y]
                        if diff_toks and all(dt in known_valid_pairs for dt in diff_toks):
                            continue
                    suspects.append((a, b))
                    if len(suspects) >= 10:
                        return suspects
    return suspects


def _finalize_audit(
    source_path: str, fmt: str, referenced_sheets: list, orphan_files: list,
    sheet_pin_connections: int, parts: list, all_instances: list,
    power_symbols: int, pwr_flags: int, no_connects: int,
    hier_labels: list, global_labels: list, local_labels: list,
    text_notes: int, unannotated_refs: list, duplicate_refs: list, two_pin_shorts: list,
    extra_findings: list | None = None, sch_pin_net_map: dict | None = None,
) -> dict:
    # Electrical BOM parts (exclude pure mechanical/fiducial/testpoint/net-tie for footprint/MPN strict check)
    elec_parts = [p for p in parts if not _is_mechanical_or_virtual(p["ref"], p["lib_id"], p["value"])]
    total_parts = len(parts)
    n_elec = max(len(elec_parts), 1)

    fp_filled = sum(1 for p in elec_parts if p["footprint"])
    mpn_filled = sum(1 for p in elec_parts if p["has_mpn"])
    ds_filled = sum(1 for p in elec_parts if p["datasheet"] and p["datasheet"] != "~")
    dnp_count = sum(1 for p in parts if p["dnp"])

    caps = [p for p in elec_parts if _is_capacitor(p["ref"], p["lib_id"])]
    cap_rated = sum(1 for p in caps if VOLT_RE.search(p["prop_text"]) or DIEL_RE.search(p["prop_text"]))
    ress = [p for p in elec_parts if _is_resistor(p["ref"], p["lib_id"])]
    res_rated = sum(1 for p in ress if TOL_PWR_RE.search(p["prop_text"]))

    fp_pct = round(100.0 * fp_filled / n_elec, 1) if elec_parts else 100.0
    mpn_pct = round(100.0 * mpn_filled / n_elec, 1) if elec_parts else 100.0
    ds_pct = round(100.0 * ds_filled / n_elec, 1) if elec_parts else 100.0
    cap_rated_pct = round(100.0 * cap_rated / len(caps), 1) if caps else None
    res_rated_pct = round(100.0 * res_rated / len(ress), 1) if ress else None

    findings = list(extra_findings or [])  # {"severity": P0/P1/P2, "rule_id": ..., "message": ...}

    # 1. P0 Checks
    if unannotated_refs:
        findings.append({
            "severity": "P0", "rule_id": "SCH-ERC-001",
            "message": f"{len(unannotated_refs)} unannotated designator(s) ending with '?': {[r for _, r, _ in unannotated_refs[:6]]}",
        })
    if duplicate_refs:
        findings.append({
            "severity": "P0", "rule_id": "SCH-ERC-001",
            "message": f"{len(duplicate_refs)} duplicate designator(s) on same unit: {[d['ref'] for d in duplicate_refs[:6]]}",
        })
    if elec_parts and fp_pct < 95.0:
        missing_fp = [p["ref"] for p in elec_parts if not p["footprint"]][:8]
        findings.append({
            "severity": "P0", "rule_id": "SCH-BOM-001",
            "message": f"Footprint binding incomplete ({fp_pct}%, missing {len(elec_parts)-fp_filled} electrical parts, e.g. {missing_fp})",
        })
    if two_pin_shorts:
        findings.append({
            "severity": "P0", "rule_id": "SCH-ERC-001",
            "message": f"{len(two_pin_shorts)} two-terminal passive(s) shorted to the same net: {two_pin_shorts[:6]}",
        })

    # 2. P1 Hierarchy & Engineering Hygiene Checks
    if orphan_files:
        findings.append({
            "severity": "P1", "rule_id": "SCH-HIER-001",
            "message": f"{len(orphan_files)} orphan unreferenced schematic file(s) in project folder: {orphan_files}",
        })
    n_sheets = len(referenced_sheets)
    n_hier = len(hier_labels)
    n_glob = len(global_labels)
    if n_sheets >= 3 and n_hier == 0 and n_glob >= 20:
        findings.append({
            "severity": "P1", "rule_id": "SCH-HIER-001",
            "message": f"Multi-sheet global-label soup: {n_sheets} sheets use {n_glob} global labels with 0 hierarchical labels (root sheet lacks bus block diagram)",
        })
    if elec_parts and mpn_pct < 50.0:
        findings.append({
            "severity": "P1", "rule_id": "SCH-BOM-001",
            "message": f"Low BOM/MPN traceability ({mpn_pct}% of {len(elec_parts)} electrical components have MPN/Supplier fields)",
        })
    if len(caps) >= 5 and cap_rated_pct is not None and cap_rated_pct < 30.0:
        findings.append({
            "severity": "P2", "rule_id": "SCH-DERATE-001",
            "message": f"Only {cap_rated_pct}% of {len(caps)} capacitors annotate voltage rating or dielectric (C0G/X7R) on schematic",
        })

    # 3. Domain Circuit-Risk Triggers (Real-World Pitfalls from Domains 1-8)
    all_text = " ".join(f"{p['lib_id']} {p['value']} {p['prop_text']}" for p in parts).upper()
    all_labels_u = " ".join(hier_labels + global_labels + local_labels).upper()

    # 3a. TXB010x + I2C oscillation trap (handles suffixes like TXB0104RUTR and underscores like I2C_SDA / I2C1_SCL)
    if re.search(r'(?:^|[^A-Z0-9])TXB010[12468]', all_text) and re.search(
        r'(?:^|[^A-Z0-9])(?:I2C\d*|SDA\d*|SCL\d*|TWI\d*)(?:$|[^A-Z0-9])', all_labels_u
    ):
        findings.append({
            "severity": "P1", "rule_id": "SCH-LEVEL-001",
            "message": "TXB010x push-pull auto-direction translator detected alongside I2C nets — verify TXB010x is NEVER placed on open-drain I2C or pulled-up buses (causes oscillation; use TXS/PCA9306/NMOS)",
        })
    # 3b. USB-C Receptacle without 5.1k Rd check
    if re.search(r'USB_C_RECEPTACLE|TYPE-?C', all_text) and not re.search(
        r'(?:^|[^A-Z0-9])(?:5\.1K|5K1|5\.11K|5100|5K10)(?:$|[^A-Z0-9])', all_text
    ):
        if not re.search(r'TPS6598|TPS2575|STUSB4500|FUSB302|AP3377|TUSB320|CYPD|CH224', all_text):
            findings.append({
                "severity": "P1", "rule_id": "EMB-USBC-001",
                "message": "USB-C receptacle detected without standalone PD controller and without visible 5.1k Rd pull-down resistors on CC1/CC2",
            })
    # 3c. Pandore Errata Guard: multi-element resistor arrays / digital isolators / RJ45
    pin_func_risks = []
    has_res_array = False
    for p in parts:
        ptxt = f"{p['lib_id']} {p['value']} {p['prop_text']}".upper()
        is_r_like = bool(re.match(r'^(?:RN|RP|RA|R)\d+', p["ref"].upper())) or "RES" in p["lib_id"].upper()
        if re.search(r'\b(?:YC124|YC164|EXB28|CAT16|CAY16|R_PACK\d*|R_NETWORK)\b', ptxt):
            has_res_array = True
            break
        if is_r_like and re.search(r'\b4X\d+(?:\.\d+)?\s*(?:R|K|M|OHM|Ω|0402|0603)\b', ptxt):
            has_res_array = True
            break
    if has_res_array:
        pin_func_risks.append("multi-element resistor array (verify 1<->8/2<->7/3<->6/4<->5 pairing)")
    if re.search(r'ISO164[01]|ISO77\d\d|ISO78\d\d|ADUM\d\d\d\d|SI86\d\d|ISOW78', all_text):
        pin_func_risks.append("digital/I2C isolator (verify pin-function & direction across both sides)")
    if re.search(r'RJ45|8P8C|MAGJACK|RJE58|HR911105', all_text):
        pin_func_risks.append("RJ45/MagJack (verify TIA-568 1-2, 3-6, 4-5, 7-8 pairing, never sequential 3-4/5-6)")
    if pin_func_risks:
        findings.append({
            "severity": "P2", "rule_id": "SCH-PINFUNC-001",
            "message": "Mandatory pin-function netlist audit targets present: " + "; ".join(pin_func_risks),
        })

    # 3d. Probable 1-char label typos
    typo_pairs = _detect_label_typos(hier_labels + global_labels)
    if typo_pairs:
        findings.append({
            "severity": "P2", "rule_id": "SCH-ERC-001",
            "message": f"Possible single-char net label typo pair(s) to double-check: {typo_pairs[:4]}",
        })

    # 4. Transparent 0-100 Engineering Hygiene & Circuit-Physics Score
    score = 100
    p0_cnt = sum(1 for f in findings if f["severity"] == "P0")
    p1_cnt = sum(1 for f in findings if f["severity"] == "P1")
    score -= p0_cnt * 20
    score -= (5 if orphan_files else 0)
    score -= (12 if (n_sheets >= 3 and n_hier == 0 and n_glob >= 20) else 0)
    score -= (10 if (elec_parts and mpn_pct < 50.0) else (5 if (elec_parts and mpn_pct < 85.0) else 0))
    score -= (5 if (n_sheets >= 2 and text_notes == 0) else 0)
    score -= (5 if (len(caps) >= 5 and cap_rated_pct is not None and cap_rated_pct < 30.0) else 0)
    # Deduct for P1 circuit-physics warnings so real electrical risks never get a deceptive 100/100 score
    p1_physics = sum(
        1 for f in findings
        if f["severity"] == "P1" and f["rule_id"] in (
            "SCH-ABSMAX-001", "SCH-XTAL-001", "SCH-POLARITY-001",
            "SCH-LEVEL-001", "EMB-USBC-001", "SCH-ANA-001", "SCH-SW-001",
        )
    )
    score -= min(24, p1_physics * 6)
    score = max(0, min(100, score))
    grade = "A+" if score >= 95 else ("A" if score >= 88 else ("B" if score >= 75 else ("C" if score >= 60 else "D")))

    rep = {
        "auditor_version": AUDITOR_VERSION,
        "source_path": source_path,
        "sha256": sha256_file(source_path),
        "format": fmt,
        "summary": {
            "referenced_sheets": n_sheets,
            "orphan_sch_files": len(orphan_files),
            "orphan_names": orphan_files,
            "unique_parts": total_parts,
            "electrical_parts": len(elec_parts),
            "symbol_instances": len(all_instances),
            "power_symbols": power_symbols,
            "pwr_flags": pwr_flags,
            "no_connects": no_connects,
            "hier_labels": n_hier,
            "global_labels": n_glob,
            "local_labels": len(local_labels),
            "sheet_pin_connections": sheet_pin_connections,
            "footprint_pct": fp_pct,
            "mpn_bom_pct": mpn_pct,
            "datasheet_pct": ds_pct,
            "cap_count": len(caps),
            "cap_rated_pct": cap_rated_pct,
            "res_count": len(ress),
            "res_rated_pct": res_rated_pct,
            "dnp_marked": dnp_count,
            "text_notes": text_notes,
            "p0_count": p0_cnt,
            "p1_count": p1_cnt,
            "score": score,
            "grade": grade,
        },
        "findings": findings,
    }
    if sch_pin_net_map is not None:
        rep["_sch_pin_net_map"] = sch_pin_net_map
    return rep


def check_sch_pcb_parity(rep: dict, pcb_board_path: str) -> list:
    """Compare schematic pin nets against PCB board.json pad nets (Rule SCH-PARITY-001)."""
    sch_map = rep.get("_sch_pin_net_map") or {}
    if not sch_map:
        return []
    with open(pcb_board_path, encoding="utf-8") as f:
        board = json.load(f)
    pcb_map = {}
    for p in board.get("pads", []):
        des = str(p.get("designator", "")).strip()
        pnum = str(p.get("pad_num", "")).strip()
        if des and pnum:
            pcb_map[(des, pnum)] = str(p.get("net", "")).strip()

    sch_to_pcb = collections.defaultdict(set)
    pcb_to_sch = collections.defaultdict(set)
    for k in sorted(set(sch_map.keys()) | set(pcb_map.keys())):
        sn = sch_map.get(k, "")
        pn = pcb_map.get(k, "")
        if (not sn or sn.startswith("__NC__")) and (not pn or pn.startswith("__NC__")):
            continue
        if k not in pcb_map or k not in sch_map:
            continue
        sch_to_pcb[sn].add((pn, k))
        pcb_to_sch[pn].add((sn, k))

    parity_findings = []
    for sn, pairs in sorted(sch_to_pcb.items()):
        pns = sorted({pn for pn, _ in pairs})
        if len(pns) > 1:
            parity_findings.append({
                "severity": "P0", "rule_id": "SCH-PARITY-001",
                "message": f"Schematic net '{sn}' split into multiple PCB nets {pns} (forbidden direct PCB net drift!)",
            })
    for pn, pairs in sorted(pcb_to_sch.items()):
        sns = sorted({sn for sn, _ in pairs})
        if len(sns) > 1:
            parity_findings.append({
                "severity": "P0", "rule_id": "SCH-PARITY-001",
                "message": f"PCB net '{pn}' merges multiple distinct schematic nets {sns} (forbidden direct PCB pad-net patch!)",
            })
        elif len(sns) == 1:
            sn0 = sns[0]
            if sn0 != pn and not (sn0.startswith("$") and pn.startswith("$")):
                parity_findings.append({
                    "severity": "P0", "rule_id": "SCH-PARITY-001",
                    "message": f"Net name mismatch between schematic '{sn0}' and PCB '{pn}' on {[k for _, k in pairs[:4]]}",
                })
    return parity_findings


def audit_schematic(path: str, pcb_board_path: str | None = None) -> dict:
    if not os.path.exists(path):
        raise FileNotFoundError(f"Path not found: {path}")
    if os.path.isdir(path):
        esch = glob.glob(os.path.join(path, "**", "*.esch2"), recursive=True)
        if esch:
            rep = _audit_easyeda_esch2(path)
        else:
            raise ValueError(f"Directory contains no .esch2 files; for KiCad pass the root .kicad_sch or .sch file: {path}")
    else:
        ext = os.path.splitext(path)[1].lower()
        if ext in (".kicad_sch", ".sch"):
            rep = _audit_kicad_project(path)
        elif ext in (".esch2", ".epru", ".epro2"):
            rep = _audit_easyeda_esch2(path)
        else:
            raise ValueError(f"Unsupported schematic format '{ext}' (expected .kicad_sch, .sch, .esch2, .epru, or .epro2)")
    if pcb_board_path:
        p_findings = check_sch_pcb_parity(rep, pcb_board_path)
        if p_findings:
            rep["findings"].extend(p_findings)
            rep["summary"]["p0_count"] += sum(1 for f in p_findings if f["severity"] == "P0")
            rep["summary"]["score"] = max(0, rep["summary"]["score"] - 20 * len(p_findings))
            sc = rep["summary"]["score"]
            rep["summary"]["grade"] = "A+" if sc >= 95 else ("A" if sc >= 88 else ("B" if sc >= 75 else ("C" if sc >= 60 else "D")))
    rep.pop("_sch_pin_net_map", None)
    return rep


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Multi-format schematic architecture & circuit-risk auditor")
    parser.add_argument("path", help="Root .kicad_sch, legacy .sch, .esch2 file, or EasyEDA project directory")
    parser.add_argument("--pcb-board", default=None, help="Optional PCB board.json for SCH-to-PCB netlist parity check (SCH-PARITY-001)")
    parser.add_argument("--json", action="store_true", help="Print full JSON report")
    parser.add_argument("--compact", action="store_true", help="Print one-line summary + findings")
    args = parser.parse_args(argv)

    try:
        rep = audit_schematic(args.path, pcb_board_path=args.pcb_board)
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        s = rep["summary"]
        print(
            f"[SCH-AUDIT] {os.path.basename(rep['source_path'])} ({rep['format']}) | "
            f"Score={s['score']}/100 ({s['grade']}) | sheets={s['referenced_sheets']} (orphans={s['orphan_sch_files']}) | "
            f"parts={s['unique_parts']} (elec={s['electrical_parts']}) | PWR_FLAG={s['pwr_flags']} NC={s['no_connects']} | "
            f"H/G/L={s['hier_labels']}/{s['global_labels']}/{s['local_labels']} | "
            f"FP={s['footprint_pct']}% MPN={s['mpn_bom_pct']}% CapRated={s['cap_rated_pct']}% | notes={s['text_notes']}"
        )
        for f in rep["findings"]:
            print(f"  [{f['severity']}] {f['rule_id']}: {f['message']}")
    return 0 if rep["summary"]["p0_count"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
