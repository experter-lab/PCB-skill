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

RULES_VERSION = "4.5.0"
MIL_TO_MM = 0.0254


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
    fp_starts = [m.start() for m in re.finditer(r'\((?:footprint|module)\s+', txt)]
    for i, st in enumerate(fp_starts):
        en = fp_starts[i + 1] if i + 1 < len(fp_starts) else len(txt)
        blk = txt[st:en]
        m_at = re.search(r'\(at\s+([-\d.]+)\s+([-\d.]+)(?:\s+([-\d.]+))?\)', blk[:600])
        if not m_at:
            continue
        fx, fy, frot = float(m_at.group(1)), float(m_at.group(2)), float(m_at.group(3) or 0.0)
        rad = math.radians(-frot)
        ca, sa = math.cos(rad), math.sin(rad)
        m_ref = re.search(r'\((?:fp_text\s+reference|property\s+"Reference")\s+"?([^"\s\)]+)"?', blk[:2000])
        ref = m_ref.group(1) if m_ref else "?"
        for pm in re.finditer(
            r'\(pad\s+"?([^"\s\)]*)"?\s+(smd|thru_hole|np_thru_hole|connect)\s+\w+\s+(?:locked\s+)?\(at\s+([-\d.]+)\s+([-\d.]+)(?:\s+([-\d.]+))?\)\s+\(size\s+([-\d.]+)\s+([-\d.]+)\)',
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
            layer = "ALL" if ("*.Cu" in ly_txt or ptype == "thru_hole") else ("B.Cu" if "B.Cu" in ly_txt and "F.Cu" not in ly_txt else "F.Cu")
            pads.append(
                {
                    "ref": ref, "pad": pnum, "net": nname, "layer": layer,
                    "type": "SMD" if ptype == "smd" else "THT",
                    "x": wx, "y": wy, "w": pw, "h": ph,
                }
            )

    zones = []
    for m in re.finditer(r'\(zone\s+\(net\s+\d+\)\s+\(net_name\s+"?([^"\)]*)"?\)\s+\(layer\s+"?([^"\)\s]+)"?\)', txt):
        zones.append({"layer": m.group(2), "net": m.group(1)})
    for m in re.finditer(r'\(zone\s+\(net\s+\d+\)\s+\(net_name\s+"?([^"\)]*)"?\)\s+\(layers\s+([^\)]+)\)', txt):
        for ly in re.findall(r'"([^"]+)"', m.group(2)):
            zones.append({"layer": ly, "net": m.group(1)})

    return {
        "format": "kicad_pcb",
        "source_path": path,
        "sha256": sha256_file(path),
        "segments": segments,
        "arcs": arcs,
        "vias": vias,
        "pads": pads,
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
        elif rt == "POUR":
            lid = int(body.get("layerId", 0))
            pts, bbox = _epru_extract_poly_pts_and_bbox(body.get("path", []) if isinstance(body.get("path"), list) else [])
            zones.append({
                "layer": layer_names.get(lid, f"L{lid}"),
                "layer_id": lid,
                "net": str(body.get("netName", "") or ""),
                "points": pts,
                "bbox": bbox,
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
            fp_uuid = str(extra.get("Footprint") or attrs.get("Footprint") or "")
            cx_mil, cy_mil = float(body.get("x", 0.0)), float(body.get("y", 0.0))
            cang = float(body.get("angle", 0.0))
            clayer = int(body.get("layerId") or 1)
            fp_doc = fp_map.get(fp_uuid)
            if not fp_doc:
                continue
            rad = math.radians(cang)
            ca, sa = math.cos(rad), math.sin(rad)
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
                pads.append({
                    "ref": des,
                    "pad": pnum,
                    "net": pad_net_map.get((cid, pnum), str(fb.get("netName", "") or "")),
                    "layer": "ALL" if (plid == 12 or hmax > 0) else layer_names.get(plid, f"L{plid}"),
                    "type": "THT" if hmax > 0 else "SMD",
                    "x": gx, "y": gy, "w": pw, "h": ph, "hole": hmax,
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
        },
        "nets": net_summary,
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
