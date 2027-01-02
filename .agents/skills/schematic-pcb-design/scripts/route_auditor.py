#!/usr/bin/env python3
"""
Coordinate-exact multi-format PCB route auditor (zero third-party dependencies).
Supports:
  - KiCad 5/6/7/8/9 (.kicad_pcb) including straight segments and true arc lengths
  - EasyEDA Pro JSON snapshots (board_final.json / board.json)
  - EasyEDA Pro native PCB files (.epcb / .epcb2 / .epru / .epro2 ZIP)

Exit codes:
  0: Free-space right-angles == 0 AND acute foldbacks == 0 AND unprotected NC TH pads on inner planes == 0
  1: One or more blocking geometry/plane findings detected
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

RULES_VERSION = "5.0.1"
MIL_TO_MM = 0.0254
OUTER_LAYER_NAMES = {"F.Cu", "B.Cu", "*.Cu", "Top", "Bottom", "Top Layer", "Bottom Layer", "TopLayer", "BottomLayer"}


def _canon_outer_side(layer: str) -> str:
    if layer in ("F.Cu", "Top", "Top Layer", "TopLayer"):
        return "TOP"
    if layer in ("B.Cu", "Bottom", "Bottom Layer", "BottomLayer"):
        return "BOT"
    return ""


def _poly_area_mm2(pts: list) -> float:
    if not pts or len(pts) < 3:
        return 0.0
    s = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return abs(0.5 * s)


def _is_power_net_v5(name: str) -> str:
    """Unified cross-EDA net classifier catching KiCad 5-10 (+3.3V, /+3.3v, +1V1, +3.3VA) & EasyEDA rails."""
    if not name:
        return "NC"
    base = name.split("/")[-1].strip()
    u = base.upper()
    if u in ("", "NC", "UNCONNECTED") or u.startswith("UNCONNECTED-("):
        return "NC"
    if re.search(r'(?:^|[_\-\+\s/])(GND|AGND|DGND|PGND|GNDA|GNDD|VSS|AVSS|DVSS|EARTH|CHASSIS|COM)(?:$|[_\-\s\d])', u):
        return "GND"
    if re.search(r'^[+-]?\d+(?:\.\d+)?V(?:[0-9A-Z_]*)$', u) or re.search(r'^[+-]?\d+V\d+[A-Z_]*$', u):
        return "POWER"
    if re.search(r'(?:^|[_\-\+\s/])(VCC|VDD|AVDD|DVDD|IOVDD|VBUS|VUSB|VIN|VOUT|VBAT|VSYS|VREG|VPWR|PWR|VREF|SMPS|BUCK|LDO|RAIL|5V|3V3|3\.3V|12V|24V|1V8|1\.8V|1V2|1V1|2V5|1V65)', u):
        if not re.search(r'(?:_EN|_PG|_PGOOD|_FB|_SNS|_SENSE|_SW|_LX|_PWM|_FLT|_FAULT|_INT|_RST|_DET|_MEAS|_ADC|_MON|_CTRL|_STAT|SW_)', u):
            return "POWER"
    return classify_net(name)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def classify_net(name: str) -> str:
    u = (name or "").upper()
    if not u or u == "UNCONNECTED" or u.startswith("UNCONNECTED-"):
        return "NC"
    if any(k in u for k in ("GND", "VSS", "AGND", "DGND", "PGND", "GNDA")):
        return "GND"
    if any(k in u for k in ("VDD", "VCC", "VAA", "AVDD", "DVDD", "VBUS", "+3V", "+5V", "3V3", "5V", "12V", "-5V", "AVSS", "PWR", "VIN", "VOUT", "V+", "V-")):
        return "POWER"
    if any(k in u for k in ("REF", "VREF", "VCM", "VOCM", "BIAS", "GUARD")):
        return "REF_GUARD"
    if any(k in u for k in ("AIN", "IN+", "IN-", "INP", "INN", "VIN+", "VIN-", "CH", "ADC", "DAC", "AMP", "FILT", "OUT+", "OUT-", "ANA", "SIG", "SHUNT", "SENSE", "DIFF", "PGA", "INA", "OPA")):
        return "ANALOG"
    if any(k in u for k in ("SPI", "SCLK", "MOSI", "MISO", "CS", "I2C", "SDA", "SCL", "UART", "TX", "RX", "USB", "SWD", "CLK", "DRDY", "RST", "RESET", "GPIO", "LED", "BTN", "PWM")):
        return "DIGITAL"
    return "OTHER"


def pt_seg_dist(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 <= 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _orient(ax, ay, bx, by, cx, cy):
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def _on_seg(ax, ay, bx, by, px, py):
    return (
        min(ax, bx) - 1e-9 <= px <= max(ax, bx) + 1e-9
        and min(ay, by) - 1e-9 <= py <= max(ay, by) + 1e-9
    )


def seg_seg_dist(x1, y1, x2, y2, x3, y3, x4, y4) -> float:
    o1 = _orient(x1, y1, x2, y2, x3, y3)
    o2 = _orient(x1, y1, x2, y2, x4, y4)
    o3 = _orient(x3, y3, x4, y4, x1, y1)
    o4 = _orient(x3, y3, x4, y4, x2, y2)
    if (o1 * o2 < 0) and (o3 * o4 < 0):
        return 0.0
    if abs(o1) < 1e-12 and _on_seg(x1, y1, x2, y2, x3, y3):
        return 0.0
    if abs(o2) < 1e-12 and _on_seg(x1, y1, x2, y2, x4, y4):
        return 0.0
    if abs(o3) < 1e-12 and _on_seg(x3, y3, x4, y4, x1, y1):
        return 0.0
    if abs(o4) < 1e-12 and _on_seg(x3, y3, x4, y4, x2, y2):
        return 0.0
    return min(
        pt_seg_dist(x1, y1, x3, y3, x4, y4),
        pt_seg_dist(x2, y2, x3, y3, x4, y4),
        pt_seg_dist(x3, y3, x1, y1, x2, y2),
        pt_seg_dist(x4, y4, x1, y1, x2, y2),
    )


def arc_length_3pt(x1, y1, xm, ym, x2, y2) -> float:
    """Exact circular arc length through (x1,y1) -> (xm,ym) -> (x2,y2)."""
    d = 2.0 * (x1 * (ym - y2) + xm * (y2 - y1) + x2 * (y1 - ym))
    if abs(d) < 1e-10:
        return math.hypot(xm - x1, ym - y1) + math.hypot(x2 - xm, y2 - ym)
    ux = ((x1 * x1 + y1 * y1) * (ym - y2) + (xm * xm + ym * ym) * (y2 - y1) + (x2 * x2 + y2 * y2) * (y1 - ym)) / d
    uy = ((x1 * x1 + y1 * y1) * (x2 - xm) + (xm * xm + ym * ym) * (x1 - x2) + (x2 * x2 + y2 * y2) * (xm - x1)) / d
    r = math.hypot(x1 - ux, y1 - uy)
    a1 = math.atan2(y1 - uy, x1 - ux)
    am = math.atan2(ym - uy, xm - ux)
    a2 = math.atan2(y2 - uy, x2 - ux)

    def norm(ang):
        while ang < 0:
            ang += 2.0 * math.pi
        while ang >= 2.0 * math.pi:
            ang -= 2.0 * math.pi
        return ang

    ccw_12 = norm(a2 - a1)
    ccw_1m = norm(am - a1)
    theta = ccw_12 if ccw_1m <= ccw_12 else (2.0 * math.pi - ccw_12)
    return r * theta


def octilinear_baseline(dx: float, dy: float) -> float:
    a, b = abs(dx), abs(dy)
    return max(a, b) + (math.sqrt(2.0) - 1.0) * min(a, b)


def pt_rect_dist(px: float, py: float, rx: float, ry: float, rw: float, rh: float) -> float:
    dx = max(0.0, abs(px - rx) - 0.5 * rw)
    dy = max(0.0, abs(py - ry) - 0.5 * rh)
    return math.hypot(dx, dy)


def seg_rect_dist(x1: float, y1: float, x2: float, y2: float, rx: float, ry: float, rw: float, rh: float) -> float:
    """Exact minimum Euclidean distance from segment (x1,y1)-(x2,y2) to axis-aligned rectangle centered at (rx,ry)."""
    xlo, xhi = rx - 0.5 * rw, rx + 0.5 * rw
    ylo, yhi = ry - 0.5 * rh, ry + 0.5 * rh
    # If either endpoint is inside or segment crosses any of the 4 rectangle edges -> distance 0
    if (xlo <= x1 <= xhi and ylo <= y1 <= yhi) or (xlo <= x2 <= xhi and ylo <= y2 <= yhi):
        return 0.0
    edges = (
        (xlo, ylo, xhi, ylo),
        (xhi, ylo, xhi, yhi),
        (xhi, yhi, xlo, yhi),
        (xlo, yhi, xlo, ylo),
    )
    return min(seg_seg_dist(x1, y1, x2, y2, ex1, ey1, ex2, ey2) for ex1, ey1, ex2, ey2 in edges)


def load_kicad(path: str) -> dict:
    with open(path, encoding="utf-8", errors="ignore") as f:
        txt = f.read()
    nets = {}
    # Support quoted KiCad 6-9 (net 2 "Net-(D1-Pad1)") AND unquoted KiCad 5 (net 2 +3V3)
    for m in re.finditer(r'\(net\s+(\d+)\s+(?:"([^"]*)"|([^\s\)]+))\)', txt):
        nid = int(m.group(1))
        name = (m.group(2) if m.group(2) is not None else m.group(3)).strip()
        if nid not in nets or (not nets[nid] and name):
            nets[nid] = name

    def resolve_net(tok):
        tok = tok.strip().strip('"')
        if tok.isdigit() and int(tok) in nets:
            return nets[int(tok)]
        return tok

    segments = []
    for idx, m in enumerate(
        re.finditer(
            r'\(segment\s+(?:locked\s+)?\(start\s+([-\d.]+)\s+([-\d.]+)\)\s+\(end\s+([-\d.]+)\s+([-\d.]+)\)\s+\(width\s+([-\d.]+)\)\s+\(layer\s+"?([^"\)\s]+)"?\)\s+\(net\s+("[^"]*"|\d+)\)',
            txt,
        )
    ):
        segments.append(
            {
                "id": f"seg_{idx}",
                "net": resolve_net(m.group(7)),
                "layer": m.group(6),
                "x1": float(m.group(1)),
                "y1": float(m.group(2)),
                "x2": float(m.group(3)),
                "y2": float(m.group(4)),
                "width": float(m.group(5)),
            }
        )

    arcs = []
    for idx, m in enumerate(
        re.finditer(
            r'\(arc\s+(?:locked\s+)?\(start\s+([-\d.]+)\s+([-\d.]+)\)\s+\(mid\s+([-\d.]+)\s+([-\d.]+)\)\s+\(end\s+([-\d.]+)\s+([-\d.]+)\)\s+\(width\s+([-\d.]+)\)\s+\(layer\s+"?([^"\)\s]+)"?\)\s+\(net\s+("[^"]*"|\d+)\)',
            txt,
        )
    ):
        x1, y1, xm, ym, x2, y2 = (float(m.group(i)) for i in range(1, 7))
        arcs.append(
            {
                "id": f"arc_{idx}",
                "net": resolve_net(m.group(9)),
                "layer": m.group(8),
                "x1": x1, "y1": y1, "xm": xm, "ym": ym, "x2": x2, "y2": y2,
                "width": float(m.group(7)),
                "length": arc_length_3pt(x1, y1, xm, ym, x2, y2),
            }
        )

    def extract_sexpr_block(src: str, start_idx: int) -> str:
        depth = 0
        for j in range(start_idx, len(src)):
            ch = src[j]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return src[start_idx:j + 1]
        return src[start_idx:start_idx + 600]

    vias = []
    for idx, m in enumerate(re.finditer(r'\(via\s+', txt)):
        vblk = extract_sexpr_block(txt, m.start())
        mat = re.search(r'\(at\s+([-\d.]+)\s+([-\d.]+)\)', vblk)
        msz = re.search(r'\(size\s+([-\d.]+)\)', vblk)
        mnet = re.search(r'\(net\s+("[^"]*"|\d+)\)', vblk)
        if not (mat and msz and mnet):
            continue
        mdr = re.search(r'\(drill\s+([-\d.]+)\)', vblk)
        vias.append(
            {
                "id": f"via_{idx}",
                "net": resolve_net(mnet.group(1)),
                "x": float(mat.group(1)),
                "y": float(mat.group(2)),
                "diameter": float(msz.group(1)),
                "hole": float(mdr.group(1)) if mdr else 0.3,
            }
        )

    pads = []
    components = []
    fp_starts = [m.start() for m in re.finditer(r'\((?:footprint|module)\s+', txt)]
    for i, st in enumerate(fp_starts):
        en = fp_starts[i + 1] if i + 1 < len(fp_starts) else len(txt)
        blk = txt[st:en]
        m_fp = re.match(r'\((?:footprint|module)\s+"?([^"\s\)]+)"?', blk)
        fp_name = m_fp.group(1) if m_fp else ""
        m_at = re.search(r'\(at\s+([-\d.]+)\s+([-\d.]+)(?:\s+([-\d.]+))?\)', blk[:600])
        if not m_at:
            continue
        fx, fy, frot = float(m_at.group(1)), float(m_at.group(2)), float(m_at.group(3) or 0.0)
        rad = math.radians(-frot)
        ca, sa = math.cos(rad), math.sin(rad)
        m_ly = re.search(r'\(layer\s+"?([^"\s\)]+)"?\)', blk[:600])
        side = "BOT" if (m_ly and _canon_outer_side(m_ly.group(1)) == "BOT") else "TOP"
        m_ref = re.search(r'\((?:fp_text\s+reference|property\s+"Reference")\s+"?([^"\s\)]+)"?', blk[:2000])
        m_val = re.search(r'\((?:fp_text\s+value|property\s+"Value")\s+"([^"]*)"', blk[:2500])
        ref = m_ref.group(1) if m_ref else "?"
        val = m_val.group(1) if m_val else ""
        comp_pads = []
        for pm in re.finditer(
            r'\(pad\s+"?([^"\s\)]*)"?\s+(?:locked\s+)?(smd|thru_hole|np_thru_hole|connect)\s+\w+\s+(?:locked\s+)?\(at\s+([-\d.]+)\s+([-\d.]+)(?:\s+([-\d.]+))?\)\s+\(size\s+([-\d.]+)\s+([-\d.]+)\)',
            blk,
        ):
            pnum, ptype = pm.group(1), pm.group(2)
            px, py = float(pm.group(3)), float(pm.group(4))
            pw, ph = float(pm.group(6)), float(pm.group(7))
            wx = fx + px * ca - py * sa
            wy = fy + px * sa + py * ca
            sub = extract_sexpr_block(blk, pm.start())
            mn = re.search(r'\(net\s+(\d+)\s+(?:"([^"]*)"|([^\s\)]+))\)', sub)
            if mn:
                nname = (mn.group(2) if mn.group(2) is not None else mn.group(3)).strip()
            else:
                mn2 = re.search(r'\(net\s+"([^"]*)"\)', sub)
                nname = mn2.group(1).strip() if mn2 else ""
            ml = re.search(r'\(layers\s+([^\)]+)\)', sub)
            ly_txt = ml.group(1) if ml else ""
            layer = "ALL" if ("*.Cu" in ly_txt or ptype == "thru_hole") else ("B.Cu" if ("B.Cu" in ly_txt or "Bottom" in ly_txt) and ("F.Cu" not in ly_txt and "Top" not in ly_txt) else "F.Cu")
            prec = {
                "ref": ref, "pad": pnum, "net": nname, "layer": layer,
                "type": "SMD" if ptype == "smd" else "THT",
                "x": wx, "y": wy, "w": pw, "h": ph,
            }
            pads.append(prec)
            comp_pads.append(prec)
        if comp_pads:
            bx0 = min(p["x"] - 0.5 * p["w"] for p in comp_pads)
            by0 = min(p["y"] - 0.5 * p["h"] for p in comp_pads)
            bx1 = max(p["x"] + 0.5 * p["w"] for p in comp_pads)
            by1 = max(p["y"] + 0.5 * p["h"] for p in comp_pads)
            components.append({
                "ref": ref, "value": val, "fp": fp_name, "side": side,
                "x": 0.5 * (bx0 + bx1), "y": 0.5 * (by0 + by1),
                "bbox": (bx0, by0, bx1, by1), "area_mm2": max(0.25, (bx1 - bx0) * (by1 - by0)),
                "pads": comp_pads,
            })

    zones = []
    # Full KiCad 5-10 zone polygon extraction (skipping keepouts and tiny KiCad 10 teardrop zones)
    for m in re.finditer(r'\(zone\s+\(', txt):
        zblk = extract_sexpr_block(txt, m.start())
        zhdr = zblk[:600]
        if "(keepout" in zhdr or "(teardrop" in zhdr:
            continue
        mn = re.search(r'\(net_name\s+"([^"]*)"\)', zhdr)
        if not mn:
            mn = re.search(r'\(net_name\s+([^\s\)]+)\)', zhdr)
        if not mn:
            mn = re.search(r'\(net\s+"([^"]*)"\)', zhdr)
        znet = mn.group(1).strip() if mn else ""
        zlayers = []
        ml = re.search(r'\(layer\s+"?([^"\)\s]+)"?\)', zhdr)
        if ml:
            zlayers = [ml.group(1)]
        else:
            mls = re.search(r'\(layers\s+([^\)]+)\)', zhdr)
            if mls:
                zlayers = re.findall(r'"?([A-Za-z0-9_.*]+)"?', mls.group(1))
        pts = []
        bbox = None
        area_mm2 = 0.0
        pm = re.search(r'\(polygon\s+', zblk)
        if pm:
            pblk = extract_sexpr_block(zblk, pm.start())
            pts = [(float(a), float(b)) for a, b in re.findall(r'\(xy\s+([-\d.]+)\s+([-\d.]+)\)', pblk)]
            if len(pts) >= 3:
                area_mm2 = _poly_area_mm2(pts)
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                bbox = (min(xs), min(ys), max(xs), max(ys))
        for ly in zlayers:
            if ly == "*.Cu":
                for sub_ly in ("F.Cu", "B.Cu"):
                    zones.append({"layer": sub_ly, "net": znet, "points": pts, "bbox": bbox, "area_mm2": area_mm2})
            else:
                zones.append({"layer": ly, "net": znet, "points": pts, "bbox": bbox, "area_mm2": area_mm2})

    return {
        "format": "kicad_pcb",
        "source_path": path,
        "sha256": sha256_file(path),
        "segments": segments,
        "arcs": arcs,
        "vias": vias,
        "pads": pads,
        "components": components,
        "zones": zones,
    }


def load_board_json(path: str) -> dict:
    bj = json.load(open(path, encoding="utf-8"))
    ly_map = {}
    for ly in bj.get("layers", []):
        if isinstance(ly, dict) and "id" in ly:
            ly_map[ly["id"]] = ly.get("name", f"L{ly['id']}")
    default_ly = {1: "Top Layer", 2: "Bottom Layer", 15: "Inner1", 16: "Inner2"}

    def lname(lid):
        return ly_map.get(lid, default_ly.get(lid, f"L{lid}"))

    segments = []
    for ln in bj.get("lines", []):
        segments.append(
            {
                "id": str(ln.get("id", "")),
                "net": str(ln.get("net", "")),
                "layer": lname(ln.get("layer_id", 1)),
                "x1": float(ln["start_mm"][0]),
                "y1": float(ln["start_mm"][1]),
                "x2": float(ln["end_mm"][0]),
                "y2": float(ln["end_mm"][1]),
                "width": float(ln.get("width_mm", 0.2)),
            }
        )
    vias = []
    for v in bj.get("vias", []):
        vias.append(
            {
                "id": str(v.get("id", "")),
                "net": str(v.get("net", "")),
                "x": float(v["x_mm"]),
                "y": float(v["y_mm"]),
                "diameter": float(v.get("diameter_mm", 0.6)),
                "hole": float(v.get("hole_mm", 0.3)),
            }
        )
    pads = []
    for p in bj.get("pads", []):
        ptype = str(p.get("pad_type", "SMD")).upper()
        layer = "ALL" if ptype != "SMD" else lname(p.get("layer_id", 1))
        pw, ph = float(p.get("width_mm", 0.8)), float(p.get("height_mm", 0.8))
        ang = int(round(float(p.get("angle_deg", 0.0)))) % 180
        if 45 < ang < 135:
            pw, ph = ph, pw
        pads.append(
            {
                "ref": str(p.get("designator", "?")),
                "pad": str(p.get("pad_num", "")),
                "net": str(p.get("net", "")),
                "layer": layer,
                "type": "SMD" if ptype == "SMD" else "THT",
                "x": float(p["x_mm"]),
                "y": float(p["y_mm"]),
                "w": pw,
                "h": ph,
            }
        )
    zones = []
    for pr in bj.get("pours", []):
        zones.append({"layer": lname(pr.get("layer_id", 1)), "net": str(pr.get("net", ""))})
    return {
        "format": "easyeda_board_json",
        "source_path": path,
        "sha256": sha256_file(path),
        "segments": segments,
        "arcs": [],
        "vias": vias,
        "pads": pads,
        "zones": zones,
    }


def _parse_epcb_lines(raw_lines: list, source_path: str, sha: str) -> dict:
    # Replay EasyEDA Pro journal records keeping highest ticket (tie-break smallest client)
    records = {}
    deleted = set()
    layer_names = {1: "Top Layer", 2: "Bottom Layer", 15: "Inner1", 16: "Inner2", 17: "Inner3", 18: "Inner4"}
    for line in raw_lines:
        if not line.startswith("["):
            continue
        try:
            rec = json.loads(line)
        except Exception:
            continue
        if not rec:
            continue
        rtype = rec[0]
        if rtype == "DELETE" and len(rec) >= 2:
            deleted.add(str(rec[1]))
            continue
        if rtype == "LAYER" and len(rec) >= 4:
            try:
                layer_names[int(rec[1])] = str(rec[3])
            except Exception:
                pass
            continue
        if rtype in ("LINE", "VIA", "PAD", "POUR", "ARC") and len(rec) >= 3:
            eid = str(rec[1])
            records[eid] = rec

    segments = []
    vias = []
    pads = []
    zones = []
    for eid, rec in records.items():
        if eid in deleted:
            continue
        t = rec[0]
        if t == "LINE" and len(rec) >= 10:
            # ["LINE", id, 0, net, layerId, x1, y1, x2, y2, width, ...] (units: mil)
            try:
                segments.append(
                    {
                        "id": eid,
                        "net": str(rec[3] or ""),
                        "layer": layer_names.get(int(rec[4]), f"L{rec[4]}"),
                        "x1": float(rec[5]) * MIL_TO_MM,
                        "y1": float(rec[6]) * MIL_TO_MM,
                        "x2": float(rec[7]) * MIL_TO_MM,
                        "y2": float(rec[8]) * MIL_TO_MM,
                        "width": float(rec[9]) * MIL_TO_MM,
                    }
                )
            except Exception:
                pass
        elif t == "VIA" and len(rec) >= 9:
            try:
                vias.append(
                    {
                        "id": eid,
                        "net": str(rec[3] or ""),
                        "x": float(rec[5]) * MIL_TO_MM,
                        "y": float(rec[6]) * MIL_TO_MM,
                        "hole": float(rec[7]) * MIL_TO_MM,
                        "diameter": float(rec[8]) * MIL_TO_MM,
                    }
                )
            except Exception:
                pass
        elif t == "POUR" and len(rec) >= 5:
            zones.append({"layer": layer_names.get(int(rec[4]), f"L{rec[4]}"), "net": str(rec[3] or "")})

    return {
        "format": "easyeda_epcb",
        "source_path": source_path,
        "sha256": sha,
        "segments": segments,
        "arcs": [],
        "vias": vias,
        "pads": pads,
        "zones": zones,
    }


def _pt_in_poly_or_bbox(px: float, py: float, pts: list, bbox: tuple | None) -> bool:
    """Return True if (px, py) lies inside polygon `pts` (ray-casting) or axis-aligned `bbox`=(x0,y0,x1,y1)."""
    if bbox is not None:
        if px < bbox[0] - 1e-6 or px > bbox[2] + 1e-6 or py < bbox[1] - 1e-6 or py > bbox[3] + 1e-6:
            return False
    if pts and len(pts) >= 3:
        inside = False
        n = len(pts)
        j = n - 1
        for i in range(n):
            xi, yi = pts[i]
            xj, yj = pts[j]
            if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / ((yj - yi) or 1e-12) + xi):
                inside = not inside
            j = i
        return inside
    return bbox is not None


def _epru_extract_poly_pts_and_bbox(path_tokens: list) -> tuple:
    """Extract polygon vertex list [(x_mm, y_mm), ...] and bbox (minx, miny, maxx, maxy) from EasyEDA POLY/POUR/REGION path."""
    if not path_tokens:
        return [], None
    toks = path_tokens[0] if isinstance(path_tokens[0], list) else path_tokens
    if len(toks) >= 5 and toks[0] == "R" and all(isinstance(v, (int, float)) for v in toks[1:5]):
        x0 = float(toks[1]) * MIL_TO_MM
        y0 = float(toks[2]) * MIL_TO_MM
        w = float(toks[3]) * MIL_TO_MM
        h = float(toks[4]) * MIL_TO_MM
        rot = float(toks[5]) if len(toks) >= 6 and isinstance(toks[5], (int, float)) else 0.0
        rad = math.radians(rot)
        ca, sa = math.cos(rad), math.sin(rad)
        pts = []
        for lx, ly in ((0.0, 0.0), (w, 0.0), (w, -h), (0.0, -h)):
            pts.append((x0 + lx * ca - ly * sa, y0 + lx * sa + ly * ca))
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return pts, (min(xs), min(ys), max(xs), max(ys))
    pts = []
    i = 0
    n = len(toks)
    while i < n:
        t = toks[i]
        if isinstance(t, (int, float)) and i + 1 < n and isinstance(toks[i + 1], (int, float)):
            pts.append((float(t) * MIL_TO_MM, float(toks[i + 1]) * MIL_TO_MM))
            i += 2
        elif t == "ARC" and i + 3 < n:
            if isinstance(toks[i + 2], (int, float)) and isinstance(toks[i + 3], (int, float)):
                pts.append((float(toks[i + 2]) * MIL_TO_MM, float(toks[i + 3]) * MIL_TO_MM))
            i += 4
        else:
            i += 1
    if not pts:
        return [], None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return pts, (min(xs), min(ys), max(xs), max(ys))


def _parse_epru_lines(raw_lines: list, source_path: str, sha: str) -> dict:
    """Parse modern EasyEDA Pro v4 .epru (`HEADER||BODY|`) records into canonical board dict."""
    docs = []
    cur_doc = None
    for line in raw_lines:
        if "||" not in line:
            continue
        h_str, rest = line.split("||", 1)
        b_str = rest[:-1] if rest.endswith("|") else rest
        try:
            hdr = json.loads(h_str)
            body = json.loads(b_str) if b_str else {}
        except Exception:
            continue
        if hdr.get("type") == "DOCHEAD":
            cur_doc = {"head": body, "records": []}
            docs.append(cur_doc)
        elif cur_doc is not None:
            cur_doc["records"].append((hdr, body))

    pcb_docs = [d for d in docs if d["head"].get("docType") == "PCB"]
    if not pcb_docs:
        raise ValueError("No PCB document inside .epru stream")
    pcb = pcb_docs[0]
    fp_map = {
        str(d["head"].get("uuid", "")): d
        for d in docs
        if d["head"].get("docType") == "FOOTPRINT" and d["head"].get("uuid")
    }
    fp_titles = {}
    for uid, fdoc in fp_map.items():
        for fh, fb in fdoc["records"]:
            if fh.get("type") == "META" and fb.get("title"):
                fp_titles[uid] = str(fb.get("title"))
                break

    comp_attr_map = {}
    pad_net_map = {}
    layer_names = {1: "Top Layer", 2: "Bottom Layer", 15: "Inner1", 16: "Inner2", 17: "Inner3", 18: "Inner4"}
    for hdr, body in pcb["records"]:
        rt = hdr.get("type")
        if rt == "ATTR":
            pid, key = body.get("parentId"), body.get("key")
            if pid and key:
                comp_attr_map.setdefault(str(pid), {})[str(key)] = body.get("value")
        elif rt == "PAD_NET":
            try:
                arr = json.loads(hdr.get("id", ""))
                if isinstance(arr, list) and len(arr) >= 3:
                    pad_net_map[(str(arr[1]), str(arr[2]))] = str(body.get("padNet", "") or "")
            except Exception:
                pass
        elif rt == "LAYER":
            lid = body.get("layerId")
            if lid is None:
                try:
                    arr = json.loads(hdr.get("id", ""))
                    if isinstance(arr, list) and len(arr) >= 2:
                        lid = int(arr[1])
                except Exception:
                    lid = None
            if lid is not None and body.get("layerName"):
                layer_names[int(lid)] = str(body.get("layerName"))

    segments = []
    vias = []
    pads = []
    components = []
    zones = []
    regions = []

    for hdr, body in pcb["records"]:
        rt = hdr.get("type")
        if rt == "LINE":
            lid = int(body.get("layerId", 0))
            if lid not in (1, 2, 15, 16, 17, 18, 19, 20):
                continue
            sx, sy = float(body.get("startX", 0.0)) * MIL_TO_MM, float(body.get("startY", 0.0)) * MIL_TO_MM
            ex, ey = float(body.get("endX", 0.0)) * MIL_TO_MM, float(body.get("endY", 0.0)) * MIL_TO_MM
            if math.hypot(ex - sx, ey - sy) < 1e-6:
                continue
            segments.append({
                "id": str(hdr.get("id", "")),
                "net": str(body.get("netName", "") or ""),
                "layer": layer_names.get(lid, f"L{lid}"),
                "x1": sx, "y1": sy, "x2": ex, "y2": ey,
                "width": float(body.get("width", 0.0)) * MIL_TO_MM,
            })
        elif rt == "VIA":
            vias.append({
                "id": str(hdr.get("id", "")),
                "net": str(body.get("netName", "") or ""),
                "x": float(body.get("centerX", 0.0)) * MIL_TO_MM,
                "y": float(body.get("centerY", 0.0)) * MIL_TO_MM,
                "hole": float(body.get("holeDiameter", 0.0)) * MIL_TO_MM,
                "diameter": float(body.get("viaDiameter", 0.0)) * MIL_TO_MM,
            })
        elif rt in ("POUR", "FILL"):
            lid = int(body.get("layerId", 0))
            pts, bbox = _epru_extract_poly_pts_and_bbox(body.get("path", []) if isinstance(body.get("path"), list) else [])
            zones.append({
                "layer": layer_names.get(lid, f"L{lid}"),
                "layer_id": lid,
                "net": str(body.get("netName", "") or ""),
                "points": pts,
                "bbox": bbox,
                "area_mm2": _poly_area_mm2(pts),
                "kind": rt,
            })
        elif rt == "REGION":
            lid = int(body.get("layerId", 0))
            pts, bbox = _epru_extract_poly_pts_and_bbox(body.get("path", []) if isinstance(body.get("path"), list) else [])
            regions.append({
                "layer": layer_names.get(lid, f"L{lid}"),
                "layer_id": lid,
                "region_type": str(body.get("regionType", "") or ""),
                "prohibit_types": list(body.get("prohibitType") or []),
                "points": pts,
                "bbox": bbox,
            })
        elif rt == "COMPONENT":
            cid = str(hdr.get("id", ""))
            attrs = body.get("attrs", {}) if isinstance(body.get("attrs"), dict) else {}
            extra = comp_attr_map.get(cid, {})
            des = str(extra.get("Designator") or attrs.get("Designator", "") or "")
            cval = str(extra.get("Name") or attrs.get("Name") or extra.get("Value") or attrs.get("Value") or extra.get("Manufacturer Part") or attrs.get("Manufacturer Part") or "").strip()
            if not cval:
                dn = extra.get("DeviceName") or attrs.get("DeviceName") or ""
                if isinstance(dn, dict):
                    cval = str(dn.get("name", "") or "").strip()
                elif isinstance(dn, str) and dn.strip().startswith("{"):
                    try:
                        cval = str((json.loads(dn) or {}).get("name", "") or "").strip()
                    except Exception:
                        cval = ""
                elif isinstance(dn, str):
                    cval = dn.strip()
            fp_uuid = str(extra.get("Footprint") or attrs.get("Footprint") or "")
            fp_title = fp_titles.get(fp_uuid, fp_uuid)
            cx_mil, cy_mil = float(body.get("x", 0.0)), float(body.get("y", 0.0))
            cang = float(body.get("angle", 0.0))
            clayer = int(body.get("layerId") or 1)
            fp_doc = fp_map.get(fp_uuid)
            if not fp_doc:
                continue
            rad = math.radians(cang)
            ca, sa = math.cos(rad), math.sin(rad)
            comp_pads = []
            for fh, fb in fp_doc["records"]:
                if fh.get("type") != "PAD":
                    continue
                pnum = str(fb.get("num", ""))
                px_mil, py_mil = float(fb.get("centerX", 0.0)), float(fb.get("centerY", 0.0))
                if clayer == 2:
                    py_mil = -py_mil
                rx, ry = px_mil * ca - py_mil * sa, px_mil * sa + py_mil * ca
                gx, gy = (cx_mil + rx) * MIL_TO_MM, (cy_mil + ry) * MIL_TO_MM
                dp = fb.get("defaultPad") if isinstance(fb.get("defaultPad"), dict) else {}
                hole = fb.get("hole") if isinstance(fb.get("hole"), dict) else {}
                hw = float(hole.get("width", 0.0)) * MIL_TO_MM
                hh = float(hole.get("height", 0.0)) * MIL_TO_MM
                hmax = max(hw, hh)
                pw_raw = float(dp.get("width", 0.0)) * MIL_TO_MM
                ph_raw = float(dp.get("height", 0.0)) * MIL_TO_MM
                pad_ang = float(fb.get("padAngle", 0.0))
                eff_ang = (cang + (-pad_ang if clayer == 2 else pad_ang)) % 180.0
                if abs(eff_ang - 90.0) < 30.0:
                    pw, ph = ph_raw, pw_raw
                else:
                    pw, ph = pw_raw, ph_raw
                plid = int(fb.get("layerId", clayer))
                if plid in (1, 2):
                    plid = clayer
                prec = {
                    "ref": des,
                    "pad": pnum,
                    "net": pad_net_map.get((cid, pnum), str(fb.get("netName", "") or "")),
                    "layer": "ALL" if (plid == 12 or hmax > 0) else layer_names.get(plid, f"L{plid}"),
                    "type": "THT" if hmax > 0 else "SMD",
                    "x": gx, "y": gy, "w": pw, "h": ph, "hole": hmax,
                }
                pads.append(prec)
                comp_pads.append(prec)
            if comp_pads:
                bx0 = min(p["x"] - 0.5 * p["w"] for p in comp_pads)
                by0 = min(p["y"] - 0.5 * p["h"] for p in comp_pads)
                bx1 = max(p["x"] + 0.5 * p["w"] for p in comp_pads)
                by1 = max(p["y"] + 0.5 * p["h"] for p in comp_pads)
                components.append({
                    "ref": des, "value": cval, "fp": fp_title, "side": "BOT" if clayer == 2 else "TOP",
                    "x": 0.5 * (bx0 + bx1), "y": 0.5 * (by0 + by1),
                    "bbox": (bx0, by0, bx1, by1), "area_mm2": max(0.25, (bx1 - bx0) * (by1 - by0)),
                    "pads": comp_pads,
                })
        elif rt == "PAD":
            dp = body.get("defaultPad") if isinstance(body.get("defaultPad"), dict) else {}
            hole = body.get("hole") if isinstance(body.get("hole"), dict) else {}
            hmax = max(float(hole.get("width", 0.0)), float(hole.get("height", 0.0))) * MIL_TO_MM
            plid = int(body.get("layerId", 1))
            pads.append({
                "ref": "BOARD",
                "pad": str(body.get("num", hdr.get("id", ""))),
                "net": str(body.get("netName", "") or ""),
                "layer": "ALL" if (plid == 12 or hmax > 0) else layer_names.get(plid, f"L{plid}"),
                "type": "THT" if hmax > 0 else "SMD",
                "x": float(body.get("centerX", 0.0)) * MIL_TO_MM,
                "y": float(body.get("centerY", 0.0)) * MIL_TO_MM,
                "w": float(dp.get("width", 0.0)) * MIL_TO_MM,
                "h": float(dp.get("height", 0.0)) * MIL_TO_MM,
                "hole": hmax,
            })

    return {
        "format": "easyeda_epru",
        "source_path": source_path,
        "sha256": sha,
        "segments": segments,
        "arcs": [],
        "vias": vias,
        "pads": pads,
        "components": components,
        "zones": zones,
        "regions": regions,
    }


def load_board(path: str) -> dict:
    low = path.lower()
    if low.endswith(".kicad_pcb"):
        return load_kicad(path)
    if low.endswith(".json"):
        return load_board_json(path)
    if low.endswith(".epru"):
        with open(path, encoding="utf-8", errors="ignore") as fh:
            raw_lines = fh.read().splitlines()
        return _parse_epru_lines(raw_lines, path, sha256_file(path))
    if low.endswith((".epcb", ".epcb2")):
        with open(path, encoding="utf-8", errors="ignore") as fh:
            raw_lines = fh.read().splitlines()
        if any("||" in l for l in raw_lines[:20]):
            return _parse_epru_lines(raw_lines, path, sha256_file(path))
        return _parse_epcb_lines(raw_lines, path, sha256_file(path))
    if low.endswith((".epro2", ".zip")):
        sha = sha256_file(path)
        with zipfile.ZipFile(path) as zf:
            epru_cand = [n for n in zf.namelist() if n.lower().endswith(".epru")]
            if epru_cand:
                epru_cand.sort(key=lambda n: zf.getinfo(n).file_size, reverse=True)
                raw_lines = zf.read(epru_cand[0]).decode("utf-8", errors="ignore").splitlines()
                return _parse_epru_lines(raw_lines, path, sha)
            cand = [n for n in zf.namelist() if n.lower().endswith((".epcb", ".epcb2"))]
            if not cand:
                raise ValueError("No .epru/.epcb/.epcb2 entry inside archive")
            # Pick largest PCB file
            cand.sort(key=lambda n: zf.getinfo(n).file_size, reverse=True)
            raw_lines = zf.read(cand[0]).decode("utf-8", errors="ignore").splitlines()
            return _parse_epcb_lines(raw_lines, path, sha)
    raise ValueError(f"Unsupported board format: {path}")


def min_edge_clearance(seg: dict, all_segs: list, all_pads: list, all_vias: list) -> tuple:
    """Compute exact minimum edge-to-edge clearance (mm) to all foreign-net segments & pads/vias on same layer."""
    best = 1e9
    nearest_net = ""
    net = seg["net"]
    ly = seg["layer"]
    x1, y1, x2, y2, w = seg["x1"], seg["y1"], seg["x2"], seg["y2"], seg["width"]
    minx, maxx = min(x1, x2) - 5.0, max(x1, x2) + 5.0
    miny, maxy = min(y1, y2) - 5.0, max(y1, y2) + 5.0

    for other in all_segs:
        if other["layer"] != ly or other["net"] == net:
            continue
        if max(other["x1"], other["x2"]) < minx or min(other["x1"], other["x2"]) > maxx:
            continue
        if max(other["y1"], other["y2"]) < miny or min(other["y1"], other["y2"]) > maxy:
            continue
        d = seg_seg_dist(x1, y1, x2, y2, other["x1"], other["y1"], other["x2"], other["y2"]) - 0.5 * (w + other["width"])
        if d < best:
            best = d
            nearest_net = other["net"]

    for p in all_pads:
        if p["net"] == net:
            continue
        if p["layer"] != "ALL" and p["layer"] != ly:
            continue
        if not (minx <= p["x"] <= maxx and miny <= p["y"] <= maxy):
            continue
        d = seg_rect_dist(x1, y1, x2, y2, p["x"], p["y"], p["w"], p["h"]) - 0.5 * w
        if d < best:
            best = d
            nearest_net = f"PAD:{p['ref']}.{p['pad']}({p['net']})"

    for v in all_vias:
        if v["net"] == net:
            continue
        if not (minx <= v["x"] <= maxx and miny <= v["y"] <= maxy):
            continue
        d = pt_seg_dist(v["x"], v["y"], x1, y1, x2, y2) - 0.5 * w - 0.5 * v["diameter"]
        if d < best:
            best = d
            nearest_net = f"VIA({v['net']})"

    return (round(best, 5) if best < 1e8 else None, nearest_net)


def audit_power_copper(board: dict) -> dict:
    """
    Cross-EDA Module 2 Power Copper Polygon & Return-Path Auditor (PWR-POLY-001 / 002 / 003).
    Evaluates outer-layer copper polygons, switching-node compactness, regulator pin/tab feeding,
    local GND return-via clusters, unpoured skinny power trunks, and high-Z FB discipline.
    """
    segs = board.get("segments", [])
    vias = board.get("vias", [])
    zones = board.get("zones", [])
    comps = board.get("components", [])

    # Outer-layer copper polygons
    outer_polys = []
    for z in zones:
        side = _canon_outer_side(str(z.get("layer", "")))
        if not side:
            continue
        area = float(z.get("area_mm2", 0.0))
        if area <= 0.0 and z.get("points"):
            area = _poly_area_mm2(z["points"])
        if area >= 1.0:
            outer_polys.append({
                "side": side,
                "net": str(z.get("net", "") or ""),
                "area_mm2": area,
                "points": z.get("points", []),
                "bbox": z.get("bbox"),
            })

    pwr_polys = [z for z in outer_polys if z["net"] and _is_power_net_v5(z["net"]) != "GND"]
    pwr_poly_nets = {z["net"] for z in pwr_polys}
    pwr_poly_area = round(sum(z["area_mm2"] for z in pwr_polys), 1)

    def pad_poly_area(px: float, py: float, net: str, side: str) -> float:
        best = 0.0
        for z in outer_polys:
            if z["net"] != net or z["side"] != side:
                continue
            bb = z.get("bbox")
            if bb and not (bb[0] - 0.35 <= px <= bb[2] + 0.35 and bb[1] - 0.35 <= py <= bb[3] + 0.35):
                continue
            if _pt_in_poly_or_bbox(px, py, z["points"], bb) or any(math.hypot(px - qx, py - qy) <= 0.5 for qx, qy in z["points"]):
                best = max(best, z["area_mm2"])
        return best

    # Identify power inductors & true switching nets (exclude RF bias/attenuator switch control lines!)
    inductors = []
    for c in comps:
        ru = str(c.get("ref", "")).upper()
        if re.match(r'^L\d+', ru) and not ru.startswith("LED"):
            has_sw_name = any(re.search(r'(?:^|[_\-/\(])(SW|SW\d|LX|PH|VSW|SW_NODE|BUCK_SW)(?:$|[_\-/\)])', p["net"].upper()) for p in c["pads"] if p["net"])
            if c.get("area_mm2", 0.0) >= 8.0 or has_sw_name:
                inductors.append(c)

    sw_nets = set()
    for lc in inductors:
        for p in lc["pads"]:
            n = p["net"]
            if not n:
                continue
            nu = n.upper()
            if _is_power_net_v5(n) == "GND":
                continue
            if "ATTEN" in nu or "RF" in nu or "SHUNT" in nu:
                continue
            if re.search(r'(?:^|[_\-/\(])(SW|SW\d|LX|PH|VSW|SW_NODE|BUCK_SW|U\d+-SW|L\d+-PAD|D\d+-K)(?:$|[_\-/\)])', nu) or (lc.get("area_mm2", 0.0) >= 12.0 and _is_power_net_v5(n) not in ("POWER", "GND")):
                sw_nets.add(n)

    sw_items = []
    sw_skinny_list = []
    sw_oversize_list = []
    for sn in sorted(sw_nets):
        z_areas = [z["area_mm2"] for z in outer_polys if z["net"] == sn]
        tot_za = round(sum(z_areas), 1)
        segs_n = [s for s in segs if s["net"] == sn and _canon_outer_side(s["layer"])]
        max_w = round(max((s["width"] for s in segs_n), default=0.0), 3)
        if tot_za >= 1.5:
            mode = "POLYGON"
        elif max_w >= 0.80:
            mode = "WIDE_BAR"
        elif max_w >= 0.60:
            mode = "MED_TRK"
        else:
            mode = "SKINNY_TRK"
            sw_skinny_list.append({"net": sn, "max_w_mm": max_w})
        sw_items.append({"net": sn, "mode": mode, "poly_mm2": tot_za, "max_w_mm": max_w})

    # Identify integrated voltage regulators (Buck / Boost / LDO; exclude discrete MOSFET gate drivers & shunt amps)
    reg_kw = re.compile(
        r'(?:TPS5[0-9A-Z]|TPS6[0-9A-Z]|TPS7[0-9A-Z]|LM2\d|LM317|LM1117|LM50\d|LM514|LMR\d|MP1\d|MP2\d|MP4\d|'
        r'AMS1117|TLV1117|LD1117|78M0|7805|7812|LT8\d|LTC3\d|AP21\d|AP6\d|RT8\d|SY8\d|MT36|XL4\d|XL6\d|'
        r'XC62\d|ME62\d|MIC52\d|LDO|SOT-223|TO-252|TO-263|DPAK|D2PAK)',
        re.I,
    )
    non_reg_kw = re.compile(r'(?:TMP112|LM75|LM510|INA24|INA21|DRV8|UCC2|GATE|OPAMP|OPA\d|AD82)', re.I)
    tab_pkg_kw = re.compile(r'(?:SOT-223|TO-252|TO-263|DPAK|D2PAK|HSOP|SOIC-8-EP)', re.I)
    is_discrete_high_power = (len(pwr_polys) >= 10 and pwr_poly_area >= 1000.0)
    regs = []
    for c in comps:
        ru = str(c.get("ref", "")).upper()
        if not re.match(r'^U\d+', ru):
            continue
        comb = f"{c.get('value', '')} {c.get('fp', '')}"
        if non_reg_kw.search(comb):
            continue
        npads = len(c.get("pads", []))
        touches_sw = any(p["net"] in sw_nets for p in c["pads"])
        # On 10-20A discrete MOSFET MPPTs (huge copper busbars), SOIC-8 gate drivers touch SW_NODE only for HS boot sense
        if is_discrete_high_power and not reg_kw.search(comb):
            continue
        if (npads <= 16 and reg_kw.search(comb)) or (npads <= 12 and touches_sw):
            regs.append(c)

    gnd_vias = [v for v in vias if _is_power_net_v5(v["net"]) == "GND"]
    reg_reports = []
    bare_tab_regs = []
    low_gnd_via_bucks = []
    skinny_reg_list = []

    for rc in regs:
        side = rc.get("side", "TOP")
        touches_sw = any(p["net"] in sw_nets for p in rc["pads"])
        poly_pins = 0
        wide_pins = 0
        skinny_pins = 0
        tab_poly_mm2 = 0.0
        has_thermal_tab = bool(tab_pkg_kw.search(f"{rc.get('value', '')} {rc.get('fp', '')}"))
        largest_pad = max(rc["pads"], key=lambda p: p["w"] * p["h"])
        if largest_pad["w"] * largest_pad["h"] >= 4.0:
            has_thermal_tab = True

        for p in rc["pads"]:
            net = p["net"]
            if not net:
                continue
            cls = _is_power_net_v5(net)
            is_tab_pad = (p is largest_pad and p["w"] * p["h"] >= 4.0)
            if cls == "GND":
                if is_tab_pad:
                    tab_poly_mm2 = max(tab_poly_mm2, pad_poly_area(p["x"], p["y"], net, side))
                continue
            # Include anonymous intermediate output nets on thermal tabs (e.g. $4N182 on SOT-223 Pin 4)
            if cls != "POWER" and net not in sw_nets and not is_tab_pad:
                continue
            za = pad_poly_area(p["x"], p["y"], net, side)
            if za >= 1.5:
                poly_pins += 1
                if is_tab_pad or za > tab_poly_mm2:
                    tab_poly_mm2 = max(tab_poly_mm2, za)
            else:
                near_w = [
                    s["width"] for s in segs
                    if s["net"] == net and _canon_outer_side(s["layer"]) == side
                    and (
                        math.hypot(s["x1"] - p["x"], s["y1"] - p["y"]) <= max(p["w"], p["h"]) * 0.7 + 0.5
                        or math.hypot(s["x2"] - p["x"], s["y2"] - p["y"]) <= max(p["w"], p["h"]) * 0.7 + 0.5
                    )
                ]
                mw = max(near_w, default=0.0)
                if mw >= 0.70:
                    wide_pins += 1
                elif mw > 0.0:
                    skinny_pins += 1

        x0, y0, x1, y1 = rc["bbox"]
        near_gnd_vias = sum(1 for v in gnd_vias if (x0 - 3.5 <= v["x"] <= x1 + 3.5 and y0 - 3.5 <= v["y"] <= y1 + 3.5))
        rrec = {
            "ref": rc["ref"],
            "value": rc.get("value", ""),
            "fp": rc.get("fp", ""),
            "is_switcher": touches_sw,
            "has_thermal_tab": has_thermal_tab,
            "poly_pins": poly_pins,
            "wide_pins": wide_pins,
            "skinny_pins": skinny_pins,
            "tab_poly_mm2": round(tab_poly_mm2, 1),
            "gnd_vias_3p5mm": near_gnd_vias,
        }
        reg_reports.append(rrec)
        if has_thermal_tab and tab_poly_mm2 < 12.0 and near_gnd_vias < 4:
            bare_tab_regs.append(rrec)
        if touches_sw and near_gnd_vias < 4:
            low_gnd_via_bucks.append(rrec)
        if poly_pins == 0 and wide_pins == 0 and skinny_pins >= 2:
            skinny_reg_list.append(rrec)

    # Check integrated-IC Buck SW oversize (>100 mm2 on a single small-package switcher, excluding 10A+ discrete MOSFET MPPTs)
    has_small_switcher = any(r["is_switcher"] and len(next(c["pads"] for c in comps if c["ref"] == r["ref"])) <= 12 for r in reg_reports)
    if has_small_switcher and len(inductors) <= 2 and not is_discrete_high_power:
        for sw in sw_items:
            if sw["poly_mm2"] > 100.0:
                sw_oversize_list.append(sw)

    # Outer-layer unpoured skinny power trunks (segments >= 2.0 mm, width < 0.45 mm on non-REF power nets with ZERO outer polygon)
    outer_pwr_segs = [
        s for s in segs
        if _canon_outer_side(s["layer"]) and s["net"]
        and (_is_power_net_v5(s["net"]) == "POWER" or s["net"] in sw_nets)
        and "REF" not in s["net"].upper()
    ]
    tot_pwr_len = sum(math.hypot(s["x2"] - s["x1"], s["y2"] - s["y1"]) for s in outer_pwr_segs)
    unpoured_trunk_segs = [
        s for s in outer_pwr_segs
        if s["net"] not in pwr_poly_nets and math.hypot(s["x2"] - s["x1"], s["y2"] - s["y1"]) >= 2.0
    ]
    unpoured_trunk_len = sum(math.hypot(s["x2"] - s["x1"], s["y2"] - s["y1"]) for s in unpoured_trunk_segs)
    unpoured_skinny_len = sum(
        math.hypot(s["x2"] - s["x1"], s["y2"] - s["y1"])
        for s in unpoured_trunk_segs if s["width"] < 0.45
    )
    unpoured_skinny_pct = round(100.0 * unpoured_skinny_len / tot_pwr_len, 1) if tot_pwr_len > 0 else 0.0
    pwidths = sorted(s["width"] for s in outer_pwr_segs)
    pwr_w_med = round(pwidths[len(pwidths) // 2], 3) if pwidths else None

    # High-Z Feedback (FB) trace discipline (ADI AN-136 / MPS AN045): never pour polygon on FB & keep <=12 mm
    fb_issues = []
    fb_net_lens = collections.defaultdict(float)
    for s in segs:
        nu = (s["net"] or "").upper()
        if re.search(r'(?:^|[_\-/])(FB|VFB|FEEDBACK|BUCK_FB)(?:$|[_\-/0-9])', nu) or "U1-FB" in nu:
            fb_net_lens[s["net"]] += math.hypot(s["x2"] - s["x1"], s["y2"] - s["y1"])
    for fnet, flen in fb_net_lens.items():
        fb_poly = sum(z["area_mm2"] for z in outer_polys if z["net"] == fnet)
        if fb_poly >= 5.0:
            fb_issues.append({"net": fnet, "issue": "fb_polygon_antenna", "poly_mm2": round(fb_poly, 1)})
        if flen > 12.0:
            fb_issues.append({"net": fnet, "issue": "fb_trace_too_long", "len_mm": round(flen, 2)})

    # Positive 0-100 Power Copper Score & Findings (calibrated across 12 commercial power boards)
    findings = []
    score = 100.0
    has_power_stage = bool(regs or sw_nets or outer_pwr_segs)

    if has_power_stage:
        # PWR-POLY-001: Switching node & regulator polygon-first discipline
        if sw_skinny_list:
            score -= min(22.0, 14.0 * len(sw_skinny_list))
            findings.append({
                "severity": "P1", "rule_id": "PWR-POLY-001",
                "message": f"{len(sw_skinny_list)} switching node(s) routed with skinny track (<0.60 mm) instead of compact copper polygon or >=0.80 mm bar: {sw_skinny_list[:4]}",
            })
        if sw_oversize_list:
            score -= 8.0
            findings.append({
                "severity": "P2", "rule_id": "PWR-POLY-001",
                "message": f"Integrated Buck SW polygon exceeds 100 mm2 E-field antenna limit: {sw_oversize_list[:3]}",
            })
        if skinny_reg_list:
            score -= min(20.0, 12.0 * len(skinny_reg_list))
            findings.append({
                "severity": "P1", "rule_id": "PWR-POLY-001",
                "message": f"{len(skinny_reg_list)} regulator IC(s) fed exclusively by skinny traces (<0.50 mm) with ZERO outer power polygons: {[(r['ref'], r['value']) for r in skinny_reg_list[:4]]}",
            })
        if len(pwr_polys) == 0 and regs and unpoured_skinny_pct >= 50.0:
            score -= 16.0
            findings.append({
                "severity": "P1", "rule_id": "PWR-POLY-001",
                "message": f"Zero outer-layer power copper polygons on a regulator board and {unpoured_skinny_pct}% of power trunk length is <0.45 mm (median={pwr_w_med} mm) — sculpt VIN/VOUT/LDO copper islands!",
            })
        elif unpoured_skinny_pct >= 30.0 and tot_pwr_len >= 40.0:
            score -= 12.0 if unpoured_skinny_pct >= 50.0 else 10.0
            findings.append({
                "severity": "P1" if unpoured_skinny_pct >= 50.0 else "P2", "rule_id": "PWR-POLY-001",
                "message": f"{unpoured_skinny_pct}% of outer power rail length is long (>=2 mm) unpoured skinny tracks (<0.45 mm; median={pwr_w_med} mm; commercial <=25%) — replace VIN/VOUT trunks with polygons or >=0.6-1.0 mm bars.",
            })

        # PWR-POLY-002: Power-package thermal tab copper heat-spreader
        if bare_tab_regs:
            score -= min(18.0, 12.0 * len(bare_tab_regs))
            findings.append({
                "severity": "P1", "rule_id": "PWR-POLY-002",
                "message": f"{len(bare_tab_regs)} thermal-tab regulator(s) (SOT-223/TO-252/EP) lack a >=12 mm2 copper island or >=4 thermal vias: {[(r['ref'], r['tab_poly_mm2'], r['gnd_vias_3p5mm']) for r in bare_tab_regs[:4]]}",
            })

        # PWR-POLY-003: Switcher local GND return-via stitching & high-Z FB discipline
        for br in low_gnd_via_bucks:
            if br["gnd_vias_3p5mm"] < 2:
                score -= 10.0
                findings.append({
                    "severity": "P1", "rule_id": "PWR-POLY-003",
                    "message": f"Switcher {br['ref']} ({br['value']}) has only {br['gnd_vias_3p5mm']} GND return via(s) within 3.5 mm (commercial target >=4-12 vias).",
                })
            else:
                score -= 4.0
                findings.append({
                    "severity": "P2", "rule_id": "PWR-POLY-003",
                    "message": f"Switcher {br['ref']} ({br['value']}) has {br['gnd_vias_3p5mm']} GND return vias within 3.5 mm (recommended >=4-8 stitched vias).",
                })
        for fi in fb_issues:
            score -= 6.0
            findings.append({
                "severity": "P2", "rule_id": "PWR-POLY-003",
                "message": f"High-Z feedback net '{fi['net']}' violation ({fi['issue']}: {fi}) — keep FB divider at IC pin with thin <=12 mm trace (ADI AN-136 / MPS AN045).",
            })

    score = max(0, min(100, round(score)))
    grade = "A+" if score >= 95 else ("A" if score >= 88 else ("B" if score >= 78 else ("C" if score >= 65 else "D")))
    p1_cnt = sum(1 for f in findings if f["severity"] == "P1")

    return {
        "outer_power_polygons": len(pwr_polys),
        "outer_power_polygon_mm2": pwr_poly_area,
        "outer_power_polygon_nets": len(pwr_poly_nets),
        "switching_nodes": len(sw_items),
        "sw_polygon_or_wide": sum(1 for s in sw_items if s["mode"] in ("POLYGON", "WIDE_BAR")),
        "sw_skinny": len(sw_skinny_list),
        "regulators_detected": len(reg_reports),
        "skinny_only_regulators": len(skinny_reg_list),
        "bare_thermal_tab_regulators": len(bare_tab_regs),
        "low_gnd_via_switchers": len(low_gnd_via_bucks),
        "pwr_track_median_mm": pwr_w_med,
        "unpoured_skinny_pwr_trunk_pct": unpoured_skinny_pct,
        "fb_issues": len(fb_issues),
        "score": score,
        "grade": grade,
        "p1_count": p1_cnt,
        "findings": findings,
        "sw_details": sw_items,
        "regulator_details": reg_reports,
    }


def _oct_mst_length(pts: list) -> float:
    n = len(pts)
    if n < 2:
        return 0.0
    in_t = [False] * n
    in_t[0] = True
    tot = 0.0
    for _ in range(n - 1):
        best = 1e18
        bj = -1
        for i in range(n):
            if not in_t[i]:
                continue
            for j in range(n):
                if in_t[j]:
                    continue
                d = octilinear_baseline(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1])
                if d < best:
                    best = d
                    bj = j
        if bj < 0:
            break
        in_t[bj] = True
        tot += best
    return tot


def audit_route_aesthetics(
    board: dict,
    frag_pct: float = 0.0,
    short_jogs_pct: float = 0.0,
    free90: int = 0,
    dangling: int = 0,
) -> dict:
    """
    Cross-EDA Module 3 Positive Routing Aesthetics & Topological Bus Quality Auditor (RT-TOPO-001..004).
    Measures multi-pad octilinear MST detour (P50/P90/%>1.5x), river-routing parallel bus cohesion,
    orthogonal A*-boxiness ratio, layer-hopping restraint, via-array alignment, and trace smoothness.
    """
    segs = board.get("segments", [])
    arcs = board.get("arcs", [])
    vias = board.get("vias", [])
    pads = board.get("pads", [])

    net_len = collections.defaultdict(float)
    net_pads = collections.defaultdict(list)
    net_vias = collections.defaultdict(list)
    by_layer_len = collections.defaultdict(float)

    for p in pads:
        if p.get("net"):
            net_pads[p["net"]].append((p["x"], p["y"]))
    for v in vias:
        if v.get("net"):
            net_vias[v["net"]].append(v)

    non_gnd_segs = []
    non_gnd_len = 0.0
    orth_len = 0.0
    buckets = collections.defaultdict(list)
    tot_long_outer_len = 0.0

    for sg in segs:
        L = math.hypot(sg["x2"] - sg["x1"], sg["y2"] - sg["y1"])
        by_layer_len[sg["layer"]] += L
        if sg.get("net"):
            net_len[sg["net"]] += L
            if _is_power_net_v5(sg["net"]) != "GND":
                non_gnd_segs.append(sg)
                non_gnd_len += L
                dx, dy = sg["x2"] - sg["x1"], sg["y2"] - sg["y1"]
                ang_abs = math.degrees(math.atan2(abs(dy), abs(dx)))
                if ang_abs <= 2.0 or ang_abs >= 88.0:
                    orth_len += L
                if _canon_outer_side(sg["layer"]) and L >= 2.0:
                    tot_long_outer_len += L
                    ang = math.degrees(math.atan2(dy, dx)) % 180.0
                    u = None
                    b = -1
                    if ang < 2.0 or ang > 178.0:
                        b, u = 0, (1.0, 0.0)
                    elif abs(ang - 90.0) < 2.0:
                        b, u = 90, (0.0, 1.0)
                    elif abs(ang - 45.0) < 2.0:
                        inv = 1.0 / math.sqrt(2.0)
                        b, u = 45, (inv, inv)
                    elif abs(ang - 135.0) < 2.0:
                        inv = 1.0 / math.sqrt(2.0)
                        b, u = 135, (-inv, inv)
                    if u is not None:
                        nv = (-u[1], u[0])
                        t1 = sg["x1"] * u[0] + sg["y1"] * u[1]
                        t2 = sg["x2"] * u[0] + sg["y2"] * u[1]
                        p_coord = sg["x1"] * nv[0] + sg["y1"] * nv[1]
                        buckets[(sg["layer"], b)].append((min(t1, t2), max(t1, t2), p_coord, sg["net"], L))

    for ar in arcs:
        by_layer_len[ar["layer"]] += ar["length"]
        if ar.get("net"):
            net_len[ar["net"]] += ar["length"]

    # 1. Multi-pad Octilinear MST Detour (2..24 pads, MST >= 3.0 mm) across SIGNAL + REF nets
    detours = []
    worst_detours = []
    vias_per_net_vals = []
    multi_via_nets = 0
    for net, rlen in net_len.items():
        cls = _is_power_net_v5(net)
        if cls in ("GND", "NC"):
            continue
        is_ref = "REF" in net.upper()
        if cls == "POWER" and not is_ref:
            continue
        uniq = []
        for px, py in net_pads.get(net, []):
            if not any(math.hypot(px - ux, py - uy) < 0.2 for ux, uy in uniq):
                uniq.append((px, py))
        nv = len(net_vias.get(net, []))
        if len(uniq) >= 2:
            vias_per_net_vals.append(nv)
            if nv >= 3:
                multi_via_nets += 1
        if 2 <= len(uniq) <= 24:
            mst = _oct_mst_length(uniq)
            if mst >= 3.0:
                ratio = rlen / mst
                detours.append(ratio)
                if ratio > 1.50:
                    worst_detours.append({
                        "net": net, "detour": round(ratio, 2),
                        "len_mm": round(rlen, 1), "mst_mm": round(mst, 1),
                        "vias": nv, "pads": len(uniq),
                    })

    detours.sort()
    worst_detours.sort(key=lambda d: -d["detour"])
    det_p50 = round(detours[len(detours) // 2], 3) if detours else 1.0
    det_p90 = round(detours[int(0.90 * (len(detours) - 1))], 3) if detours else 1.0
    det_gt150_pct = round(100.0 * sum(1 for d in detours if d > 1.50) / len(detours), 1) if detours else 0.0
    avg_vias_sig = round(sum(vias_per_net_vals) / len(vias_per_net_vals), 2) if vias_per_net_vals else 0.0
    multi_via_pct = round(100.0 * multi_via_nets / len(vias_per_net_vals), 1) if vias_per_net_vals else 0.0

    # 2. Parallel River-Routing Cohesion %
    parallel_len = 0.0
    for items in buckets.values():
        items.sort(key=lambda it: it[2])
        n_it = len(items)
        for i in range(n_it):
            t1i, t2i, pi, ni, li = items[i]
            matched = False
            for j in range(i + 1, n_it):
                dp = items[j][2] - pi
                if dp > 2.50:
                    break
                if dp >= 0.18 and items[j][3] != ni and (min(t2i, items[j][1]) - max(t1i, items[j][0])) >= 1.5:
                    matched = True
                    break
            if not matched:
                for j in range(i - 1, -1, -1):
                    dp = pi - items[j][2]
                    if dp > 2.50:
                        break
                    if dp >= 0.18 and items[j][3] != ni and (min(t2i, items[j][1]) - max(t1i, items[j][0])) >= 1.5:
                        matched = True
                        break
            if matched:
                parallel_len += li
    bus_parallel_pct = round(100.0 * parallel_len / tot_long_outer_len, 1) if tot_long_outer_len > 0 else 100.0

    # 3. Via Array Alignment %
    sig_vias = [v for v in vias if v.get("net") and _is_power_net_v5(v["net"]) != "GND"]
    aligned_sig = 0
    for i, vi in enumerate(sig_vias):
        for j, vj in enumerate(sig_vias):
            if i == j:
                continue
            d = math.hypot(vi["x"] - vj["x"], vi["y"] - vj["y"])
            if 0.35 <= d <= 6.0 and (abs(vi["x"] - vj["x"]) <= 0.15 or abs(vi["y"] - vj["y"]) <= 0.15):
                aligned_sig += 1
                break
    via_align_pct = round(100.0 * aligned_sig / len(sig_vias), 1) if sig_vias else 100.0

    # 4. Orthogonal Ratio (A* boxiness detector) & Smoothness
    orth_pct = round(100.0 * orth_len / non_gnd_len, 1) if non_gnd_len > 0 else 0.0
    segs_per_10mm = round(10.0 * len(non_gnd_segs) / non_gnd_len, 2) if non_gnd_len > 0 else 0.0
    tot_ly_len = sum(by_layer_len.values()) or 1.0
    primary_layer_pct = round(100.0 * max(by_layer_len.values(), default=0.0) / tot_ly_len, 1)
    is_complex_multilayer = (len(segs) >= 3000)

    # --- Positive 0-100 Routing Aesthetics Score (Calibrated against 12 Commercial Masters) ---
    findings = []
    score = 100.0
    if len(segs) >= 20:
        # RT-TOPO-001: Multi-pad Octilinear MST Detour Discipline (28 pts weight)
        p90_warn = 1.65 if is_complex_multilayer else 1.50
        p90_fail = 1.80 if is_complex_multilayer else 1.72
        if det_p90 > p90_fail or det_gt150_pct > 22.0:
            pen = 14.0 if det_p90 > p90_fail else 0.0
            if det_gt150_pct > 22.0:
                pen += 8.0
            score -= min(24.0, pen)
            findings.append({
                "severity": "P1", "rule_id": "RT-TOPO-001",
                "message": f"Excessive trace detours (P90={det_p90}x MST, {det_gt150_pct}% of nets >1.5x; commercial peers 1.11-1.46x / <=10%): worst={[(w['net'], w['detour']) for w in worst_detours[:4]]}",
            })
        elif det_p90 > p90_warn or det_gt150_pct > 14.0:
            score -= 7.0
            findings.append({
                "severity": "P2", "rule_id": "RT-TOPO-001",
                "message": f"Elevated trace detours (P90={det_p90}x MST, {det_gt150_pct}% >1.5x): worst={[(w['net'], w['detour']) for w in worst_detours[:3]]}",
            })

        # RT-TOPO-002: Parallel River Cohesion & Anti-A* Boxiness (24 pts weight)
        if tot_long_outer_len >= 60.0 and bus_parallel_pct < 48.0:
            score -= 12.0
            findings.append({
                "severity": "P1", "rule_id": "RT-TOPO-002",
                "message": f"Low parallel river-routing cohesion ({bus_parallel_pct}% vs commercial 51-96%) — bundle related signals into shared parallel corridors using bus_corridor_planner.py!",
            })
        if non_gnd_len >= 100.0 and orth_pct > 80.0:
            score -= 10.0
            findings.append({
                "severity": "P1", "rule_id": "RT-TOPO-002",
                "message": f"Boxy A*-style Manhattan routing ({orth_pct}% orthogonal vs ALL 12 commercial masters at 56-72%) — use purposeful 45 deg diagonal river transitions instead of boxy staircases!",
            })
        elif non_gnd_len >= 100.0 and orth_pct > 75.0:
            score -= 4.0
            findings.append({
                "severity": "P2", "rule_id": "RT-TOPO-002",
                "message": f"Slightly boxy orthogonal ratio ({orth_pct}%, commercial sweet spot 56-72%).",
            })

        # RT-TOPO-003: Layer-Hopping Restraint & Via Alignment (24 pts weight)
        if not is_complex_multilayer and multi_via_pct > 10.0 and len(vias_per_net_vals) >= 15:
            score -= 6.0
            findings.append({
                "severity": "P2", "rule_id": "RT-TOPO-003",
                "message": f"{multi_via_pct}% of signal nets use >=3 vias (avg={avg_vias_sig}/net) — keep signals on primary layer via Pin-Swap & river corridors.",
            })
        if len(sig_vias) >= 25 and via_align_pct < 45.0:
            score -= 5.0
            findings.append({
                "severity": "P2", "rule_id": "RT-TOPO-003",
                "message": f"Scattered signal vias: only {via_align_pct}% aligned on X/Y rows/columns (commercial multi-via target >=55-93%).",
            })

        # RT-TOPO-004: Trace Smoothness & Anti-Choppy Craftsmanship (negative free90/dangling stay in gate_passed)
        if segs_per_10mm > 5.2 and not is_complex_multilayer:
            score -= 6.0
            findings.append({
                "severity": "P2", "rule_id": "RT-TOPO-004",
                "message": f"Choppy high segment density ({segs_per_10mm} segs/10mm; commercial smooth routing 2.7-4.9 segs/10mm).",
            })
        if frag_pct > 30.0 and not is_complex_multilayer:
            score -= 8.0
            findings.append({
                "severity": "P1", "rule_id": "RT-TOPO-004",
                "message": f"High micro-fragment ratio ({frag_pct}% <0.5 mm segments; single-board target <=25%).",
            })
        elif frag_pct > 24.0 and not is_complex_multilayer:
            score -= 3.0
            findings.append({
                "severity": "P2", "rule_id": "RT-TOPO-004",
                "message": f"Slightly elevated <0.5 mm micro-fragments ({frag_pct}%; commercial smooth target <=24%).",
            })

    score = max(0, min(100, round(score)))
    grade = "A+" if score >= 95 else ("A" if score >= 88 else ("B" if score >= 78 else ("C" if score >= 65 else "D")))
    p1_cnt = sum(1 for f in findings if f["severity"] == "P1")

    return {
        "detour_p50": det_p50,
        "detour_p90": det_p90,
        "detour_gt150_pct": det_gt150_pct,
        "bus_parallel_pct": bus_parallel_pct,
        "orth_ratio_pct": orth_pct,
        "vias_per_sig_net": avg_vias_sig,
        "multi_via_sig_nets_pct": multi_via_pct,
        "via_align_pct": via_align_pct,
        "segs_per_10mm": segs_per_10mm,
        "primary_layer_pct": primary_layer_pct,
        "score": score,
        "grade": grade,
        "p1_count": p1_cnt,
        "findings": findings,
        "worst_detours": worst_detours[:8],
    }


def audit_archetype_guards(board: dict) -> dict:
    """
    Cross-EDA Module 4 Archetype Guards:
      - ANA-ARCH-001: 2-hop microvolt analog front-end isolation (no digital/clock/switching or long VREF/PWR trunks crossing ±IN front-end).
      - ANA-ARCH-002: Repeated multi-channel signal symmetry (max/min length ratio & per-group detour spread).
    """
    segs = board.get("segments", [])
    pads = board.get("pads", [])
    comps = board.get("components", [])

    dig_re = re.compile(
        r'(?:^|[_\-/\.])(A[0-2]_\d|CS_\d|SCK|SCLK|MOSI|MISO|SDA|SCL|MCLK|BCLK|LRCLK|DIN|DOUT|'
        r'UART|TXD?|RXD?|CLK|SPI|I2C|USB|SWD|SWC|PWM|SIM_TX|SIM_RX|SW_5V|SW_NODE)(?:$|[_\-/\.0-9])',
        re.I,
    )

    # 1. ANA-ARCH-001: Microvolt Analog Front-End 2-hop Crossing Guard
    seed_nets = set()
    for s in segs:
        nu = (s.get("net") or "").upper()
        if not nu or _is_power_net_v5(nu) in ("GND", "POWER", "NC") or "REF" in nu or "RST" in nu or dig_re.search(nu):
            continue
        if re.search(r'(?:^|[_\-/])(CH\d+_IN|AIN\d|IN\d?[PN]|IN\+|IN\-|VIN\+|VIN\-|LINE_IN|MIC_IN|SIG_IN)(?:$|[_\-/0-9])', nu):
            seed_nets.add(s["net"])

    for c in comps:
        ru = str(c.get("ref", "")).upper()
        is_conn = bool(re.match(r'^(?:J|CN|P|CON|X|H|TB|IN)\d*', ru)) and not re.match(r'^(?:JP|MH)', ru)
        if not is_conn:
            continue
        val_ref = f"{c.get('value', '')} {c.get('ref', '')}"
        if re.search(r'(?:CTRL|HDR|TEST|PWR|DBG|SWD|UART|JTAG|SPI|I2C|USB|CAN|485|DC|BAT|VIN)', val_ref, re.I):
            continue
        comb = val_ref + " " + " ".join(p.get("net", "") for p in c.get("pads", []))
        if re.search(r'(?:CH\d+_IN|AIN|IN\+|IN\-|INP|INN|MIC|LINE|SIG_IN|SENSOR|PROBE)', comb, re.I):
            for p in c.get("pads", []):
                n = p.get("net", "")
                if n and _is_power_net_v5(n) not in ("GND", "POWER", "NC") and "REF" not in n.upper() and not dig_re.search(n):
                    seed_nets.add(n)

    # Expand 2 passive hops from input connectors to reach In-Amp ±IN pins through EMI RC filters
    fe_nets = set(seed_nets)
    for _ in range(2):
        nxt = set(fe_nets)
        for c in comps:
            ru = str(c.get("ref", "")).upper()
            if len(c.get("pads", [])) <= 3 and re.match(r'^(?:R|C|L|FB)\d+', ru):
                cn = {p.get("net", "") for p in c.get("pads", []) if p.get("net")}
                if cn & fe_nets:
                    for n in cn:
                        if _is_power_net_v5(n) not in ("GND", "POWER", "NC") and "REF" not in n.upper() and "RST" not in n.upper() and not dig_re.search(n):
                            nxt.add(n)
        fe_nets = nxt

    fe_segs = [s for s in segs if s.get("net") in fe_nets]
    fe_dig_hits = set()
    fe_pwr_hits = set()
    if fe_segs:
        for s in segs:
            sn = s.get("net") or ""
            if not sn or sn in fe_nets:
                continue
            L = math.hypot(s["x2"] - s["x1"], s["y2"] - s["y1"])
            is_dig = bool(dig_re.search(sn)) and L >= 2.0
            is_pwr = ("REF" in sn.upper() or _is_power_net_v5(sn) == "POWER") and L >= 8.0
            if not (is_dig or is_pwr):
                continue
            for f in fe_segs:
                if seg_seg_dist(s["x1"], s["y1"], s["x2"], s["y2"], f["x1"], f["y1"], f["x2"], f["y2"]) == 0.0:
                    if is_dig:
                        fe_dig_hits.add((sn, f["net"]))
                    else:
                        fe_pwr_hits.add((sn, f["net"]))

    # 2. ANA-ARCH-002: Repeated Indexed Multi-Channel Signal Symmetry
    net_len = collections.defaultdict(float)
    net_pads = collections.defaultdict(list)
    for s in segs:
        if s.get("net"):
            net_len[s["net"]] += math.hypot(s["x2"] - s["x1"], s["y2"] - s["y1"])
    for p in pads:
        if p.get("net"):
            net_pads[p["net"]].append((p["x"], p["y"]))

    groups = collections.defaultdict(list)
    for net, L in net_len.items():
        if L < 5.0 or _is_power_net_v5(net) in ("GND", "POWER", "NC"):
            continue
        m = re.search(r'(?:^|[_\-/])(?:CH|US|ADC|AIN|IN|OUT|CELL|PWM|ENC)[_\-]?(\d+)(?:$|[_\-/])', net.upper())
        if m:
            pat = net.upper()[:m.start(1)] + "#" + net.upper()[m.end(1):]
            uniq = []
            for px, py in net_pads.get(net, []):
                if not any(math.hypot(px - ux, py - uy) < 0.2 for ux, uy in uniq):
                    uniq.append((px, py))
            mst = _oct_mst_length(uniq) if 2 <= len(uniq) <= 16 else 0.0
            det = round(L / mst, 2) if mst >= 3.0 else 1.0
            groups[pat].append({"net": net, "len_mm": round(L, 1), "detour": det})

    ch_details = []
    asym_groups = []
    for pat, vals in groups.items():
        if len(vals) >= 3:
            ls = [v["len_mm"] for v in vals]
            dets = [v["detour"] for v in vals]
            raw_ratio = round(max(ls) / max(min(ls), 1.0), 2)
            max_det = round(max(dets), 2)
            rec = {"pattern": pat, "channels": len(vals), "min_mm": min(ls), "max_mm": max(ls), "raw_ratio": raw_ratio, "max_detour": max_det}
            ch_details.append(rec)
            if raw_ratio > 2.5 and max_det > 1.60:
                asym_groups.append(rec)

    ch_details.sort(key=lambda r: (-r["max_detour"], -r["raw_ratio"]))
    worst_raw = max((r["raw_ratio"] for r in ch_details), default=None)
    worst_det = max((r["max_detour"] for r in ch_details), default=None)

    findings = []
    if fe_dig_hits:
        findings.append({
            "severity": "P1", "rule_id": "ANA-ARCH-001",
            "message": f"{len(fe_dig_hits)} digital/clock/switching trace crossing(s) over microvolt analog front-end inputs: {sorted(fe_dig_hits)[:5]}",
        })
    if fe_pwr_hits:
        findings.append({
            "severity": "P2", "rule_id": "ANA-ARCH-001",
            "message": f"{len(fe_pwr_hits)} long (>=8 mm) VREF/power trunk crossing(s) over analog front-end inputs (route VREF via quiet mid-corridor star backbone): {sorted(fe_pwr_hits)[:5]}",
        })
    if asym_groups:
        findings.append({
            "severity": "P2", "rule_id": "ANA-ARCH-002",
            "message": f"{len(asym_groups)} multi-channel signal bus group(s) suffer asymmetric length & detour inflation (>2.5x spread AND >1.6x detour — apply Pin-Swap & river bundling/Room Copy): {asym_groups[:3]}",
        })

    return {
        "analog_fe_nets": len(fe_nets),
        "fe_digital_crossings": len(fe_dig_hits),
        "fe_power_ref_crossings": len(fe_pwr_hits),
        "fe_total_crossings": len(fe_dig_hits) + len(fe_pwr_hits),
        "channel_groups_checked": len(ch_details),
        "worst_channel_raw_ratio": worst_raw,
        "worst_channel_detour": worst_det,
        "asymmetric_channel_groups": len(asym_groups),
        "p1_count": sum(1 for f in findings if f["severity"] == "P1"),
        "findings": findings,
        "fe_examples": sorted(fe_dig_hits | fe_pwr_hits)[:6],
        "channel_details": ch_details[:6],
    }


def audit_board(board: dict, angle_tol_deg: float = 0.5, pad_exempt_mm: float = 0.05) -> dict:
    segs = board["segments"]
    arcs = board.get("arcs", [])
    vias = board["vias"]
    pads = board["pads"]
    zones = board.get("zones", [])

    # Index pads & vias by net for fast lookup
    pads_by_net = collections.defaultdict(list)
    for p in pads:
        pads_by_net[p["net"]].append(p)
    vias_by_net = collections.defaultdict(list)
    for v in vias:
        vias_by_net[v["net"]].append(v)

    zone_nets_by_layer = collections.defaultdict(set)
    for z in zones:
        zone_nets_by_layer[z["layer"]].add(z["net"])

    # Per-layer stats and adjacency graph
    by_layer_cnt = collections.Counter()
    by_layer_len = collections.defaultdict(float)
    net_len = collections.defaultdict(float)
    net_arc_len = collections.defaultdict(float)
    net_segs = collections.defaultdict(list)
    net_layers = collections.defaultdict(set)

    # Node snapping tolerance: 0.005 mm (5 microns)
    def snap(x, y):
        return (round(x, 3), round(y, 3))

    adj = collections.defaultdict(lambda: collections.defaultdict(list))
    off_axis = []
    fragments = []

    for idx, s in enumerate(segs):
        L = math.hypot(s["x2"] - s["x1"], s["y2"] - s["y1"])
        by_layer_cnt[s["layer"]] += 1
        by_layer_len[s["layer"]] += L
        net_len[s["net"]] += L
        net_segs[s["net"]].append(s)
        net_layers[s["net"]].add(s["layer"])
        if L < 0.5:
            fragments.append({"id": s["id"], "net": s["net"], "layer": s["layer"], "len_mm": round(L, 4), "w_mm": round(s["width"], 4)})
        if L >= 0.02:
            ang = math.degrees(math.atan2(abs(s["y2"] - s["y1"]), abs(s["x2"] - s["x1"])))
            if not (ang <= 1.0 or ang >= 89.0 or abs(ang - 45.0) <= 1.0):
                off_axis.append({
                    "kind": "off_axis", "id": s["id"], "net": s["net"], "layer": s["layer"],
                    "at_mm": [round(s["x1"], 4), round(s["y1"], 4)], "angle_deg": round(ang, 2), "len_mm": round(L, 4)
                })
        p1, p2 = snap(s["x1"], s["y1"]), snap(s["x2"], s["y2"])
        if p1 != p2:
            adj[(s["net"], s["layer"])][p1].append((p2, idx, L, s["width"]))
            adj[(s["net"], s["layer"])][p2].append((p1, idx, L, s["width"]))

    for a in arcs:
        net_arc_len[a["net"]] += a["length"]
        net_len[a["net"]] += a["length"]
        net_layers[a["net"]].add(a["layer"])

    # Corner, foldback, short-jog, branch, dangling-stub analysis
    right_free = []
    right_at_pad = []
    acute_free = []
    acute_at_pad = []
    short_jogs = []
    branches = []
    dangling_stubs = []
    bends_45 = 0

    def nearest_same_net_pad(net, ly, x, y):
        best = 1e9
        best_ref = ""
        for p in pads_by_net.get(net, ()):
            if p["layer"] != "ALL" and p["layer"] != ly:
                continue
            d = math.hypot(p["x"] - x, p["y"] - y)
            if d < best:
                best = d
                best_ref = f"{p['ref']}.{p['pad']}"
        return best, best_ref

    def on_pad_or_via(net, ly, x, y):
        for p in pads_by_net.get(net, ()):
            if p["layer"] != "ALL" and p["layer"] != ly:
                continue
            if abs(p["x"] - x) <= 0.5 * p["w"] + 0.15 and abs(p["y"] - y) <= 0.5 * p["h"] + 0.15:
                return True
        for v in vias_by_net.get(net, ()):
            if math.hypot(v["x"] - x, v["y"] - y) <= 0.5 * v["diameter"] + 0.12:
                return True
        return False

    def inside_same_net_pad_or_via(net, ly, x, y):
        """True if vertex lies inside same-net pad copper body or via annular ring."""
        for p in pads_by_net.get(net, ()):
            if p["layer"] != "ALL" and p["layer"] != ly:
                continue
            if (
                math.hypot(p["x"] - x, p["y"] - y) <= pad_exempt_mm
                or (abs(p["x"] - x) <= 0.5 * p["w"] + 0.01 and abs(p["y"] - y) <= 0.5 * p["h"] + 0.01)
            ):
                return True
        for v in vias_by_net.get(net, ()):
            if math.hypot(v["x"] - x, v["y"] - y) <= 0.5 * v["diameter"] + 0.01:
                return True
        return False

    # First identify turn degrees per vertex
    vertex_turn = {}
    for (net, ly), g in adj.items():
        for pt, nbrs in g.items():
            if len(nbrs) >= 3:
                branches.append({"kind": "branch", "net": net, "layer": ly, "at_mm": [pt[0], pt[1]], "degree": len(nbrs)})
            elif len(nbrs) == 1:
                if not on_pad_or_via(net, ly, pt[0], pt[1]) and net not in zone_nets_by_layer.get(ly, set()):
                    npt, sidx, slen, sw = nbrs[0]
                    dangling_stubs.append({
                        "kind": "dangling_stub", "net": net, "layer": ly,
                        "at_mm": [pt[0], pt[1]], "seg_id": segs[sidx]["id"], "len_mm": round(slen, 4)
                    })
            elif len(nbrs) == 2:
                (p1, i1, l1, w1), (p2, i2, l2, w2) = nbrs
                v1 = (p1[0] - pt[0], p1[1] - pt[1])
                v2 = (p2[0] - pt[0], p2[1] - pt[1])
                m1, m2 = math.hypot(*v1), math.hypot(*v2)
                if m1 <= 1e-6 or m2 <= 1e-6:
                    continue
                dot = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (m1 * m2)))
                phi = math.degrees(math.acos(dot))
                turn = 180.0 - phi
                vertex_turn[(net, ly, pt)] = turn
                if abs(turn - 45.0) <= 5.0:
                    bends_45 += 1
                elif abs(turn - 90.0) <= angle_tol_deg or turn > 90.0 + angle_tol_deg:
                    pd, pref = nearest_same_net_pad(net, ly, pt[0], pt[1])
                    item = {
                        "kind": "right_angle" if abs(turn - 90.0) <= angle_tol_deg else "acute_foldback",
                        "net": net, "layer": ly, "at_mm": [pt[0], pt[1]],
                        "turn_deg": round(turn, 2),
                        "seg_ids": [segs[i1]["id"], segs[i2]["id"]],
                        "seg_lens_mm": [round(l1, 4), round(l2, 4)],
                        "width_mm": round(max(w1, w2), 4),
                        "nearest_pad": pref, "nearest_pad_dist_mm": round(pd, 4) if pd < 1e8 else None,
                    }
                    in_pad = inside_same_net_pad_or_via(net, ly, pt[0], pt[1])
                    if item["kind"] == "right_angle":
                        (right_at_pad if in_pad else right_free).append(item)
                    else:
                        (acute_at_pad if in_pad else acute_free).append(item)

    # Short jogs: segment shorter than 1.0x its own width whose both endpoints turn (> 5 deg)
    for idx, s in enumerate(segs):
        L = math.hypot(s["x2"] - s["x1"], s["y2"] - s["y1"])
        if 0.001 < L < s["width"]:
            p1, p2 = snap(s["x1"], s["y1"]), snap(s["x2"], s["y2"])
            t1 = vertex_turn.get((s["net"], s["layer"], p1), 0.0)
            t2 = vertex_turn.get((s["net"], s["layer"], p2), 0.0)
            if t1 > 5.0 and t2 > 5.0:
                short_jogs.append({
                    "kind": "short_jog", "id": s["id"], "net": s["net"], "layer": s["layer"],
                    "at_mm": [round(s["x1"], 4), round(s["y1"], 4)],
                    "len_mm": round(L, 4), "width_mm": round(s["width"], 4),
                    "end_turns_deg": [round(t1, 1), round(t2, 1)],
                })

    # SMD Pad-Exit axiality
    exit_orth = 0
    exit_45 = 0
    exit_other = 0
    smd_pads = [p for p in pads if p["type"] == "SMD"]
    for s in segs:
        L = math.hypot(s["x2"] - s["x1"], s["y2"] - s["y1"])
        if L < 0.05:
            continue
        for ex, ey in ((s["x1"], s["y1"]), (s["x2"], s["y2"])):
            for p in pads_by_net.get(s["net"], ()):
                if p["type"] != "SMD" or (p["layer"] != "ALL" and p["layer"] != s["layer"]):
                    continue
                if abs(ex - p["x"]) <= 0.12 and abs(ey - p["y"]) <= 0.12:
                    ang = math.degrees(math.atan2(abs(s["y2"] - s["y1"]), abs(s["x2"] - s["x1"])))
                    if ang <= 2.0 or ang >= 88.0:
                        exit_orth += 1
                    elif abs(ang - 45.0) <= 2.5:
                        exit_45 += 1
                    else:
                        exit_other += 1
                    break

    # 2-pad chain empty-field Detour Ratio (R_detour > 1.50 or >= 3 vias)
    detour_findings = []
    net_summary = []
    for net, length in sorted(net_len.items()):
        if not net or classify_net(net) == "GND":
            continue
        npads = pads_by_net.get(net, [])
        nvias = len(vias_by_net.get(net, []))
        rec = {
            "net": net,
            "class": classify_net(net),
            "total_len_mm": round(length, 4),
            "arc_len_mm": round(net_arc_len.get(net, 0.0), 4),
            "seg_count": len(net_segs.get(net, [])),
            "vias": nvias,
            "pad_count": len(npads),
            "layers": sorted(net_layers.get(net, set())),
            "detour_ratio": None,
        }
        if len(npads) == 2:
            base = octilinear_baseline(npads[1]["x"] - npads[0]["x"], npads[1]["y"] - npads[0]["y"])
            if base >= 2.0:
                ratio = length / base
                rec["detour_ratio"] = round(ratio, 3)
                if ratio > 1.5 or nvias >= 3:
                    detour_findings.append({
                        "kind": "detour_or_many_vias", "net": net,
                        "pads": [f"{npads[0]['ref']}.{npads[0]['pad']}", f"{npads[1]['ref']}.{npads[1]['pad']}"],
                        "total_len_mm": round(length, 3), "baseline_mm": round(base, 3),
                        "detour_ratio": round(ratio, 3), "vias": nvias,
                    })
        net_summary.append(rec)

    # Return GND via coupling
    gnd_vias = [(v["x"], v["y"]) for v in vias if classify_net(v["net"]) == "GND"]
    sig_vias = [v for v in vias if classify_net(v["net"]) not in ("GND", "NC")]
    ret_le1 = 0
    ret_le15 = 0
    ret_med = None
    if gnd_vias and sig_vias:
        dists = sorted(min(math.hypot(v["x"] - gx, v["y"] - gy) for gx, gy in gnd_vias) for v in sig_vias)
        ret_le1 = sum(1 for d in dists if d <= 1.0)
        ret_le15 = sum(1 for d in dists if d <= 1.5)
        ret_med = round(dists[len(dists) // 2], 3)

    # PLANE-NC-001: EasyEDA Pro inner-plane pours flood over net="" (NC) plated TH pads unless covered by a NO_POURS keepout!
    unprotected_nc_th = []
    zones = board.get("zones", [])
    regions = board.get("regions", [])
    if board.get("format") == "easyeda_epru" and zones:
        inner_pours = [z for z in zones if z.get("layer_id", 0) >= 15 and z.get("net") and (z.get("points") or z.get("bbox"))]
        no_pour_regs = [
            r for r in regions
            if any(str(pt).upper() in ("7", "COPPER", "NO_POURS", "POUR", "ALL") for pt in r.get("prohibit_types", []))
            or "NO_POUR" in r.get("region_type", "").upper()
        ]
        for p in pads:
            if p.get("type") != "THT":
                continue
            if p.get("net", "").strip():
                continue
            # Ignore pure mechanical NPTH mounting holes (no copper annular ring around drill or MH* ref)
            hole = float(p.get("hole", 0.0))
            max_pad = max(float(p.get("w", 0.0)), float(p.get("h", 0.0)))
            if hole <= 0.0 or max_pad <= hole + 0.05:
                continue
            if re.match(r'^(?:MH|H|FID|BOARD)\d*', str(p.get("ref", "")).upper()):
                continue
            px, py = float(p["x"]), float(p["y"])
            for z in inner_pours:
                if not _pt_in_poly_or_bbox(px, py, z.get("points", []), z.get("bbox")):
                    continue
                covered = any(
                    r.get("layer_id") == z.get("layer_id") and _pt_in_poly_or_bbox(px, py, r.get("points", []), r.get("bbox"))
                    for r in no_pour_regs
                )
                if not covered:
                    unprotected_nc_th.append({
                        "rule_id": "PLANE-NC-001",
                        "ref": p.get("ref", "?"),
                        "pad": p.get("pad", "?"),
                        "layer": z.get("layer", ""),
                        "plane_net": z.get("net", ""),
                        "x_mm": round(px, 3),
                        "y_mm": round(py, 3),
                    })

    tot_len = sum(by_layer_len.values()) or 1.0
    tot_ex = exit_orth + exit_45 + exit_other
    frag_pct = round(100.0 * len(fragments) / max(1, len(segs)), 2)
    short_jogs_pct = round(100.0 * len(short_jogs) / max(1, len(segs)), 2)
    real_board = len(segs) >= 30

    gate_failures = []
    if len(right_free) > 0:
        gate_failures.append(f"free_space_right_angles={len(right_free)} (>0)")
    if len(acute_free) > 0:
        gate_failures.append(f"free_space_acute_foldbacks={len(acute_free)} (>0)")
    if len(unprotected_nc_th) > 0:
        gate_failures.append(f"unprotected_nc_th_pads={len(unprotected_nc_th)} (>0)")
    if len(pads) > 0 and len(dangling_stubs) > 0:
        gate_failures.append(f"dangling_stubs={len(dangling_stubs)} (>0)")
    if real_board and frag_pct > 30.0:
        gate_failures.append(f"fragments_lt_0_5mm_pct={frag_pct}% (>30.0%)")
    if real_board and short_jogs_pct > 10.0:
        gate_failures.append(f"short_jogs_pct={short_jogs_pct}% (>10.0%)")

    pwr_rep = audit_power_copper(board)
    aes_rep = audit_route_aesthetics(
        board,
        frag_pct=frag_pct,
        short_jogs_pct=short_jogs_pct,
        free90=len(right_free),
        dangling=len(dangling_stubs),
    )
    arch_rep = audit_archetype_guards(board)
    smd_passthroughs = audit_smd_passthrough(board)

    summary = {
        "rules_version": RULES_VERSION,
        "format": board["format"],
        "source_path": board["source_path"],
        "sha256": board["sha256"],
        "total_segments": len(segs),
        "total_arcs": len(arcs),
        "total_length_mm": round(sum(by_layer_len.values()) + sum(a["length"] for a in arcs), 3),
        "total_vias": len(vias),
        "total_pads": len(pads),
        "layer_distribution": {
            ly: {"count": cnt, "length_mm": round(by_layer_len[ly], 2), "pct": round(100.0 * by_layer_len[ly] / tot_len, 1)}
            for ly, cnt in by_layer_cnt.most_common()
        },
        "free_space_right_angles": len(right_free),
        "pad_center_right_angles": len(right_at_pad),
        "free_space_acute_foldbacks": len(acute_free),
        "pad_center_acute_foldbacks": len(acute_at_pad),
        "bends_45": bends_45,
        "off_axis_segments": len(off_axis),
        "short_jogs": len(short_jogs),
        "short_jogs_pct": short_jogs_pct,
        "fragments_lt_0_5mm": len(fragments),
        "fragments_lt_0_5mm_pct": frag_pct,
        "branches": len(branches),
        "dangling_stubs": len(dangling_stubs),
        "detour_or_many_vias_nets": len(detour_findings),
        "unprotected_nc_th_pads": len(unprotected_nc_th),
        "smd_foreign_passthroughs": len(smd_passthroughs),
        "smd_pad_exits": {
            "total": tot_ex,
            "axial_pct": round(100.0 * exit_orth / tot_ex, 1) if tot_ex else None,
            "diag45_pct": round(100.0 * exit_45 / tot_ex, 1) if tot_ex else None,
            "off_angle_pct": round(100.0 * exit_other / tot_ex, 1) if tot_ex else None,
        },
        "return_via_coupling": {
            "non_gnd_vias": len(sig_vias),
            "gnd_vias": len(gnd_vias),
            "le_1_0mm_pct": round(100.0 * ret_le1 / len(sig_vias), 1) if (gnd_vias and sig_vias) else None,
            "le_1_5mm_pct": round(100.0 * ret_le15 / len(sig_vias), 1) if (gnd_vias and sig_vias) else None,
            "median_mm": ret_med,
        },
        "power_copper": {
            "score": pwr_rep["score"],
            "grade": pwr_rep["grade"],
            "outer_power_polygons": pwr_rep["outer_power_polygons"],
            "outer_power_polygon_mm2": pwr_rep["outer_power_polygon_mm2"],
            "switching_nodes": pwr_rep["switching_nodes"],
            "sw_polygon_or_wide": pwr_rep["sw_polygon_or_wide"],
            "sw_skinny": pwr_rep["sw_skinny"],
            "regulators_detected": pwr_rep["regulators_detected"],
            "skinny_only_regulators": pwr_rep["skinny_only_regulators"],
            "bare_thermal_tab_regulators": pwr_rep["bare_thermal_tab_regulators"],
            "unpoured_skinny_pwr_trunk_pct": pwr_rep["unpoured_skinny_pwr_trunk_pct"],
            "pwr_track_median_mm": pwr_rep["pwr_track_median_mm"],
            "p1_count": pwr_rep["p1_count"],
        },
        "route_aesthetics": {
            "score": aes_rep["score"],
            "grade": aes_rep["grade"],
            "detour_p50": aes_rep["detour_p50"],
            "detour_p90": aes_rep["detour_p90"],
            "detour_gt150_pct": aes_rep["detour_gt150_pct"],
            "bus_parallel_pct": aes_rep["bus_parallel_pct"],
            "orth_ratio_pct": aes_rep["orth_ratio_pct"],
            "vias_per_sig_net": aes_rep["vias_per_sig_net"],
            "multi_via_sig_nets_pct": aes_rep["multi_via_sig_nets_pct"],
            "via_align_pct": aes_rep["via_align_pct"],
            "segs_per_10mm": aes_rep["segs_per_10mm"],
            "primary_layer_pct": aes_rep["primary_layer_pct"],
            "p1_count": aes_rep["p1_count"],
        },
        "archetype_guards": {
            "analog_fe_nets": arch_rep["analog_fe_nets"],
            "fe_digital_crossings": arch_rep["fe_digital_crossings"],
            "fe_power_ref_crossings": arch_rep["fe_power_ref_crossings"],
            "fe_total_crossings": arch_rep["fe_total_crossings"],
            "channel_groups_checked": arch_rep["channel_groups_checked"],
            "worst_channel_raw_ratio": arch_rep["worst_channel_raw_ratio"],
            "worst_channel_detour": arch_rep["worst_channel_detour"],
            "asymmetric_channel_groups": arch_rep["asymmetric_channel_groups"],
            "p1_count": arch_rep["p1_count"],
        },
        "gate_failures": gate_failures,
        "gate_passed": (len(gate_failures) == 0),
    }

    return {
        "summary": summary,
        "findings": {
            "right_angles_free": right_free,
            "right_angles_pad": right_at_pad,
            "acute_foldbacks_free": acute_free,
            "acute_foldbacks_pad": acute_at_pad,
            "off_axis": off_axis,
            "short_jogs": short_jogs,
            "dangling_stubs": dangling_stubs,
            "detour_or_many_vias": detour_findings,
            "unprotected_nc_th_pads": unprotected_nc_th,
            "smd_foreign_passthroughs": smd_passthroughs,
            "power_copper": pwr_rep["findings"],
            "route_aesthetics": aes_rep["findings"],
            "archetype_guards": arch_rep["findings"],
        },
        "power_copper_details": {
            "sw_details": pwr_rep["sw_details"],
            "regulator_details": pwr_rep["regulator_details"],
        },
        "route_aesthetics_details": {
            "worst_detours": aes_rep["worst_detours"],
        },
        "archetype_details": {
            "fe_examples": arch_rep["fe_examples"],
            "channel_details": arch_rep["channel_details"],
        },
        "nets": net_summary,
    }


def audit_smd_passthrough(board: dict) -> list:
    """
    RT-PASS-001 (RT-33): Detect foreign-net traces passing directly between the two pads of a 2-pin SMD passive
    on the same copper layer (ignores same-net bridges like SOT-223 Pin2<->Tab that cause route_score false positives!).
    """
    segs = board.get("segments", [])
    pads = board.get("pads", [])
    if not segs or not pads:
        return []
    by_ref = collections.defaultdict(list)
    for p in pads:
        ref = str(p.get("ref", "") or "").strip()
        if ref and p.get("type") == "SMD":
            by_ref[ref].append(p)
    segs_by_side = collections.defaultdict(list)
    for s in segs:
        side = _canon_outer_side(s["layer"])
        if side:
            segs_by_side[side].append(s)

    hits = []
    for ref, plist in by_ref.items():
        if len(plist) != 2:
            continue
        if not re.match(r'^(?:R|C|L|D|FB|F)\d+', ref.upper()):
            continue
        p1, p2 = plist[0], plist[1]
        side = _canon_outer_side(p1.get("layer", ""))
        if not side or side != _canon_outer_side(p2.get("layer", "")):
            continue
        dx, dy = p2["x"] - p1["x"], p2["y"] - p1["y"]
        span = math.hypot(dx, dy)
        if span < 0.7 or span > 5.0:
            continue
        cx, cy = 0.5 * (p1["x"] + p2["x"]), 0.5 * (p1["y"] + p2["y"])
        own_nets = {p1.get("net", ""), p2.get("net", "")} - {""}
        for s in segs_by_side.get(side, ()):
            if s["net"] and s["net"] in own_nets:
                continue
            d_c = pt_seg_dist(cx, cy, s["x1"], s["y1"], s["x2"], s["y2"])
            if d_c <= 0.32 + 0.5 * s["width"]:
                # Ensure segment actually crosses/runs through the body center rather than grazing an outer pad end
                # Project closest point of segment onto p1->p2 axis
                sdx, sdy = s["x2"] - s["x1"], s["y2"] - s["y1"]
                sl2 = sdx * sdx + sdy * sdy
                t_s = max(0.0, min(1.0, ((cx - s["x1"]) * sdx + (cy - s["y1"]) * sdy) / sl2)) if sl2 > 1e-12 else 0.0
                qx, qy = s["x1"] + t_s * sdx, s["y1"] + t_s * sdy
                proj = ((qx - p1["x"]) * dx + (qy - p1["y"]) * dy) / (span * span)
                if 0.22 <= proj <= 0.78:
                    hits.append({
                        "rule_id": "RT-33",
                        "ref": ref,
                        "layer": s["layer"],
                        "net": s["net"],
                        "center_dist_mm": round(d_c, 3),
                        "at_mm": [round(cx, 2), round(cy, 2)],
                    })
                    break
    return hits


def preflight_clearance_check(
    board: dict,
    min_clr_mm: float = 0.145,
    hole_clr_mm: float = 0.22,
    check_non45: bool = True,
) -> dict:
    """
    Fast offline pre-upload geometric clearance & fine-pitch fanout preflight check (v5.0.1).
    Catches seg-seg, seg-pad, seg-via, via-via (copper + hole wall), via-pad, and non-45 deg issues BEFORE EasyEDA DRC!
    """
    segs = board.get("segments", [])
    vias = board.get("vias", [])
    pads = board.get("pads", [])
    viols = []
    non45 = []

    if check_non45:
        for s in segs:
            dx, dy = abs(s["x2"] - s["x1"]), abs(s["y2"] - s["y1"])
            if math.hypot(dx, dy) < 0.05:
                continue
            ang = math.degrees(math.atan2(dy, dx))
            if min(ang, abs(45.0 - ang), abs(90.0 - ang)) > 1.5:
                non45.append({"net": s["net"], "layer": s["layer"], "angle_deg": round(ang, 2), "p1": [round(s["x1"], 2), round(s["y1"], 2)], "p2": [round(s["x2"], 2), round(s["y2"], 2)]})

    # Group segments by layer for fast O(N^2/L) exact clearance check
    segs_by_ly = collections.defaultdict(list)
    for s in segs:
        segs_by_ly[s["layer"]].append(s)

    for ly, slist in segs_by_ly.items():
        n = len(slist)
        for i in range(n):
            a = slist[i]
            ax0, ax1 = min(a["x1"], a["x2"]) - a["width"], max(a["x1"], a["x2"]) + a["width"]
            ay0, ay1 = min(a["y1"], a["y2"]) - a["width"], max(a["y1"], a["y2"]) + a["width"]
            for j in range(i + 1, n):
                b = slist[j]
                if a["net"] == b["net"]:
                    continue
                if max(b["x1"], b["x2"]) + b["width"] + min_clr_mm < ax0 or min(b["x1"], b["x2"]) - b["width"] - min_clr_mm > ax1:
                    continue
                if max(b["y1"], b["y2"]) + b["width"] + min_clr_mm < ay0 or min(b["y1"], b["y2"]) - b["width"] - min_clr_mm > ay1:
                    continue
                clr = seg_seg_dist(a["x1"], a["y1"], a["x2"], a["y2"], b["x1"], b["y1"], b["x2"], b["y2"]) - 0.5 * (a["width"] + b["width"])
                if clr < min_clr_mm - 1e-4:
                    viols.append({"kind": "seg-seg", "layer": ly, "a": a["net"], "b": b["net"], "clr_mm": round(clr, 4), "at": [round(a["x1"], 2), round(a["y1"], 2)]})

    # Seg vs Pad (same layer or THT ALL) — catches fine-pitch QFP/QFN premature bend like RS485_DE vs U3.12!
    for s in segs:
        sw2 = 0.5 * s["width"]
        sx0, sx1 = min(s["x1"], s["x2"]) - sw2 - min_clr_mm, max(s["x1"], s["x2"]) + sw2 + min_clr_mm
        sy0, sy1 = min(s["y1"], s["y2"]) - sw2 - min_clr_mm, max(s["y1"], s["y2"]) + sw2 + min_clr_mm
        s_side = _canon_outer_side(s["layer"])
        for p in pads:
            if p["net"] and p["net"] == s["net"]:
                continue
            p_side = _canon_outer_side(p.get("layer", ""))
            if p.get("type") != "THT" and p.get("layer") != "ALL" and p.get("layer") != s["layer"] and (not s_side or s_side != p_side):
                continue
            pw, ph = float(p.get("w", 0.4)), float(p.get("h", 0.4))
            if p["x"] + 0.5 * pw < sx0 or p["x"] - 0.5 * pw > sx1 or p["y"] + 0.5 * ph < sy0 or p["y"] - 0.5 * ph > sy1:
                continue
            if p.get("type") == "THT" and abs(pw - ph) < 0.05:
                d = pt_seg_dist(p["x"], p["y"], s["x1"], s["y1"], s["x2"], s["y2"]) - 0.5 * pw - sw2
            else:
                d = seg_rect_dist(s["x1"], s["y1"], s["x2"], s["y2"], p["x"], p["y"], pw, ph) - sw2
            if d < min_clr_mm - 1e-4:
                viols.append({"kind": "seg-pad", "layer": s["layer"], "a": s["net"], "b": f"{p.get('ref','')}.{p.get('pad','')}({p.get('net','')})", "clr_mm": round(d, 4), "at": [round(p["x"], 2), round(p["y"], 2)]})

    # Seg vs Via (all layers)
    for s in segs:
        sw2 = 0.5 * s["width"]
        for v in vias:
            if v["net"] == s["net"]:
                continue
            vr = 0.5 * float(v.get("diameter", 0.6))
            d = pt_seg_dist(v["x"], v["y"], s["x1"], s["y1"], s["x2"], s["y2"]) - vr - sw2
            if d < min_clr_mm - 1e-4:
                viols.append({"kind": "seg-via", "layer": s["layer"], "a": s["net"], "b": f"VIA({v['net']})", "clr_mm": round(d, 4), "at": [round(v["x"], 2), round(v["y"], 2)]})

    # Via vs Via (copper edge + hole wall)
    nv = len(vias)
    for i in range(nv):
        a = vias[i]
        ar, ahr = 0.5 * float(a.get("diameter", 0.6)), 0.5 * float(a.get("hole", 0.3))
        for j in range(i + 1, nv):
            b = vias[j]
            if a["net"] == b["net"]:
                continue
            dist = math.hypot(a["x"] - b["x"], a["y"] - b["y"])
            c_clr = dist - ar - 0.5 * float(b.get("diameter", 0.6))
            h_clr = dist - ahr - 0.5 * float(b.get("hole", 0.3))
            if c_clr < min_clr_mm - 1e-4 or h_clr < hole_clr_mm - 1e-4:
                viols.append({"kind": "via-via", "layer": "ALL", "a": f"VIA({a['net']})", "b": f"VIA({b['net']})", "clr_mm": round(min(c_clr, h_clr), 4), "at": [round(a["x"], 2), round(a["y"], 2)]})

    # Via vs Pad
    for v in vias:
        vr = 0.5 * float(v.get("diameter", 0.6))
        for p in pads:
            if p["net"] and p["net"] == v["net"]:
                continue
            pw, ph = float(p.get("w", 0.4)), float(p.get("h", 0.4))
            if abs(v["x"] - p["x"]) > 0.5 * pw + vr + min_clr_mm + 0.5 or abs(v["y"] - p["y"]) > 0.5 * ph + vr + min_clr_mm + 0.5:
                continue
            if p.get("type") == "THT" and abs(pw - ph) < 0.05:
                d = math.hypot(v["x"] - p["x"], v["y"] - p["y"]) - 0.5 * pw - vr
            else:
                d = pt_rect_dist(v["x"], v["y"], p["x"], p["y"], pw, ph) - vr
            if d < min_clr_mm - 1e-4:
                viols.append({"kind": "via-pad", "layer": p.get("layer", "ALL"), "a": f"VIA({v['net']})", "b": f"{p.get('ref','')}.{p.get('pad','')}({p.get('net','')})", "clr_mm": round(d, 4), "at": [round(v["x"], 2), round(v["y"], 2)]})

    return {
        "passed": (len(viols) == 0 and len(non45) == 0),
        "min_clr_mm": min_clr_mm,
        "clearance_violations": len(viols),
        "non_45_segments": len(non45),
        "violations": viols[:30],
        "non_45_samples": non45[:20],
    }


def main():
    ap = argparse.ArgumentParser(description="Multi-format coordinate-exact PCB route auditor")
    ap.add_argument("board_file", help="Path to .kicad_pcb, board.json, .epcb/.epcb2, or .epro2")
    ap.add_argument("--out", help="Optional output JSON report path")
    ap.add_argument("--compact", action="store_true", help="Print only summary to stdout")
    args = ap.parse_args()
    try:
        board = load_board(args.board_file)
    except Exception as exc:
        print(f"[ERROR] Failed to load {args.board_file}: {exc}", file=sys.stderr)
        sys.exit(2)

    report = audit_board(board)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)

    if args.compact:
        print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))

    sys.exit(0 if report["summary"]["gate_passed"] else 1)


if __name__ == "__main__":
    main()
