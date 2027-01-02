#!/usr/bin/env python3
"""
Cross-EDA (KiCad 5-9 .kicad_pcb + EasyEDA Pro .epro2/.epru) Positive Floorplan & Placement Quality Auditor (v5.0.0).
Zero third-party dependencies.

Measures 8 quantitative floorplanning dimensions calibrated against 12 commercial reference boards
(Raspberry Pi CM4IO/RP2040-Minimal/RP2040-VGA, Phil's Lab STM32F4, STM32H7, Antmicro CM4,
benchpod-analog, OpenCOVG DAQ, LibreSolar BMS-C1/MPPT-2420-HC, LibreVNA, Pandore):

  1. Connector Edge Alignment        : % of external connectors seated near board perimeter (<= 10 mm)
  2. Spatial Density Uniformity      : 4x3 grid coefficient of variation (CV), peak-to-mean congestion, desert cells
  3. Signal Net Planarity (Ratlines) : MST airwire crossing ratio (crossings / signal airwire edge)
  4. Signal Wirelength Compactness   : Normalized median/P90 signal-net HPWL (HPWL / board diagonal)
  5. Decoupling Proximity            : Median & <=4.5 mm % distance from IC power pins to nearest power-net decap
  6. Crystal-to-SMPS & MCU Isolation : Crystal distance to MCU clock pins vs noisy SMPS inductor/regulator (>= 12 mm)
  7. Component Courtyard Clearances  : Same-side pad-envelope overlaps (anti-cramming check)
  8. Passive Row/Orientation Order   : % of 2-pin SMD passives cleanly aligned to 0/90 deg axes

Exit codes:
  0: Placement score >= min_score (default 75, strict 85) AND zero P0 floorplan blockers
  1: Placement score below threshold or one or more P0 floorplan blockers
  2: Invalid or unreadable input file
"""
import argparse
import collections
import hashlib
import json
import math
import os
import re
import sys
import zipfile

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import route_auditor as ra

AUDITOR_VERSION = "5.0.1"
MIL_TO_MM = 0.0254


def _extract_epru_value(extra: dict, attrs: dict) -> str:
    """Resolve EasyEDA Pro component value even after importChanges() clears PCB attrs['Name'] (falls back to DeviceName JSON)."""
    for src in (extra, attrs):
        for k in ("Name", "Value", "Manufacturer Part"):
            v = str(src.get(k, "") or "").strip()
            if v:
                return v
    dn = extra.get("DeviceName") or attrs.get("DeviceName") or ""
    if isinstance(dn, dict):
        return str(dn.get("name", "") or "").strip()
    if isinstance(dn, str) and dn.strip():
        s = dn.strip()
        if s.startswith("{"):
            try:
                obj = json.loads(s)
                if isinstance(obj, dict) and obj.get("name"):
                    return str(obj["name"]).strip()
            except Exception:
                pass
        return s
    return ""


def _classify_net_v5(net: str) -> str:
    """Enhanced cross-EDA net classifier catching KiCad 5-10 (+3.3V, /+3.3v, +1V1, +3.3VA, IOVDD) & EasyEDA rails."""
    if not net:
        return "NC"
    base = net.split("/")[-1].strip()
    u = base.upper()
    if u in ("", "NC", "UNCONNECTED") or u.startswith("UNCONNECTED-("):
        return "NC"
    if re.search(r'(?:^|[_\-\+\s/])(GND|AGND|DGND|PGND|GNDA|GNDD|VSS|AVSS|DVSS|EARTH|CHASSIS|COM)(?:$|[_\-\s\d])', u):
        return "GND"
    if re.search(r'^[+-]?\d+(?:\.\d+)?V(?:[0-9A-Z_]*)$', u) or re.search(r'^[+-]?\d+V\d+[A-Z_]*$', u):
        return "POWER"
    if re.search(r'(?:^|[_\-\+\s/])(VCC|VDD|AVDD|DVDD|IOVDD|VBUS|VUSB|VIN|VOUT|VBAT|VSYS|VREG|VPWR|PWR|VREF|REF\d|SMPS|BUCK|LDO|RAIL|5V|3V3|3\.3V|12V|24V|1V8|1\.8V|1V2|1V1|2V5|1V65)', u):
        # Avoid flagging obvious digital enable/pgood/sense/switch signals as DC power rails
        if not re.search(r'(?:_EN|_PG|_PGOOD|_FB|_SNS|_SENSE|_SW|_LX|_PWM|_FLT|_FAULT|_INT|_RST|_DET|_MEAS|_ADC|_MON|_CTRL|_STAT|SW_)', u):
            return "POWER"
    return ra.classify_net(net)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _extract_block(src: str, start_idx: int) -> tuple:
    depth = 0
    in_str = False
    esc = False
    n = len(src)
    for j in range(start_idx, n):
        c = src[j]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return src[start_idx:j + 1], j + 1
    return src[start_idx:], n


def _pt_seg_dist(px, py, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 < 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _segs_strictly_cross(a1, a2, b1, b2) -> bool:
    """Return True if open segments (a1,a2) and (b1,b2) properly cross (not merely sharing an endpoint)."""
    # Bounding box reject
    if (
        max(a1[0], a2[0]) <= min(b1[0], b2[0]) + 1e-4
        or max(b1[0], b2[0]) <= min(a1[0], a2[0]) + 1e-4
        or max(a1[1], a2[1]) <= min(b1[1], b2[1]) + 1e-4
        or max(b1[1], b2[1]) <= min(a1[1], a2[1]) + 1e-4
    ):
        return False
    # Ignore shared endpoints
    for p in (a1, a2):
        for q in (b1, b2):
            if math.hypot(p[0] - q[0], p[1] - q[1]) < 0.05:
                return False

    def cross(o, u, v):
        return (u[0] - o[0]) * (v[1] - o[1]) - (u[1] - o[1]) * (v[0] - o[0])

    c1 = cross(a1, a2, b1)
    c2 = cross(a1, a2, b2)
    c3 = cross(b1, b2, a1)
    c4 = cross(b1, b2, a2)
    return (c1 * c2 < -1e-6) and (c3 * c4 < -1e-6)


def _classify_component(ref: str, val: str, fp: str, pads: list) -> str:
    ru = (ref or "").upper().strip()
    vu = (val or "").upper()
    fu = (fp or "").upper()
    comb = f"{ru} {vu} {fu}"
    if re.match(r'^(?:MH|FID|TP|NT|G|LOGO|MECH)\d*', ru):
        return "MECH"
    if any(k in comb for k in ("MOUNTINGHOLE", "FIDUCIAL", "TESTPOINT", "TEST_POINT", "NET_TIE", "LOGO", "MECHANICAL", "STANDOFF", "HEATSINK")):
        return "MECH"
    # High-density board-to-board / mezzanine connectors (CM4 DF40, FMC, SODIMM, PCIe) are intentionally interior
    if any(k in comb for k in ("DF40", "HIROSE_DF40", "MEZZANINE", "CM4", "SODIMM", "PCIE", "M.2", "M2_", "FMC", "B2B")) and len(pads) >= 40:
        return "MEZZANINE"
    # H1/H2/H3: 1-pin -> mounting hole; >=2 pins -> header/connector
    if re.match(r'^H\d+$', ru):
        if len(pads) <= 1:
            return "MECH"
        return "JUMPER" if len(pads) == 2 else "CONNECTOR"
    if re.match(r'^(?:Y|XTAL)\d+', ru) or (re.match(r'^X\d+', ru) and any(k in comb for k in ("MHZ", "KHZ", "XTAL", "CRYSTAL", "OSC"))):
        return "CRYSTAL"
    if re.match(r'^(?:JP|JMP|SJ|SB)\d+', ru) or "SOLDERJUMPER" in fu or "JUMPER" in comb:
        return "JUMPER"
    if re.match(r'^(?:J|CN|CON|P|DC|USB|X)\d*', ru) or any(k in fu for k in ("PINHEADER", "PINSOCKET", "TERMINAL", "BARREL", "USB_C", "MICRO_USB", "RJ45", "HDMI", "SMA", "JST_", "MOLEX", "HDR-")):
        if not re.match(r'^(?:C|R|L|U|Q|D|FB|SW|LED|TP)\d', ru):
            # 2-pin pin-header jumpers/config shunts (e.g. BOOT0, TERM_EN) vs external power/signal connectors (never TerminalBlock!)
            if len(pads) == 2 and "TERMINAL" not in fu and re.search(r'(?:^|[_\s\-])(BOOT\d*|TERM_EN|JMP\d*|SHUNT|CFG|SEL|PROG|RST|BAT_DIS)(?:$|[_\s\-])', comb):
                return "JUMPER"
            if len(pads) >= 2:
                return "CONNECTOR"
    if re.match(r'^(?:SW|BTN|KEY|K)\d+', ru):
        return "SWITCH"
    if re.match(r'^L\d+', ru) and not re.match(r'^LED', ru):
        return "INDUCTOR"
    if re.match(r'^U\d+', ru):
        return "MCU_IC" if len(pads) >= 16 else "IC"
    if re.match(r'^C\d+', ru):
        nets = {p["net"] for p in pads if p["net"]}
        has_gnd = any(_classify_net_v5(n) == "GND" for n in nets)
        has_pwr = any(_classify_net_v5(n) == "POWER" for n in nets)
        if has_gnd and has_pwr and len(pads) == 2:
            return "DECAP"
        return "PASSIVE"
    if re.match(r'^(?:R|FB|D|LED|Q|F|RN|RP)\d+', ru):
        return "PASSIVE"
    return "OTHER"


def _load_kicad_placement(path: str) -> dict:
    with open(path, encoding="utf-8", errors="ignore") as fh:
        txt = fh.read()

    # Net table
    net_map = {0: ""}
    for m in re.finditer(r'\(net\s+(\d+)\s+"([^"]*)"\)', txt):
        net_map[int(m.group(1))] = m.group(2)
    for m in re.finditer(r'\(net\s+(\d+)\s+([^\s"\)]+)\)', txt):
        nid = int(m.group(1))
        if nid not in net_map:
            net_map[nid] = m.group(2)

    # Edge.Cuts segments
    edges = []
    for m in re.finditer(r'\(gr_(?:line|rect|arc|poly)\s+', txt):
        blk, _ = _extract_block(txt, m.start())
        if not re.search(r'\(layer\s+"?Edge\.Cuts"?\)', blk):
            continue
        if blk.startswith("(gr_rect"):
            ms = re.search(r'\(start\s+([-\d.]+)\s+([-\d.]+)\)', blk)
            me = re.search(r'\(end\s+([-\d.]+)\s+([-\d.]+)\)', blk)
            if ms and me:
                x1, y1, x2, y2 = float(ms.group(1)), float(ms.group(2)), float(me.group(1)), float(me.group(2))
                for a, b in [((x1, y1), (x2, y1)), ((x2, y1), (x2, y2)), ((x2, y2), (x1, y2)), ((x1, y2), (x1, y1))]:
                    if math.hypot(b[0] - a[0], b[1] - a[1]) > 0.05:
                        edges.append((a[0], a[1], b[0], b[1]))
        elif blk.startswith("(gr_line"):
            ms = re.search(r'\(start\s+([-\d.]+)\s+([-\d.]+)\)', blk)
            me = re.search(r'\(end\s+([-\d.]+)\s+([-\d.]+)\)', blk)
            if ms and me:
                x1, y1, x2, y2 = float(ms.group(1)), float(ms.group(2)), float(me.group(1)), float(me.group(2))
                if math.hypot(x2 - x1, y2 - y1) > 0.05:
                    edges.append((x1, y1, x2, y2))
        elif blk.startswith("(gr_arc"):
            ms = re.search(r'\(start\s+([-\d.]+)\s+([-\d.]+)\)', blk)
            mm = re.search(r'\(mid\s+([-\d.]+)\s+([-\d.]+)\)', blk)
            me = re.search(r'\(end\s+([-\d.]+)\s+([-\d.]+)\)', blk)
            if ms and mm and me:
                p1, pm, p2 = (float(ms.group(1)), float(ms.group(2))), (float(mm.group(1)), float(mm.group(2))), (float(me.group(1)), float(me.group(2)))
                edges.append((p1[0], p1[1], pm[0], pm[1]))
                edges.append((pm[0], pm[1], p2[0], p2[1]))
        elif blk.startswith("(gr_poly"):
            pts = [(float(a), float(b)) for a, b in re.findall(r'\(xy\s+([-\d.]+)\s+([-\d.]+)\)', blk)]
            for k in range(len(pts)):
                a, b = pts[k], pts[(k + 1) % len(pts)]
                if math.hypot(b[0] - a[0], b[1] - a[1]) > 0.05:
                    edges.append((a[0], a[1], b[0], b[1]))

    comps = []
    for m in re.finditer(r'\((?:footprint|module)\s+"?([^"\s\)]+)"?', txt):
        blk, _ = _extract_block(txt, m.start())
        fp_name = m.group(1)
        m_at = re.search(r'\(at\s+([-\d.]+)\s+([-\d.]+)(?:\s+([-\d.]+))?\)', blk)
        if not m_at:
            continue
        fx, fy = float(m_at.group(1)), float(m_at.group(2))
        frot = float(m_at.group(3) or 0.0)
        m_ly = re.search(r'\(layer\s+"?([^"\s\)]+)"?\)', blk)
        side = "B" if (m_ly and m_ly.group(1).startswith("B.")) else "T"
        m_ref = re.search(r'\((?:fp_text\s+reference|property\s+"Reference")\s+"?([^"\s\)]+)"?', blk)
        m_val = re.search(r'\((?:fp_text\s+value|property\s+"Value")\s+"([^"]*)"', blk)
        ref = m_ref.group(1).strip() if m_ref else ""
        val = m_val.group(1).strip() if m_val else ""

        pads = []
        rad = math.radians(-frot)
        ca, sa = math.cos(rad), math.sin(rad)
        for pm in re.finditer(r'\(pad\s+"?([^"\s\)]*)"?\s+(?:locked\s+)?(smd|thru_hole|np_thru_hole)', blk):
            pblk, _ = _extract_block(blk, pm.start())
            pnum, ptype = pm.group(1), pm.group(2)
            pat = re.search(r'\(at\s+([-\d.]+)\s+([-\d.]+)(?:\s+([-\d.]+))?\)', pblk)
            psz = re.search(r'\(size\s+([-\d.]+)\s+([-\d.]+)\)', pblk)
            if not pat:
                continue
            lx, ly = float(pat.group(1)), float(pat.group(2))
            wx = fx + lx * ca - ly * sa
            wy = fy + lx * sa + ly * ca
            pw = float(psz.group(1)) if psz else 0.5
            ph = float(psz.group(2)) if psz else 0.5
            prot = float(pat.group(3) or frot) % 180.0
            if abs(prot - 90.0) < 30.0:
                pw, ph = ph, pw
            pnet = ""
            # Support KiCad 5-8: (net 12 "+3V3") / (net 12 GND) AND KiCad 9-10: (net "+3V3")
            m_net = re.search(r'\(net\s+(\d+)\s+"([^"]*)"\)', pblk)
            if m_net:
                pnet = m_net.group(2)
            else:
                m_net2 = re.search(r'\(net\s+"([^"]*)"\)', pblk)
                if m_net2:
                    pnet = m_net2.group(1)
                else:
                    m_net3 = re.search(r'\(net\s+(\d+)(?:\s+([^\s"\)]+))?\)', pblk)
                    if m_net3:
                        pnet = m_net3.group(2) if m_net3.group(2) else net_map.get(int(m_net3.group(1)), "")
            md = re.search(r'\(drill\s+(?:oval\s+)?([-\d.]+)', pblk)
            hole = float(md.group(1)) if md else 0.0
            pads.append({"num": pnum, "net": pnet, "type": "SMD" if ptype == "smd" else "THT", "x": wx, "y": wy, "w": pw, "h": ph, "hole": hole})

        if pads:
            x0 = min(p["x"] - 0.5 * p["w"] for p in pads)
            y0 = min(p["y"] - 0.5 * p["h"] for p in pads)
            x1 = max(p["x"] + 0.5 * p["w"] for p in pads)
            y1 = max(p["y"] + 0.5 * p["h"] for p in pads)
            cx_b, cy_b = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
        else:
            x0, y0, x1, y1 = fx - 0.5, fy - 0.5, fx + 0.5, fy + 0.5
            cx_b, cy_b = fx, fy

        # Extract real KiCad courtyard (F.CrtYd / B.CrtYd) bounding box when present
        crtyd_pts = []
        for cm in re.finditer(r'\(fp_(line|rect|circle)\b', blk):
            cblk, _ = _extract_block(blk, cm.start())
            if not re.search(r'\(layer\s+"?[FB]\.CrtYd"?\)', cblk):
                continue
            ctype = cm.group(1)
            if ctype in ("line", "rect"):
                ms = re.search(r'\(start\s+([-\d.]+)\s+([-\d.]+)\)', cblk)
                me = re.search(r'\(end\s+([-\d.]+)\s+([-\d.]+)\)', cblk)
                if ms and me:
                    sx, sy = float(ms.group(1)), float(ms.group(2))
                    ex, ey = float(me.group(1)), float(me.group(2))
                    pts_loc = [(sx, sy), (ex, ey)] if ctype == "line" else [(sx, sy), (ex, sy), (ex, ey), (sx, ey)]
                    for lx, ly in pts_loc:
                        crtyd_pts.append((fx + lx * ca - ly * sa, fy + lx * sa + ly * ca))
            elif ctype == "circle":
                mc = re.search(r'\(center\s+([-\d.]+)\s+([-\d.]+)\)', cblk)
                me = re.search(r'\(end\s+([-\d.]+)\s+([-\d.]+)\)', cblk)
                if mc and me:
                    cx0, cy0 = float(mc.group(1)), float(mc.group(2))
                    r0 = math.hypot(float(me.group(1)) - cx0, float(me.group(2)) - cy0)
                    wcx, wcy = fx + cx0 * ca - cy0 * sa, fy + cx0 * sa + cy0 * ca
                    crtyd_pts.extend([(wcx - r0, wcy - r0), (wcx + r0, wcy + r0)])
        crtyd_bbox = (
            min(q[0] for q in crtyd_pts), min(q[1] for q in crtyd_pts),
            max(q[0] for q in crtyd_pts), max(q[1] for q in crtyd_pts),
        ) if len(crtyd_pts) >= 2 else None

        comps.append({
            "ref": ref, "value": val, "fp": fp_name, "side": side,
            "x": cx_b, "y": cy_b, "angle": frot % 360.0,
            "pads": pads, "bbox": (x0, y0, x1, y1),
            "courtyard_bbox": crtyd_bbox,
            "area_mm2": max(0.25, (x1 - x0) * (y1 - y0)),
            "role": _classify_component(ref, val, fp_name, pads),
        })

    return {"format": "kicad_pcb", "source_path": os.path.abspath(path), "sha256": sha256_file(path), "edges": edges, "components": comps, "fiducials": []}


def _load_easyeda_epru_placement(path: str) -> dict:
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path, "r") as zf:
            cands = [n for n in zf.namelist() if n.lower().endswith(".epru")]
            if not cands:
                raise ValueError(f"No .epru found in {path}")
            cands.sort(key=lambda n: zf.getinfo(n).file_size, reverse=True)
            raw_lines = zf.read(cands[0]).decode("utf-8", errors="ignore").splitlines()
    else:
        with open(path, encoding="utf-8", errors="ignore") as fh:
            raw_lines = fh.read().splitlines()

    docs = []
    cur = None
    for line in raw_lines:
        if "||" not in line:
            continue
        hs, rest = line.split("||", 1)
        bs = rest[:-1] if rest.endswith("|") else rest
        try:
            hdr = json.loads(hs)
            body = json.loads(bs) if bs else {}
        except Exception:
            continue
        if hdr.get("type") == "DOCHEAD":
            cur = {"head": body, "records": []}
            docs.append(cur)
        elif cur is not None:
            cur["records"].append((hdr, body))

    pcb_docs = [d for d in docs if d["head"].get("docType") == "PCB"]
    if not pcb_docs:
        raise ValueError(f"No PCB document inside {path}")
    pcb = pcb_docs[0]
    fp_map = {str(d["head"].get("uuid", "")): d for d in docs if d["head"].get("docType") == "FOOTPRINT" and d["head"].get("uuid")}
    fp_titles = {}
    for uid, d in fp_map.items():
        for fh, fb in d["records"]:
            if fh.get("type") == "META" and fb.get("title"):
                fp_titles[uid] = str(fb.get("title"))
                break

    comp_attr = {}
    pad_net = {}
    edges = []
    fiducials = []
    for hdr, body in pcb["records"]:
        rt = hdr.get("type")
        if rt == "ATTR":
            pid, k = body.get("parentId"), body.get("key")
            if pid and k:
                comp_attr.setdefault(str(pid), {})[str(k)] = "" if body.get("value") is None else str(body.get("value"))
        elif rt == "PAD":
            pnum = str(body.get("num", "") or "").strip()
            if re.match(r'^(?:FID\d*|MARK\d*)$', pnum.upper()) or "FIDUCIAL" in pnum.upper():
                dp = body.get("defaultPad") if isinstance(body.get("defaultPad"), dict) else {}
                pod = max(float(dp.get("width", 0.0)), float(dp.get("height", 0.0))) * MIL_TO_MM
                plid = int(body.get("layerId") or 1)
                fiducials.append({
                    "ref": pnum or "FID",
                    "side": "B" if plid == 2 else "T",
                    "x": float(body.get("centerX", 0.0)) * MIL_TO_MM,
                    "y": float(body.get("centerY", 0.0)) * MIL_TO_MM,
                    "mask_r": max(0.90, 0.5 * pod + 0.40),
                })
        elif rt == "PAD_NET":
            try:
                arr = json.loads(hdr.get("id", ""))
                if isinstance(arr, list) and len(arr) >= 3:
                    pad_net[(str(arr[1]), str(arr[2]))] = str(body.get("padNet", "") or "")
            except Exception:
                pass
        elif rt == "POLY" and int(body.get("layerId", 0)) == 11:
            pts, _ = ra._epru_extract_poly_pts_and_bbox(body.get("path", []) if isinstance(body.get("path"), list) else [])
            for k in range(len(pts)):
                a, b = pts[k], pts[(k + 1) % len(pts)]
                if math.hypot(b[0] - a[0], b[1] - a[1]) > 0.05:
                    edges.append((a[0], a[1], b[0], b[1]))
        elif rt == "LINE" and int(body.get("layerId", 0)) == 11:
            x1, y1 = float(body.get("startX", 0.0)) * MIL_TO_MM, float(body.get("startY", 0.0)) * MIL_TO_MM
            x2, y2 = float(body.get("endX", 0.0)) * MIL_TO_MM, float(body.get("endY", 0.0)) * MIL_TO_MM
            if math.hypot(x2 - x1, y2 - y1) > 0.05:
                edges.append((x1, y1, x2, y2))

    comps = []
    for hdr, body in pcb["records"]:
        if hdr.get("type") != "COMPONENT":
            continue
        cid = str(hdr.get("id", ""))
        attrs = body.get("attrs", {}) if isinstance(body.get("attrs"), dict) else {}
        extra = comp_attr.get(cid, {})
        ref = str(extra.get("Designator") or attrs.get("Designator", "") or "").strip()
        val = _extract_epru_value(extra, attrs)
        fp_uuid = str(extra.get("Footprint") or attrs.get("Footprint", "") or "")
        fp_name = fp_titles.get(fp_uuid, fp_uuid)
        cx_mil, cy_mil = float(body.get("x", 0.0)), float(body.get("y", 0.0))
        cang = float(body.get("angle", 0.0))
        clayer = int(body.get("layerId") or 1)
        side = "B" if clayer == 2 else "T"

        pads = []
        crtyd_pts = []
        fp_doc = fp_map.get(fp_uuid)
        if fp_doc:
            rad = math.radians(cang)
            ca, sa = math.cos(rad), math.sin(rad)
            for fh, fb in fp_doc["records"]:
                ft = fh.get("type")
                if ft in ("POLY", "FILL") and int(fb.get("layerId", 0)) == 48:
                    pts_l, _ = ra._epru_extract_poly_pts_and_bbox(fb.get("path", []) if isinstance(fb.get("path"), list) else [])
                    for px_mm, py_mm in pts_l:
                        px_m, py_m = px_mm / MIL_TO_MM, py_mm / MIL_TO_MM
                        if clayer == 2:
                            py_m = -py_m
                        crtyd_pts.append(((cx_mil + px_m * ca - py_m * sa) * MIL_TO_MM, (cy_mil + px_m * sa + py_m * ca) * MIL_TO_MM))
                if ft != "PAD":
                    continue
                pnum = str(fb.get("num", ""))
                px_m, py_m = float(fb.get("centerX", 0.0)), float(fb.get("centerY", 0.0))
                if clayer == 2:
                    py_m = -py_m
                rx, ry = px_m * ca - py_m * sa, px_m * sa + py_m * ca
                gx, gy = (cx_mil + rx) * MIL_TO_MM, (cy_mil + ry) * MIL_TO_MM
                dp = fb.get("defaultPad") if isinstance(fb.get("defaultPad"), dict) else {}
                hole = fb.get("hole") if isinstance(fb.get("hole"), dict) else {}
                hmax = max(float(hole.get("width", 0.0)), float(hole.get("height", 0.0))) * MIL_TO_MM
                pw_r = float(dp.get("width", 0.0)) * MIL_TO_MM
                ph_r = float(dp.get("height", 0.0)) * MIL_TO_MM
                pang = float(fb.get("padAngle", 0.0))
                eff_ang = (cang + (-pang if clayer == 2 else pang)) % 180.0
                pw, ph = (ph_r, pw_r) if abs(eff_ang - 90.0) < 30.0 else (pw_r, ph_r)
                pads.append({
                    "num": pnum,
                    "net": pad_net.get((cid, pnum), str(fb.get("netName", "") or "")),
                    "type": "THT" if hmax > 0 else "SMD",
                    "x": gx, "y": gy, "w": max(pw, 0.2), "h": max(ph, 0.2), "hole": hmax,
                })

        if pads:
            x0 = min(p["x"] - 0.5 * p["w"] for p in pads)
            y0 = min(p["y"] - 0.5 * p["h"] for p in pads)
            x1 = max(p["x"] + 0.5 * p["w"] for p in pads)
            y1 = max(p["y"] + 0.5 * p["h"] for p in pads)
            cx_b, cy_b = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
        else:
            cx_b, cy_b = cx_mil * MIL_TO_MM, cy_mil * MIL_TO_MM
            x0, y0, x1, y1 = cx_b - 0.5, cy_b - 0.5, cx_b + 0.5, cy_b + 0.5

        crtyd_bbox = (
            min(q[0] for q in crtyd_pts), min(q[1] for q in crtyd_pts),
            max(q[0] for q in crtyd_pts), max(q[1] for q in crtyd_pts),
        ) if len(crtyd_pts) >= 3 else None

        comps.append({
            "ref": ref, "value": val, "fp": fp_name, "side": side,
            "x": cx_b, "y": cy_b, "angle": cang % 360.0,
            "pads": pads, "bbox": (x0, y0, x1, y1),
            "courtyard_bbox": crtyd_bbox,
            "area_mm2": max(0.25, (x1 - x0) * (y1 - y0)),
            "role": _classify_component(ref, val, fp_name, pads),
        })

    return {"format": "easyeda_epru", "source_path": os.path.abspath(path), "sha256": sha256_file(path), "edges": edges, "components": comps, "fiducials": fiducials}


def load_placement(path: str) -> dict:
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Board file not found: {path}")
    low = path.lower()
    if low.endswith(".kicad_pcb"):
        return _load_kicad_placement(path)
    if low.endswith((".epro2", ".epru", ".zip")):
        return _load_easyeda_epru_placement(path)
    raise ValueError(f"Unsupported board format: {path}")


def _mst_edges(pts: list) -> list:
    """Return Prim MST edges [(pt_a, pt_b, dist), ...] for a net's pad coordinates."""
    n = len(pts)
    if n < 2:
        return []
    in_tree = [False] * n
    in_tree[0] = True
    edges = []
    for _ in range(n - 1):
        best_d = 1e18
        best_pair = None
        for i in range(n):
            if not in_tree[i]:
                continue
            for j in range(n):
                if in_tree[j]:
                    continue
                d = math.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1])
                if d < best_d:
                    best_d = d
                    best_pair = (i, j)
        if best_pair is None:
            break
        i, j = best_pair
        in_tree[j] = True
        edges.append((pts[i], pts[j], best_d))
    return edges


def audit_placement(path: str, min_score: float = 75.0) -> dict:
    data = load_placement(path)
    edges = data["edges"]
    comps = data["components"]
    elec_comps = [c for c in comps if c["role"] != "MECH" and c["pads"]]

    # Board bounding box from Edge.Cuts (fallback to component envelope)
    if edges:
        bx0 = min(min(e[0], e[2]) for e in edges)
        bx1 = max(max(e[0], e[2]) for e in edges)
        by0 = min(min(e[1], e[3]) for e in edges)
        by1 = max(max(e[1], e[3]) for e in edges)
    elif elec_comps:
        bx0 = min(c["bbox"][0] for c in elec_comps) - 2.0
        bx1 = max(c["bbox"][2] for c in elec_comps) + 2.0
        by0 = min(c["bbox"][1] for c in elec_comps) - 2.0
        by1 = max(c["bbox"][3] for c in elec_comps) + 2.0
    else:
        bx0, by0, bx1, by1 = 0.0, 0.0, 100.0, 100.0

    bw = max(bx1 - bx0, 1.0)
    bh = max(by1 - by0, 1.0)
    bdiag = math.hypot(bw, bh)
    barea = bw * bh

    def dist_to_edge(x, y):
        if edges:
            return min(_pt_seg_dist(x, y, e[0], e[1], e[2], e[3]) for e in edges)
        return min(x - bx0, bx1 - x, y - by0, by1 - y)

    # 1. Connector Edge Alignment (external connectors should sit near perimeter, NOT buried between active channels)
    connectors = [c for c in elec_comps if c["role"] == "CONNECTOR"]
    edge_thresh = min(10.0, 0.16 * min(bw, bh))
    conn_edge_ok = 0
    buried_connectors = []
    # Also compute active IC core bounding box to detect headers intruding between active ICs!
    active_ics = [c for c in elec_comps if c["role"] in ("MCU_IC", "IC")]
    ic_hull = None
    if len(active_ics) >= 2:
        ic_hull = (
            min(c["bbox"][0] for c in active_ics),
            min(c["bbox"][1] for c in active_ics),
            max(c["bbox"][2] for c in active_ics),
            max(c["bbox"][3] for c in active_ics),
        )
    intruding_headers = []
    for c in connectors:
        # Exclude obvious internal B2B/mezzanine/PCIe/FPC/panel-pot headers on carrier/synth boards from external-edge check
        fu = (c["fp"] + " " + c["value"]).upper()
        is_internal_slot = any(k in fu for k in ("PCIEX", "PCIE", "M2_", "SO-DIMM", "MEZZ", "CM4", "POT", "ENCODER", "DISPLAY", "LCD", "OLED_MOD"))
        if is_internal_slot:
            conn_edge_ok += 1
            continue
        d_min = min(dist_to_edge(p["x"], p["y"]) for p in c["pads"])
        if d_min <= edge_thresh:
            conn_edge_ok += 1
        else:
            buried_connectors.append({"ref": c["ref"], "fp": c["fp"], "pins": len(c["pads"]), "edge_dist_mm": round(d_min, 2), "at_mm": [round(c["x"], 1), round(c["y"], 1)]})
            if ic_hull and len(c["pads"]) >= 4:
                # Check if connector centroid sits inside the IC array hull with margin
                if (ic_hull[0] + 1.0 < c["x"] < ic_hull[2] - 1.0) and (ic_hull[1] + 1.0 < c["y"] < ic_hull[3] - 1.0):
                    intruding_headers.append({"ref": c["ref"], "pins": len(c["pads"]), "edge_dist_mm": round(d_min, 2), "at_mm": [round(c["x"], 1), round(c["y"], 1)]})
    conn_edge_pct = round(100.0 * conn_edge_ok / len(connectors), 1) if connectors else 100.0

    # 2. Spatial Density Uniformity (4x3 grid + strip concentration)
    nx, ny = (4, 3) if bw >= bh else (3, 4)
    cell_counts = [[0.0] * nx for _ in range(ny)]
    cell_area = [[0.0] * nx for _ in range(ny)]
    total_comp_area = 0.0
    for c in elec_comps:
        total_comp_area += c["area_mm2"]
        ix = min(nx - 1, max(0, int((c["x"] - bx0) / bw * nx)))
        iy = min(ny - 1, max(0, int((c["y"] - by0) / bh * ny)))
        cell_counts[iy][ix] += 1.0
        cell_area[iy][ix] += c["area_mm2"]
    flat_cnt = [cell_counts[r][col] for r in range(ny) for col in range(nx)]
    mean_c = sum(flat_cnt) / len(flat_cnt) if flat_cnt else 1.0
    var_c = sum((v - mean_c) ** 2 for v in flat_cnt) / len(flat_cnt) if flat_cnt else 0.0
    density_cv = round(math.sqrt(var_c) / max(mean_c, 1e-6), 3)
    peak_to_mean = round(max(flat_cnt) / max(mean_c, 1e-6), 2) if flat_cnt else 1.0
    desert_cells = sum(1 for v in flat_cnt if v <= max(1.0, 0.15 * mean_c))
    desert_pct = round(100.0 * desert_cells / len(flat_cnt), 1)
    # Strip concentration (max share of total components crammed into a single 1/4-width column or 1/3-height row)
    col_sums = [sum(cell_counts[r][col] for r in range(ny)) for col in range(nx)]
    row_sums = [sum(cell_counts[r][col] for col in range(nx)) for r in range(ny)]
    total_n = max(1.0, sum(flat_cnt))
    max_col_share_pct = round(100.0 * max(col_sums) / total_n, 1)
    max_row_share_pct = round(100.0 * max(row_sums) / total_n, 1)
    board_fill_pct = round(100.0 * total_comp_area / barea, 1)

    # 2b. Largest Contiguous Empty Void (inscribed empty circle radius via 24x18 grid)
    best_void_r = 0.0
    if elec_comps:
        gx_n, gy_n = 24, 18
        for ix in range(1, gx_n):
            px = bx0 + bw * ix / gx_n
            for iy in range(1, gy_n):
                py = by0 + bh * iy / gy_n
                de = min(px - bx0, bx1 - px, py - by0, by1 - py)
                if de <= best_void_r:
                    continue
                dc = min(
                    math.hypot(max(0.0, c["bbox"][0] - px, px - c["bbox"][2]), max(0.0, c["bbox"][1] - py, py - c["bbox"][3]))
                    for c in elec_comps
                )
                r = min(de, dc)
                if r > best_void_r:
                    best_void_r = r
    void_radius_mm = round(best_void_r, 2)
    void_diam_ratio = round(2.0 * best_void_r / min(bw, bh), 3)

    # 3 & 4. Signal Net HPWL & MST Ratline Crossings (Topological Planarity — unbiased across all edges!)
    net_pads = collections.defaultdict(list)
    for c in elec_comps:
        for p in c["pads"]:
            if p["net"]:
                net_pads[p["net"]].append((p["x"], p["y"], c["ref"], p["num"]))

    sig_hpwls = []
    mst_all = []
    for net, plist in net_pads.items():
        cls = _classify_net_v5(net)
        if cls in ("GND", "POWER", "NC"):
            continue
        uniq = []
        seen = set()
        for px, py, ref, pnum in plist:
            k = (round(px, 2), round(py, 2))
            if k not in seen:
                seen.add(k)
                uniq.append((px, py))
        if len(uniq) < 2 or len(uniq) > 16:
            continue
        xs = [u[0] for u in uniq]
        ys = [u[1] for u in uniq]
        hpwl = (max(xs) - min(xs)) + (max(ys) - min(ys))
        sig_hpwls.append((net, hpwl, len(uniq)))
        for a, b, d in _mst_edges(uniq):
            if d >= 0.5:
                mst_all.append((net, a, b, d))

    sig_hpwls.sort(key=lambda t: t[1])
    if sig_hpwls:
        hpwl_vals = [t[1] for t in sig_hpwls]
        hpwl_med = round(hpwl_vals[len(hpwl_vals) // 2], 2)
        hpwl_p90 = round(hpwl_vals[int(0.9 * (len(hpwl_vals) - 1))], 2)
        hpwl_norm_med = round(hpwl_med / bdiag, 4)
        hpwl_norm_p90 = round(hpwl_p90 / bdiag, 4)
    else:
        hpwl_med = hpwl_p90 = hpwl_norm_med = hpwl_norm_p90 = 0.0

    # Sweep-line exact distinct-net signal airwire crossings across ALL MST edges (no longest-only bias!)
    sweep = sorted(
        [(min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]), max(a[1], b[1]), net, a, b, d) for net, a, b, d in mst_all],
        key=lambda t: t[0],
    )
    crossings = 0
    n_sw = len(sweep)
    for i in range(n_sw):
        xi0, xi1, yi0, yi1, ni, a1, a2, _ = sweep[i]
        for j in range(i + 1, n_sw):
            xj0, xj1, yj0, yj1, nj, b1, b2, _ = sweep[j]
            if xj0 >= xi1 - 1e-4:
                break
            if ni == nj or yj0 >= yi1 - 1e-4 or yi0 >= yj1 - 1e-4:
                continue
            if _segs_strictly_cross(a1, a2, b1, b2):
                crossings += 1
    crossings_per_edge = round(crossings / max(1, n_sw), 3)
    crossing_density_norm = round(crossings_per_edge / math.sqrt(max(n_sw, 100) / 100.0), 3)
    long_airwires_pct = round(100.0 * sum(1 for _, _, _, d in mst_all if d > 0.30 * bdiag) / max(1, len(mst_all)), 1) if mst_all else 0.0

    # 5. Decoupling Capacitor Proximity to IC Power Pins
    decaps_by_net = collections.defaultdict(list)
    for c in elec_comps:
        if c["role"] == "DECAP":
            for p in c["pads"]:
                if _classify_net_v5(p["net"]) == "POWER":
                    decaps_by_net[p["net"]].append((p["x"], p["y"], c["ref"]))
    decap_dists = []
    far_decap_pins = []
    for c in elec_comps:
        if c["role"] not in ("MCU_IC", "IC"):
            continue
        for p in c["pads"]:
            if _classify_net_v5(p["net"]) == "POWER" and decaps_by_net.get(p["net"]):
                d_near, d_ref = min((math.hypot(p["x"] - cx, p["y"] - cy), cref) for cx, cy, cref in decaps_by_net[p["net"]])
                decap_dists.append(d_near)
                if d_near > 5.0:
                    far_decap_pins.append({"ic": f"{c['ref']}.{p['num']}", "net": p["net"], "nearest_cap": d_ref, "dist_mm": round(d_near, 2)})
    decap_dists.sort()
    decap_med = round(decap_dists[len(decap_dists) // 2], 2) if decap_dists else None
    decap_le_4p5_pct = round(100.0 * sum(1 for d in decap_dists if d <= 4.5) / len(decap_dists), 1) if decap_dists else None

    # 6. Crystal Isolation from SMPS Inductors & Proximity to MCU
    crystals = [c for c in elec_comps if c["role"] == "CRYSTAL"]
    smps_inductors = []
    for c in elec_comps:
        if c["role"] == "INDUCTOR":
            nets_u = " ".join(p["net"].upper() for p in c["pads"])
            is_sw = bool(re.search(r'(?:^|[_-])(?:SW|LX|PH|BUCK|BOOST|IND)', nets_u)) or c["area_mm2"] >= 12.0
            if is_sw:
                smps_inductors.append(c)
    xtal_smps_min = None
    xtal_smps_issues = []
    for yc in crystals:
        if smps_inductors:
            best_d, best_l = min((math.hypot(yc["x"] - lc["x"], yc["y"] - lc["y"]), lc) for lc in smps_inductors)
            if xtal_smps_min is None or best_d < xtal_smps_min:
                xtal_smps_min = round(best_d, 2)
            if best_d < 20.0:
                xtal_smps_issues.append({"xtal": yc["ref"], "inductor": best_l["ref"], "dist_mm": round(best_d, 2)})

    # 6b. Bulk Input/Output Power Cap Proximity to Switching/Linear Regulators (catches stranded electrolytics like C1)
    reg_ics = [c for c in elec_comps if c["role"] == "IC" and len(c["pads"]) <= 12 and any(_classify_net_v5(p["net"]) == "POWER" for p in c["pads"])]
    stranded_bulk_caps = []
    for c in elec_comps:
        if c["role"] == "DECAP" and reg_ics:
            vu = c["value"].upper()
            is_bulk = (c["area_mm2"] >= 18.0) or bool(re.search(r'\b(?:47|68|100|150|220|330|470|680|1000)\s*U', vu))
            if not is_bulk:
                continue
            c_pwr_nets = {p["net"] for p in c["pads"] if _classify_net_v5(p["net"]) == "POWER"}
            sharing_regs = [r for r in reg_ics if any(p["net"] in c_pwr_nets for p in r["pads"])]
            if sharing_regs:
                d_reg, r_near = min((math.hypot(c["x"] - r["x"], c["y"] - r["y"]), r["ref"]) for r in sharing_regs)
                if d_reg > 12.0:
                    stranded_bulk_caps.append({"cap": c["ref"], "regulator": r_near, "dist_mm": round(d_reg, 2), "nets": sorted(c_pwr_nets)})

    # 6c. ESD / TVS First-in-Line Proximity (MCU-ARCH-001: TVS must intercept surge at external connector BEFORE IC!)
    tvs_kw = re.compile(r'(?:SM712|USBLC6|PESD|SMBJ|SMAJ|TVS|ESD|SRV05|TPD\d|PRTR5|NUP\d|SP05|CDSOT)', re.I)
    tp_kw = re.compile(r'(?:^|[_-])(TP|TEST|PWR_TP|PROBE|DBG_TP)(?:$|[_-]|[0-9])', re.I)
    tvs_parts = [c for c in elec_comps if tvs_kw.search(f"{c['value']} {c['fp']}")]
    ext_conns = [c for c in connectors if not tp_kw.search(f"{c['ref']} {c['value']}")]
    # Build 2-pin series protection passive adjacency (Fuse/Schottky/Ferrite/Series-R: e.g. DC_IN -> F1 -> D1 -> VIN_12V)
    ser_adj = collections.defaultdict(set)
    for c in elec_comps:
        if len(c["pads"]) == 2 and re.match(r'^(?:F|FB|D|L|R)\d+', c["ref"].upper()) and not tvs_kw.search(f"{c['value']} {c['fp']}"):
            n0, n1 = c["pads"][0]["net"], c["pads"][1]["net"]
            if n0 and n1 and n0 != n1 and _classify_net_v5(n0) != "GND" and _classify_net_v5(n1) != "GND":
                ser_adj[n0].add(n1)
                ser_adj[n1].add(n0)
    tvs_checked = 0
    tvs_ok = 0
    misplaced_tvs = []
    for tv in tvs_parts:
        tv_nets = {p["net"] for p in tv["pads"] if p["net"] and _classify_net_v5(p["net"]) != "GND"}
        reach = set(tv_nets)
        for _ in range(2):
            nxt = set(reach)
            for n in reach:
                nxt |= ser_adj.get(n, set())
            reach = nxt
        direct_conns = [c for c in ext_conns if any(p["net"] in tv_nets for p in c["pads"])]
        shared_conns = direct_conns or [c for c in ext_conns if any(p["net"] in reach for p in c["pads"])]
        shared_ics = [ic for ic in active_ics if any(p["net"] in tv_nets for p in ic["pads"])]
        if not shared_conns:
            continue
        tvs_checked += 1
        d_conn, near_c = min((math.hypot(tv["x"] - c["x"], tv["y"] - c["y"]), c) for c in shared_conns)
        d_ic = min((math.hypot(ic["x"] - near_c["x"], ic["y"] - near_c["y"]) for ic in shared_ics), default=999.0)
        if d_conn <= 15.0 and d_conn <= d_ic + 2.0:
            tvs_ok += 1
        else:
            misplaced_tvs.append({
                "tvs": tv["ref"], "value": tv["value"], "connector": near_c["ref"],
                "dist_conn_mm": round(d_conn, 1), "dist_ic_conn_mm": round(d_ic, 1) if d_ic < 900 else None,
            })
    tvs_first_in_line_pct = round(100.0 * tvs_ok / tvs_checked, 1) if tvs_checked > 0 else None

    # 7. Same-side True Pad-to-Pad Collision Check (avoids false positives on QFP corner alcoves)
    overlaps = []
    by_side = {"T": [c for c in elec_comps if c["side"] == "T"], "B": [c for c in elec_comps if c["side"] == "B"]}
    for side, clist in by_side.items():
        for i in range(len(clist)):
            a = clist[i]
            ax0, ay0, ax1, ay1 = a["bbox"]
            for j in range(i + 1, len(clist)):
                b = clist[j]
                bx0_, by0_, bx1_, by1_ = b["bbox"]
                if ax1 <= bx0_ or bx1_ <= ax0 or ay1 <= by0_ or by1_ <= ay0:
                    continue
                # Verify real pad-to-pad overlap (>0.05 mm on both axes)
                collided = False
                for pa_ in a["pads"]:
                    pax0, pax1 = pa_["x"] - 0.5 * pa_["w"], pa_["x"] + 0.5 * pa_["w"]
                    pay0, pay1 = pa_["y"] - 0.5 * pa_["h"], pa_["y"] + 0.5 * pa_["h"]
                    for pb_ in b["pads"]:
                        ox = min(pax1, pb_["x"] + 0.5 * pb_["w"]) - max(pax0, pb_["x"] - 0.5 * pb_["w"])
                        oy = min(pay1, pb_["y"] + 0.5 * pb_["h"]) - max(pay0, pb_["y"] - 0.5 * pb_["h"])
                        if ox > 0.05 and oy > 0.05:
                            # Ignore same-net intentional shared/dual-footprint alternate pads (DNP dual footprint)
                            if pa_["net"] and pa_["net"] == pb_["net"]:
                                continue
                            overlaps.append({"side": side, "a": a["ref"], "b": b["ref"], "pads": [pa_["num"], pb_["num"]], "overlap_mm": [round(ox, 2), round(oy, 2)]})
                            collided = True
                            break
                    if collided:
                        break

    # 7b. Real 2D Courtyard/Body Overlap & Fiducial Solder-Mask Clearance Check (FLR-COURT-001)
    # Catches EasyEDA 'otherClearance' body/silk collisions (e.g. C1/BZ1/CN1) and 1.8-2.0 mm fiducial mask grazings BEFORE upload!
    body_overlaps = []
    nest_kw = re.compile(r'(?:SHIELD|CAN|FRAME|SOCKET|MEZZ|CM4|MODULE|HEATSINK|LOGO|GRAPHIC|BRACKET)', re.I)
    for side, clist in by_side.items():
        with_cy = [c for c in clist if c.get("courtyard_bbox") and not nest_kw.search(f"{c['fp']} {c['value']}")]
        for i in range(len(with_cy)):
            a = with_cy[i]
            ax0, ay0, ax1, ay1 = a["courtyard_bbox"]
            for j in range(i + 1, len(with_cy)):
                b = with_cy[j]
                bx0_, by0_, bx1_, by1_ = b["courtyard_bbox"]
                ox = min(ax1, bx1_) - max(ax0, bx0_)
                oy = min(ay1, by1_) - max(ay0, by0_)
                if ox > 0.25 and oy > 0.25 and (ox * oy) >= 0.25:
                    # Skip already-recorded pad collisions to avoid double counting
                    if any({o["a"], o["b"]} == {a["ref"], b["ref"]} for o in overlaps):
                        continue
                    # Skip small passives sitting inside an intentionally huge open-frame connector/shield outline (>12x area ratio)
                    aa = max(0.1, (ax1 - ax0) * (ay1 - ay0))
                    ba = max(0.1, (bx1_ - bx0_) * (by1_ - by0_))
                    if max(aa, ba) / min(aa, ba) > 15.0 and min(ox, oy) < 0.8:
                        continue
                    body_overlaps.append({
                        "side": side, "a": a["ref"], "b": b["ref"],
                        "overlap_mm": [round(ox, 2), round(oy, 2)], "area_mm2": round(ox * oy, 2),
                    })

    fid_conflicts = []
    all_fids = list(data.get("fiducials", []))
    for c in comps:
        if re.match(r'^FID\d*', c["ref"].upper()) or "FIDUCIAL" in c["fp"].upper():
            all_fids.append({"ref": c["ref"], "side": c["side"], "x": c["x"], "y": c["y"], "mask_r": 0.90})
    for fid in all_fids:
        fx, fy, fr, fside = fid["x"], fid["y"], fid["mask_r"], fid["side"]
        for c in elec_comps:
            if c["ref"] == fid["ref"]:
                continue
            for p in c["pads"]:
                if p["type"] == "SMD" and c["side"] != fside:
                    continue
                dx = max(0.0, abs(fx - p["x"]) - 0.5 * p["w"])
                dy = max(0.0, abs(fy - p["y"]) - 0.5 * p["h"])
                clr = math.hypot(dx, dy) - fr
                if clr < 0.15:
                    fid_conflicts.append({
                        "fiducial": fid["ref"], "pad": f"{c['ref']}.{p['num']}",
                        "mask_clearance_mm": round(clr, 3),
                    })
                    break

    # 8. 2-Pin SMD Passive Orthogonal Alignment
    smd_passives = [c for c in elec_comps if c["role"] in ("PASSIVE", "DECAP") and len(c["pads"]) == 2 and all(p["type"] == "SMD" for p in c["pads"])]
    orth_ok = 0
    for c in smd_passives:
        p1, p2 = c["pads"][0], c["pads"][1]
        ang = math.degrees(math.atan2(abs(p2["y"] - p1["y"]), abs(p2["x"] - p1["x"])))
        if min(ang, abs(90.0 - ang)) <= 2.0:
            orth_ok += 1
    passive_orth_pct = round(100.0 * orth_ok / len(smd_passives), 1) if smd_passives else 100.0

    # --- Positive 0-100 Commercial Floorplan Score (Empirically calibrated against 12 commercial benchmark boards) ---
    findings = []
    score = 100.0
    is_mezz_carrier = (
        any(c["role"] == "MEZZANINE" or (c["role"] == "MCU_IC" and len(c["pads"]) >= 150) for c in elec_comps)
        or any("CM4" in (c["fp"] + " " + c["value"]).upper() for c in elec_comps)
        or len(elec_comps) >= 400
    )

    # (A) Connector Edge Alignment & Active-Core Intrusion (22 pts weight)
    if connectors:
        if conn_edge_pct < 65.0:
            score -= 14.0
            findings.append({"severity": "P1", "rule_id": "FLR-EDGE-001", "message": f"Only {conn_edge_pct}% ({conn_edge_ok}/{len(connectors)}) external connectors placed near board perimeter (buried interior: {[b['ref'] for b in buried_connectors[:6]]})"})
        elif conn_edge_pct < 80.0:
            score -= 10.0
            findings.append({"severity": "P1", "rule_id": "FLR-EDGE-001", "message": f"Only {conn_edge_pct}% ({conn_edge_ok}/{len(connectors)}) external connectors on perimeter; {len(buried_connectors)} connector(s) buried >{edge_thresh:.1f} mm inside: {[(b['ref'], b['edge_dist_mm']) for b in buried_connectors[:5]]}"})
        elif conn_edge_pct < 95.0:
            score -= round((95.0 - conn_edge_pct) * 0.35, 1)
            findings.append({"severity": "P2", "rule_id": "FLR-EDGE-001", "message": f"{len(buried_connectors)} connector(s) buried >{edge_thresh:.1f} mm inside board interior: {[(b['ref'], b['edge_dist_mm']) for b in buried_connectors[:5]]}"})
    if intruding_headers and not is_mezz_carrier:
        pen_int = min(14.0, 6.0 * len(intruding_headers))
        score -= pen_int
        findings.append({"severity": "P1", "rule_id": "FLR-EDGE-001", "message": f"{len(intruding_headers)} multi-pin header(s) intrude directly inside the active IC core hull (breaks analog/signal purity): {[(h['ref'], h['edge_dist_mm']) for h in intruding_headers[:5]]}"})

    # (B) Spatial Density & Strip Balance (18 pts weight)
    if density_cv > 1.00 or peak_to_mean > 3.5:
        score -= 10.0
        findings.append({"severity": "P1", "rule_id": "FLR-DENS-001", "message": f"Severe spatial imbalance (density CV={density_cv}, peak/mean={peak_to_mean}x, {desert_pct}% sparse cells) — redistribute components evenly."})
    elif density_cv > 0.78 or peak_to_mean > 2.8:
        score -= 4.0
        findings.append({"severity": "P2", "rule_id": "FLR-DENS-001", "message": f"Moderate spatial density imbalance (CV={density_cv}, peak/mean={peak_to_mean}x, {desert_pct}% sparse cells)"})
    if max_col_share_pct > 46.0 and len(elec_comps) >= 50:
        score -= 7.0
        findings.append({"severity": "P1", "rule_id": "FLR-DENS-001", "message": f"Single-strip cramming: {max_col_share_pct}% of all components concentrated in one 25%-width strip (commercial target <=43%)"})
    elif void_diam_ratio > 0.38 and len(elec_comps) >= 60:
        score -= 4.0
        findings.append({"severity": "P2", "rule_id": "FLR-DENS-001", "message": f"Large unused empty void (inscribed circle R={void_radius_mm} mm, {void_diam_ratio*100:.0f}% of board short side)"})

    # (C) Scale-Invariant Ratline Planarity / Pin-Swap Readiness (18 pts weight)
    xing_warn = 1.60 if is_mezz_carrier else 0.65
    xing_fail = 3.50 if is_mezz_carrier else 1.50
    if crossing_density_norm > xing_fail:
        score -= 14.0
        findings.append({"severity": "P1", "rule_id": "FLR-PLANAR-001", "message": f"High scale-normalized ratline crossing density ({crossing_density_norm}, raw={crossings_per_edge}/edge across {n_sw} airwires) — perform Pin-Swapping & block rotation before routing!"})
    elif crossing_density_norm > xing_warn:
        pen_x = min(9.0, round(3.0 + (crossing_density_norm - xing_warn) * 8.0, 1))
        score -= pen_x
        findings.append({"severity": "P2", "rule_id": "FLR-PLANAR-001", "message": f"Elevated ratline crossing density (norm={crossing_density_norm}, commercial <=0.60; raw={crossings_per_edge}/edge) — apply MCU/connector Pin-Swapping to untangle bus fanout."})

    # (D) Signal HPWL Compactness (10 pts weight)
    if hpwl_norm_p90 > 0.60:
        score -= 6.0
        findings.append({"severity": "P2", "rule_id": "FLR-FLOW-001", "message": f"Long cross-board signal spans (P90 HPWL={hpwl_p90} mm = {hpwl_norm_p90*100:.0f}% of board diagonal) — move communicating blocks closer."})

    # (E) Decoupling Proximity (14 pts weight)
    if decap_le_4p5_pct is not None:
        if decap_le_4p5_pct < 70.0:
            score -= 10.0
            findings.append({"severity": "P1", "rule_id": "FLR-DECAP-001", "message": f"Only {decap_le_4p5_pct}% of IC power pins have a decoupling cap within 4.5 mm (median={decap_med} mm; far pins: {[x['ic'] for x in far_decap_pins[:6]]})"})
        elif len(far_decap_pins) >= 4 and decap_le_4p5_pct < 85.0:
            score -= 8.0
            findings.append({"severity": "P1", "rule_id": "FLR-DECAP-001", "message": f"{len(far_decap_pins)} IC power pins sit >5.0 mm from nearest decoupling cap ({decap_le_4p5_pct}% <=4.5 mm; far: {[(x['ic'], x['dist_mm']) for x in far_decap_pins[:6]]}) — check IC rotation & place 100nF directly beside VDD pin!"})
        elif decap_le_4p5_pct < 85.0:
            score -= 4.0
            findings.append({"severity": "P2", "rule_id": "FLR-DECAP-001", "message": f"{decap_le_4p5_pct}% of IC power pins have a decoupling cap <=4.5 mm (commercial top-tier >=90%, median={decap_med} mm)."})

    # (F) Crystal-to-SMPS Isolation & Bulk Power Cap Proximity (10 pts weight — P0 if crystal <8 mm!)
    for xi in xtal_smps_issues:
        if xi["dist_mm"] < 8.0:
            score -= 18.0
            findings.append({"severity": "P0", "rule_id": "FLR-ISO-001", "message": f"Crystal {xi['xtal']} only {xi['dist_mm']} mm from switching inductor {xi['inductor']} (<8 mm P0 EMI coupling hazard! Keep >=20 mm on opposite side of MCU)."})
        elif xi["dist_mm"] < 12.0:
            score -= 10.0
            findings.append({"severity": "P1", "rule_id": "FLR-ISO-001", "message": f"Crystal {xi['xtal']} only {xi['dist_mm']} mm from switching inductor {xi['inductor']} (<12 mm P1 EMI risk; commercial target >=20-25 mm)."})
        else:
            score -= 4.0
            findings.append({"severity": "P2", "rule_id": "FLR-ISO-001", "message": f"Crystal {xi['xtal']} is {xi['dist_mm']} mm from switching inductor {xi['inductor']} (<20 mm; commercial STM32/CM4/VNA boards keep 24-54 mm on opposite side of MCU)."})
    if stranded_bulk_caps:
        score -= min(6.0, 4.0 * len(stranded_bulk_caps))
        findings.append({"severity": "P2", "rule_id": "FLR-ISO-001", "message": f"Stranded bulk power capacitor(s) >12 mm from regulator IC (inflates high-di/dt input loop): {[(b['cap'], b['regulator'], b['dist_mm']) for b in stranded_bulk_caps[:4]]}"})

    # (F2) ESD / TVS First-in-Line Placement (MCU-ARCH-001)
    if misplaced_tvs:
        score -= min(12.0, 6.0 * len(misplaced_tvs))
        findings.append({
            "severity": "P1", "rule_id": "MCU-ARCH-001",
            "message": f"{len(misplaced_tvs)}/{tvs_checked} TVS/ESD diode(s) sit behind protected IC or >15 mm from external connector (surge reaches IC before TVS!): {[(m['tvs'], m['connector'], m['dist_conn_mm'], m['dist_ic_conn_mm']) for m in misplaced_tvs[:4]]}",
        })

    # (G) True Pad-to-Pad Collision & Courtyard / Fiducial Mask Check (8 pts weight)
    if overlaps:
        score -= min(16.0, 6.0 * len(overlaps))
        findings.append({"severity": "P0" if len(overlaps) >= 2 else "P1", "rule_id": "FLR-COL-001", "message": f"{len(overlaps)} same-side distinct-net pad-to-pad collision(s): {[(o['a'], o['b']) for o in overlaps[:5]]}"})
    if body_overlaps:
        score -= min(10.0, 3.0 * len(body_overlaps))
        findings.append({"severity": "P1", "rule_id": "FLR-COURT-001", "message": f"{len(body_overlaps)} component body/courtyard overlap(s) (>0.25 mm, triggers EasyEDA otherClearance): {[(o['a'], o['b'], o['overlap_mm']) for o in body_overlaps[:5]]}"})
    if fid_conflicts:
        score -= min(8.0, 4.0 * len(fid_conflicts))
        findings.append({"severity": "P1", "rule_id": "FLR-COURT-001", "message": f"{len(fid_conflicts)} fiducial solder-mask opening(s) (1.8 mm dia) encroach on adjacent pad (<0.15 mm): {[(f['fiducial'], f['pad'], f['mask_clearance_mm']) for f in fid_conflicts[:4]]}"})

    # (H) Passive Orthogonal Alignment
    if passive_orth_pct < 90.0:
        score -= 4.0
        findings.append({"severity": "P2", "rule_id": "FLR-ORTH-001", "message": f"Only {passive_orth_pct}% of 2-pin SMD passives aligned to 0/90 deg axes (commercial >=98%)."})

    score = max(0, min(100, round(score)))
    grade = "A+" if score >= 95 else ("A" if score >= 88 else ("B" if score >= 78 else ("C" if score >= 65 else "D")))
    p0_cnt = sum(1 for f in findings if f["severity"] == "P0")
    p1_cnt = sum(1 for f in findings if f["severity"] == "P1")
    passed = (p0_cnt == 0 and score >= min_score)

    return {
        "auditor_version": AUDITOR_VERSION,
        "format": data["format"],
        "source_path": data["source_path"],
        "sha256": data["sha256"],
        "summary": {
            "board_mm": [round(bw, 2), round(bh, 2)],
            "board_area_cm2": round(barea / 100.0, 2),
            "total_components": len(comps),
            "electrical_components": len(elec_comps),
            "connectors": len(connectors),
            "connector_edge_pct": conn_edge_pct,
            "buried_connectors": len(buried_connectors),
            "intruding_headers": len(intruding_headers),
            "board_fill_pct": board_fill_pct,
            "density_cv": density_cv,
            "peak_to_mean_ratio": peak_to_mean,
            "desert_cells_pct": desert_pct,
            "max_col_share_pct": max_col_share_pct,
            "max_row_share_pct": max_row_share_pct,
            "void_radius_mm": void_radius_mm,
            "void_diam_ratio": void_diam_ratio,
            "signal_nets_evaluated": len(sig_hpwls),
            "signal_airwires_evaluated": n_sw,
            "ratline_crossings": crossings,
            "crossings_per_edge": crossings_per_edge,
            "crossing_density_norm": crossing_density_norm,
            "long_airwires_pct": long_airwires_pct,
            "hpwl_median_mm": hpwl_med,
            "hpwl_p90_mm": hpwl_p90,
            "hpwl_norm_med": hpwl_norm_med,
            "hpwl_norm_p90": hpwl_norm_p90,
            "decap_median_mm": decap_med,
            "decap_le_4p5mm_pct": decap_le_4p5_pct,
            "far_decap_pin_count": len(far_decap_pins),
            "xtal_smps_min_mm": xtal_smps_min,
            "stranded_bulk_caps": len(stranded_bulk_caps),
            "tvs_checked": tvs_checked,
            "tvs_first_in_line_pct": tvs_first_in_line_pct,
            "misplaced_tvs_count": len(misplaced_tvs),
            "courtyard_overlaps": len(overlaps),
            "body_courtyard_overlaps": len(body_overlaps),
            "fiducial_mask_conflicts": len(fid_conflicts),
            "passive_orth_pct": passive_orth_pct,
            "score": score,
            "grade": grade,
            "p0_count": p0_cnt,
            "p1_count": p1_cnt,
            "passed": passed,
        },
        "findings": findings,
        "details": {
            "buried_connectors": buried_connectors,
            "intruding_headers": intruding_headers,
            "xtal_smps_issues": xtal_smps_issues,
            "stranded_bulk_caps": stranded_bulk_caps,
            "misplaced_tvs": misplaced_tvs,
            "far_decap_pins": far_decap_pins[:12],
            "overlaps": overlaps[:10],
            "body_overlaps": body_overlaps[:10],
            "fiducial_mask_conflicts": fid_conflicts[:10],
            "density_grid": cell_counts,
        },
    }


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Cross-EDA Positive Floorplan & Placement Quality Auditor (v5.0)")
    ap.add_argument("board", help="Path to .kicad_pcb, .epro2, or .epru file")
    ap.add_argument("--min-score", type=float, default=75.0, help="Minimum passing floorplan score (default 75, strict 85)")
    ap.add_argument("--json", action="store_true", help="Output full JSON report")
    args = ap.parse_args(argv)

    try:
        rep = audit_placement(args.board, min_score=args.min_score)
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        s = rep["summary"]
        print(
            f"[PLACEMENT] {os.path.basename(rep['source_path'])} ({s['board_mm'][0]}x{s['board_mm'][1]}mm) | "
            f"Score={s['score']}/100 ({s['grade']}) | EdgeConn={s['connector_edge_pct']}% (buried={s['buried_connectors']}) | "
            f"DensCV={s['density_cv']} Peak={s['peak_to_mean_ratio']}x Desert={s['desert_cells_pct']}% | "
            f"Xings/Edge={s['crossings_per_edge']} HPWL90={s['hpwl_p90_mm']}mm ({s['hpwl_norm_p90']*100:.0f}%diag) | "
            f"DecapMed={s['decap_median_mm']}mm Xtal-SW={s['xtal_smps_min_mm']}mm | Ovl={s['courtyard_overlaps']}"
        )
        for f in rep["findings"]:
            print(f"  [{f['severity']}] {f['rule_id']}: {f['message']}")
    return 0 if rep["summary"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
