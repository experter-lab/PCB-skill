#!/usr/bin/env python3
"""PCB engineering calculator and JLCPCB DFM checker (zero external dependencies).

Provides:
- trace: IPC-2221 trace width calculation + IPC-2152 reference comparison
- via: Redundant parallel via count recommendation for current capacity
- via-pitch: Minimum legal center-to-center via pitch & L18 <=1.0mm return-via window
- clearance: IPC-2221 Table 6-1 minimum electrical spacing lookup
- ref-cmrr: Instrumentation amplifier REF pin impedance & CMRR degradation check (ADI <1 ohm)
- mounting-hole: ISO 7089 screw-head/washer keepout diameter check (M2/M2.5/M3/M4)
- dfm-check: JLCPCB 2-layer / 4-layer manufacturing capability & free-tier board size check
- drc-template: Ready-to-use DRC rule baseline (Markdown / JSON)
- self-test: Built-in verification suite
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from typing import Any

MIL_TO_MM = 0.0254
MM_TO_MIL = 1.0 / MIL_TO_MM
OZ_TO_MIL = 1.378  # 1 oz copper ~= 35 um ~= 1.378 mil

# IPC-2152 reference points from wiki.lceda.cn (PCB Toolkit V8.46, 25C ambient)
# Tuple format: (current_A, width_mil)
IPC2152_EXT_1OZ_10C = [
    (0.45, 4.0),
    (0.93, 12.0),
    (1.34, 22.0),
    (1.64, 31.0),
    (1.91, 40.0),
    (2.65, 70.0),
    (3.44, 109.0),
    (3.98, 140.0),
]

IPC2152_INT_05OZ_5C = [
    (0.42, 10.0),
    (0.87, 35.0),
    (1.28, 67.0),
    (1.77, 117.0),
]

# Via specs: (outer_pad_mil, inner_drill_mil, single_limit_A, derated_budget_A)
VIA_SPECS = {
    "20/10": (20.0, 10.0, 0.8, 0.40),
    "24/12": (24.0, 12.0, 1.0, 0.50),
    "32/16": (32.0, 16.0, 1.3, 0.65),
}

# IPC-2221 Table 6-1 brackets: (max_peak_V, B1_internal_mm, B2_ext_uncoated_mm, B4_ext_coated_mm)
IPC2221_CLEARANCE_TABLE = [
    (15.0, 0.05, 0.10, 0.05),
    (30.0, 0.05, 0.10, 0.05),
    (50.0, 0.10, 0.60, 0.13),
    (100.0, 0.10, 0.60, 0.13),
    (150.0, 0.20, 0.60, 0.40),
    (170.0, 0.20, 1.25, 0.40),
    (250.0, 0.20, 1.25, 0.40),
    (300.0, 0.20, 1.25, 0.40),
    (500.0, 0.25, 2.50, 0.80),
]


def _interp_ipc2152(table: list[tuple[float, float]], current_a: float) -> float | None:
    if current_a < table[0][0] or current_a > table[-1][0]:
        return None
    for idx in range(len(table) - 1):
        i0, w0 = table[idx]
        i1, w1 = table[idx + 1]
        if i0 <= current_a <= i1:
            if i1 == i0:
                return w0
            ratio = (current_a - i0) / (i1 - i0)
            return w0 + ratio * (w1 - w0)
    return table[-1][1]


def calc_trace_width(
    current_a: float,
    layer: str = "external",
    copper_oz: float = 1.0,
    temp_rise_c: float | None = None,
) -> dict[str, Any]:
    if current_a <= 0:
        raise ValueError("current must be > 0 A")
    if copper_oz <= 0:
        raise ValueError("copper_oz must be > 0")
    if layer not in ("external", "internal"):
        raise ValueError("layer must be 'external' or 'internal'")

    if temp_rise_c is None:
        temp_rise_c = 10.0 if layer == "external" else 5.0
    if temp_rise_c <= 0:
        raise ValueError("temp_rise must be > 0 C")

    k = 0.048 if layer == "external" else 0.024
    b = 0.44
    c = 0.725

    area_mil2 = (current_a / (k * (temp_rise_c**b))) ** (1.0 / c)
    thickness_mil = copper_oz * OZ_TO_MIL
    width_mil = area_mil2 / thickness_mil
    width_mm = width_mil * MIL_TO_MM

    ipc2152_mil: float | None = None
    ipc2152_note = "N/A (仅内置外层 1oz/10℃ 与内层 0.5oz/5℃ IPC-2152 参考表)"
    if layer == "external" and math.isclose(copper_oz, 1.0, rel_tol=1e-3) and math.isclose(temp_rise_c, 10.0, rel_tol=1e-3):
        ipc2152_mil = _interp_ipc2152(IPC2152_EXT_1OZ_10C, current_a)
        ipc2152_note = (
            f"IPC-2152 外层 1oz/10℃ 插值参考: {ipc2152_mil:.1f} mil ({ipc2152_mil * MIL_TO_MM:.3f} mm)"
            if ipc2152_mil is not None
            else "电流超出内置 IPC-2152 外层表范围 (0.45A–3.98A)，大电流请优先采用多边形覆铜或加厚铜厚"
        )
    elif layer == "internal" and math.isclose(copper_oz, 0.5, rel_tol=1e-3) and math.isclose(temp_rise_c, 5.0, rel_tol=1e-3):
        ipc2152_mil = _interp_ipc2152(IPC2152_INT_05OZ_5C, current_a)
        ipc2152_note = (
            f"IPC-2152 内层 0.5oz/5℃ 插值参考: {ipc2152_mil:.1f} mil ({ipc2152_mil * MIL_TO_MM:.3f} mm)"
            if ipc2152_mil is not None
            else "电流超出内置 IPC-2152 内层表范围 (0.42A–1.77A)，请改走外层宽铜皮或增加铜厚"
        )

    conservative_mil = max(width_mil, ipc2152_mil or 0.0)
    recommended_mil = max(6.0, math.ceil(conservative_mil / 2.0) * 2.0)

    advisories: list[str] = []
    if conservative_mil < 6.0:
        advisories.append("理论最小线宽小于 6 mil，工程推荐至少采用 6–10 mil 以提高良率。")
    if current_a >= 3.0:
        advisories.append("电流 >= 3 A：建议优先使用多边形覆铜区域、顶底双层并联或选用 2 oz 铜厚，并做温升验证。")

    return {
        "current_A": current_a,
        "layer": layer,
        "copper_oz": copper_oz,
        "temp_rise_C": temp_rise_c,
        "area_mil2": round(area_mil2, 2),
        "ipc2221_min_width_mil": round(width_mil, 2),
        "ipc2221_min_width_mm": round(width_mm, 3),
        "ipc2152_ref_width_mil": round(ipc2152_mil, 2) if ipc2152_mil is not None else None,
        "ipc2152_note": ipc2152_note,
        "recommended_width_mil": recommended_mil,
        "recommended_width_mm": round(recommended_mil * MIL_TO_MM, 3),
        "advisories": advisories,
    }


def calc_vias(current_a: float, via_size: str = "24/12") -> dict[str, Any]:
    if current_a <= 0:
        raise ValueError("current must be > 0 A")
    if via_size not in VIA_SPECS:
        raise ValueError(f"via_size must be one of {list(VIA_SPECS.keys())}")

    pad_mil, drill_mil, single_limit_a, derated_budget_a = VIA_SPECS[via_size]
    # Matches wiki.lceda.cn table for 24/12: <0.5A -> 1, 0.5-1A -> 2, 1-1.5A -> 3, etc.
    # For exact boundaries like 0.5A, 1.0A, use conservative >= boundary -> next tier if >= budget
    ratio = current_a / derated_budget_a
    if math.isclose(ratio, round(ratio), abs_tol=1e-9):
        # e.g. 0.5A sits on 0.5-1A boundary -> conservatively recommend 2 vias; 1.0A -> 2 vias
        count = max(1, int(round(ratio)) if current_a >= 1.0 else int(round(ratio)) + 1)
    else:
        count = max(1, math.ceil(ratio))

    pad_mm = pad_mil * MIL_TO_MM
    drill_mm = drill_mil * MIL_TO_MM
    annular_ring_mm = (pad_mm - drill_mm) / 2.0

    advisories: list[str] = []
    if drill_mm < 0.30:
        advisories.append("钻孔小于 0.30 mm：双面板免费打样建议改用 24/12 mil (0.6/0.3 mm) 以避免额外工艺费。")
    if count >= 2:
        advisories.append("并联过孔请均匀分布并在大电流地/电源覆铜上采用全连接（取消热焊盘）以降低热阻与压降。")

    return {
        "current_A": current_a,
        "via_size_mil": via_size,
        "pad_mm": round(pad_mm, 3),
        "drill_mm": round(drill_mm, 3),
        "annular_ring_mm": round(annular_ring_mm, 3),
        "single_via_limit_A": single_limit_a,
        "recommended_parallel_vias": count,
        "advisories": advisories,
    }


def calc_clearance(voltage_v: float, ac_rms: bool = False) -> dict[str, Any]:
    if voltage_v < 0:
        raise ValueError("voltage must be >= 0 V")
    peak_v = voltage_v * math.sqrt(2.0) if ac_rms else voltage_v

    if peak_v <= 500.0:
        b1 = b2 = b4 = 0.0
        bracket = ""
        prev = 0.0
        for max_v, c_b1, c_b2, c_b4 in IPC2221_CLEARANCE_TABLE:
            if peak_v <= max_v:
                b1, b2, b4 = c_b1, c_b2, c_b4
                bracket = f"{int(prev)}–{int(max_v)} V"
                break
            prev = max_v + 1
    else:
        excess = peak_v - 500.0
        b1 = 0.25 + 0.0025 * excess
        b2 = 2.50 + 0.0050 * excess
        b4 = 0.80 + 0.00305 * excess
        bracket = "> 500 V (线性外推)"

    advisories: list[str] = [
        "间距按相邻两条网络之间的最大峰值电位差计算，而非整板最高电压。",
    ]
    if peak_v > 60.0:
        advisories.append(
            "峰值电压 > 60 V：若产品涉及市电或需通过 UL / IEC 60664-1 / IEC 62368-1 安规认证，必须额外按污染等级与 CTI 校核更严格的爬电距离，必要时加开绝缘槽。"
        )

    return {
        "input_voltage_V": voltage_v,
        "is_ac_rms": ac_rms,
        "peak_voltage_V": round(peak_v, 2),
        "ipc2221_bracket": bracket,
        "B1_internal_mm": round(b1, 3),
        "B1_internal_mil": round(b1 * MM_TO_MIL, 2),
        "B2_external_uncoated_mm": round(b2, 3),
        "B2_external_uncoated_mil": round(b2 * MM_TO_MIL, 2),
        "B4_external_coated_mm": round(b4, 3),
        "B4_external_coated_mil": round(b4 * MM_TO_MIL, 2),
        "advisories": advisories,
    }


def calc_via_pitch(
    via_drill_mm: float = 0.30,
    via_pad_mm: float = 0.60,
    copper_clr_mil: float = 6.0,
    hole_wall_clr_mm: float = 0.254,
    l18_limit_mm: float = 1.00,
) -> dict[str, Any]:
    """Calculate minimum legal diff-net via center-to-center pitch and L18 <=1.0mm companion return-via window."""
    if via_drill_mm <= 0 or via_pad_mm <= via_drill_mm:
        raise ValueError("via_pad_mm must be > via_drill_mm > 0")
    copper_clr_mm = copper_clr_mil * MIL_TO_MM
    min_by_copper = via_pad_mm + copper_clr_mm
    min_by_hole = via_drill_mm + hole_wall_clr_mm
    min_center_mm = max(min_by_copper, min_by_hole)
    feasible_l18 = min_center_mm <= l18_limit_mm
    rec_min_mm = round(min_center_mm + 0.02, 3)
    rec_max_mm = round(min(l18_limit_mm - 0.02, max(rec_min_mm + 0.08, l18_limit_mm - 0.02)), 3)
    return {
        "via_drill_mm": via_drill_mm,
        "via_pad_mm": via_pad_mm,
        "copper_clearance_mm": round(copper_clr_mm, 4),
        "hole_wall_clearance_mm": hole_wall_clr_mm,
        "min_center_by_copper_mm": round(min_by_copper, 4),
        "min_center_by_hole_wall_mm": round(min_by_hole, 4),
        "min_legal_diff_net_pitch_mm": round(min_center_mm, 4),
        "l18_limit_mm": l18_limit_mm,
        "l18_window_feasible": feasible_l18,
        "recommended_l18_ring_mm": [rec_min_mm, rec_max_mm] if feasible_l18 else None,
    }


# ISO 7089 standard mounting hole & washer keepout specs: (drill_mm, head_mm, washer_od_mm, rec_keepout_mm)
MOUNTING_HOLE_SPECS = {
    "M2": (2.2, 4.0, 5.0, 6.0),
    "M2.5": (2.7, 4.8, 6.0, 7.0),
    "M3": (3.2, 6.0, 7.0, 8.0),
    "M4": (4.3, 7.6, 9.0, 10.0),
}


def calc_ref_cmrr(
    r_series_ohm: float = 0.0,
    trace_length_mm: float = 0.0,
    trace_width_mm: float = 0.254,
    copper_oz: float = 1.0,
    r_internal_ohm: float = 14000.0,
    channels_shared: int = 1,
) -> dict[str, Any]:
    """Calculate In-Amp REF pin source impedance (external R + copper trace) & CMRR degradation (ADI < 1 ohm rule)."""
    if r_series_ohm < 0 or trace_length_mm < 0 or trace_width_mm <= 0 or r_internal_ohm <= 0:
        raise ValueError("invalid resistance or trace geometry")
    # Copper resistivity ~1.724e-8 ohm*m = 0.01724 ohm*mm^2/m -> per mm: 0.01724e-3 ohm*mm
    t_mm = copper_oz * 0.035
    r_trace_ohm = (1.724e-5 * trace_length_mm) / (trace_width_mm * t_mm) if trace_length_mm > 0 else 0.0
    r_total_ohm = r_series_ohm + r_trace_ohm
    # Effective mismatch on internal subtractor resistor string: CMRR_limit ~= 20*log10(R_int / R_total)
    cmrr_limit_db = 20.0 * math.log10(r_internal_ohm / r_total_ohm) if r_total_ohm > 1e-6 else 140.0
    status = "PASS" if r_total_ohm < 1.0 else ("WARN" if r_total_ohm <= 2.0 else "FAIL")
    advisories: list[str] = []
    if r_total_ohm >= 1.0:
        advisories.append(
            f"REF 源阻抗 {r_total_ohm:.3f} Ω 超过 ADI 推荐上限 (< 1.0 Ω)，仪表放大器 CMRR 上限被拉低至约 {cmrr_limit_db:.1f} dB！"
        )
    if r_series_ohm >= 1.0:
        advisories.append(
            "严禁在缓冲运放反馈环外直接串联隔离电阻驱动 REF！驱动容性负载时须改用环内双反馈补偿（In-the-Loop Dual Feedback）。"
        )
    if channels_shared > 1 and r_total_ohm > 0.2:
        advisories.append(
            f"{channels_shared} 个通道共享同一 REF 阻抗路径（{r_total_ohm:.2f} Ω），会引发通道间串扰，须改为宽线星形拓扑或每通道独立缓冲。"
        )
    return {
        "r_series_ohm": round(r_series_ohm, 4),
        "r_trace_ohm": round(r_trace_ohm, 4),
        "r_total_ref_ohm": round(r_total_ohm, 4),
        "adi_limit_ohm": 1.0,
        "r_internal_ohm": r_internal_ohm,
        "cmrr_ceiling_dB": round(cmrr_limit_db, 1),
        "channels_shared": channels_shared,
        "status": status,
        "advisories": advisories,
    }


def calc_mounting_hole(size: str = "M3", actual_keepout_diameter_mm: float | None = None) -> dict[str, Any]:
    key = size.upper()
    if key not in MOUNTING_HOLE_SPECS:
        raise ValueError(f"size must be one of {list(MOUNTING_HOLE_SPECS.keys())}")
    drill, head, washer, rec_ko = MOUNTING_HOLE_SPECS[key]
    status = "INFO"
    detail = f"按 ISO 7089 {key} 垫片外径 {washer:.1f} mm，建议铜皮/器件禁布圆直径 >= {rec_ko:.1f} mm（半径 >= {rec_ko/2:.2f} mm）。"
    if actual_keepout_diameter_mm is not None:
        if actual_keepout_diameter_mm < washer - 1e-6:
            status = "FAIL"
            detail = f"实测禁布直径 {actual_keepout_diameter_mm:.2f} mm 小于 ISO 7089 垫片外径 {washer:.1f} mm，锁螺丝会压伤阻焊/导致短路！"
        elif actual_keepout_diameter_mm < rec_ko - 1e-6:
            status = "WARN"
            detail = f"实测禁布直径 {actual_keepout_diameter_mm:.2f} mm 略大于垫片（{washer:.1f} mm）但小于推荐裕量 {rec_ko:.1f} mm。"
        else:
            status = "PASS"
            detail = f"实测禁布直径 {actual_keepout_diameter_mm:.2f} mm 满足 >= {rec_ko:.1f} mm 安全要求。"
    return {
        "screw_size": key,
        "drill_mm": drill,
        "screw_head_mm": head,
        "iso7089_washer_od_mm": washer,
        "recommended_keepout_diameter_mm": rec_ko,
        "recommended_keepout_radius_mm": round(rec_ko / 2.0, 2),
        "actual_keepout_diameter_mm": actual_keepout_diameter_mm,
        "status": status,
        "detail": detail,
    }


I2C_MODE_TR_MAX_NS = {
    "standard": 1000.0,   # 100 kHz (NXP UM10204)
    "fast": 300.0,        # 400 kHz
    "fast_plus": 120.0,   # 1 MHz
}


def calc_i2c_pullup(
    vdd: float = 3.3,
    cb_pf: float = 100.0,
    mode: str = "fast",
    vol_max: float = 0.4,
    iol_ma: float = 3.0,
) -> dict[str, Any]:
    """Calculate NXP UM10204 I2C pull-up resistance lower & upper bounds."""
    if vdd <= vol_max or cb_pf <= 0 or iol_ma <= 0:
        raise ValueError("vdd must exceed vol_max and cb_pf, iol_ma must be positive")
    if mode not in I2C_MODE_TR_MAX_NS:
        raise ValueError(f"mode must be one of {list(I2C_MODE_TR_MAX_NS.keys())}")
    tr_max_ns = I2C_MODE_TR_MAX_NS[mode]
    rp_min_ohm = (vdd - vol_max) / (iol_ma * 1e-3)
    rp_max_ohm = (tr_max_ns * 1e-9) / (0.8473 * (cb_pf * 1e-12))
    feasible = rp_min_ohm < rp_max_ohm
    e24_rec = None
    if feasible:
        geom_mid = math.sqrt(rp_min_ohm * rp_max_ohm)
        std_vals = [1000, 1200, 1500, 1800, 2200, 2700, 3300, 3900, 4700, 5600, 6800, 8200, 10000]
        candidates = [v for v in std_vals if rp_min_ohm <= v <= rp_max_ohm]
        e24_rec = min(candidates, key=lambda v: abs(v - geom_mid)) if candidates else round(geom_mid, 0)
    return {
        "vdd_V": vdd,
        "mode": mode,
        "bus_capacitance_pF": cb_pf,
        "tr_max_ns": tr_max_ns,
        "rp_min_ohm": round(rp_min_ohm, 1),
        "rp_max_ohm": round(rp_max_ohm, 1),
        "window_feasible": feasible,
        "recommended_e24_ohm": e24_rec,
        "status": "PASS" if feasible else "FAIL",
        "note": (
            f"合法上拉窗口 [{rp_min_ohm:.0f} Ω, {rp_max_ohm:.0f} Ω]，推荐 {e24_rec} Ω（若挂多个自带上拉的模块，须核算并联等效阻值 >= {rp_min_ohm:.0f} Ω）。"
            if feasible
            else f"无可行阻值窗口！Rp_min ({rp_min_ohm:.0f} Ω) >= Rp_max ({rp_max_ohm:.0f} Ω)，须降低总线电容 Cb、改用 20 mA Fast-Mode+ 缓冲器或降频。"
        ),
    }


def calc_buck_inductor(
    vin: float,
    vout: float,
    iout: float,
    fsw_khz: float = 500.0,
    ripple_ratio: float = 0.30,
) -> dict[str, Any]:
    """Calculate synchronous/asynchronous Buck inductor value, ripple, peak current, and min Isat."""
    if vin <= vout or vout <= 0 or iout <= 0 or fsw_khz <= 0 or not (0.05 <= ripple_ratio <= 0.8):
        raise ValueError("require vin > vout > 0, iout > 0, fsw_khz > 0, 0.05 <= ripple_ratio <= 0.8")
    duty = vout / vin
    delta_il = ripple_ratio * iout
    fsw_hz = fsw_khz * 1e3
    l_h = (vout * (1.0 - duty)) / (fsw_hz * delta_il)
    l_uh = l_h * 1e6
    i_peak = iout + delta_il / 2.0
    i_rms = math.sqrt(iout ** 2 + (delta_il ** 2) / 12.0)
    i_sat_min = 1.35 * i_peak
    return {
        "vin_V": vin,
        "vout_V": vout,
        "duty_cycle": round(duty, 4),
        "iout_A": iout,
        "fsw_kHz": fsw_khz,
        "ripple_ratio": ripple_ratio,
        "delta_iL_A": round(delta_il, 3),
        "calculated_L_uH": round(l_uh, 2),
        "i_peak_A": round(i_peak, 3),
        "i_rms_A": round(i_rms, 3),
        "min_Isat_A_1p35x": round(i_sat_min, 3),
        "note": f"推荐选取最接近标准感值 >= {l_uh:.1f} uH，且饱和电流 Isat >= {i_sat_min:.2f} A、温升电流 Irms >= {1.2 * i_rms:.2f} A。",
    }


def calc_xcap_bleeder(
    cx_uf: float = 0.47,
    vac_rms: float = 265.0,
    t_sec: float = 2.0,
    vsafe_v: float = 60.0,
    max_vpk_per_res: float = 150.0,
) -> dict[str, Any]:
    """Calculate IEC 62368-1 X-capacitor discharge bleeder resistance, series resistor split, and power."""
    if cx_uf <= 0 or vac_rms <= 0 or t_sec <= 0 or vsafe_v <= 0 or max_vpk_per_res <= 0:
        raise ValueError("all inputs must be positive")
    v_peak = vac_rms * math.sqrt(2.0)
    if v_peak <= vsafe_v:
        raise ValueError("vac peak must exceed vsafe_v")
    cx_f = cx_uf * 1e-6
    r_max_ohm = t_sec / (cx_f * math.log(v_peak / vsafe_v))
    # Recommended conservative 80% of max resistance (accounts for +20% X-cap tolerance)
    r_design_ohm = 0.80 * r_max_ohm
    min_series_count = max(2, math.ceil(v_peak / max_vpk_per_res))
    r_each_kohm = (r_design_ohm / min_series_count) / 1e3
    p_total_w = (vac_rms ** 2) / r_design_ohm
    p_each_w = p_total_w / min_series_count
    v_each_pk = v_peak / min_series_count
    return {
        "cx_uF": cx_uf,
        "vac_rms_V": vac_rms,
        "v_peak_V": round(v_peak, 1),
        "discharge_time_s": t_sec,
        "v_safe_V": vsafe_v,
        "r_bleeder_max_kOhm": round(r_max_ohm / 1e3, 1),
        "r_bleeder_design_80pct_kOhm": round(r_design_ohm / 1e3, 1),
        "min_series_resistors": min_series_count,
        "each_resistor_kOhm": round(r_each_kohm, 1),
        "v_peak_per_resistor_V": round(v_each_pk, 1),
        "power_total_mW": round(p_total_w * 1e3, 1),
        "power_per_resistor_mW": round(p_each_w * 1e3, 1),
        "note": f"至少串联 {min_series_count} 颗 1206 (>=200V) 电阻，每颗约 {r_each_kohm:.0f} kΩ，单颗承压 {v_each_pk:.1f} Vpk、稳态功耗 {p_each_w*1e3:.1f} mW（需留 >=2x 功率余量）。",
    }


def calc_diff_cmrr(gain: float = 1.0, tol_pct: float = 0.1) -> dict[str, Any]:
    """Calculate worst-case CMRR floor of a 4-resistor difference amplifier due to resistor tolerance."""
    if gain <= 0 or tol_pct <= 0:
        raise ValueError("gain and tol_pct must be positive")
    t = tol_pct / 100.0
    cmrr_worst_db = 20.0 * math.log10((gain + 1.0) / (4.0 * t))
    cmrr_rss_db = 20.0 * math.log10((gain + 1.0) / (2.0 * t))
    return {
        "gain_V_per_V": gain,
        "resistor_tolerance_pct": tol_pct,
        "worst_case_cmrr_dB": round(cmrr_worst_db, 1),
        "typical_rss_cmrr_dB": round(cmrr_rss_db, 1),
        "recommendation": (
            "满足一般差分检测；若需 >75 dB CMRR 请改用激光修调电阻网络（如 LT5400 0.01%）或集成仪表放大器。"
            if cmrr_worst_db >= 50.0
            else "警告：电阻容差已将最坏 CMRR 锁死在 <50 dB！至少升级至 0.1% 薄膜电阻或改用集成仪表放大器。"
        ),
    }


def calc_sar_rc(
    bits: int = 16,
    csh_pf: float = 45.0,
    tacq_ns: float = 400.0,
    cfilt_mult: float = 20.0,
) -> dict[str, Any]:
    """Calculate SAR ADC charge-kickback RC filter bounds for < 0.5 LSB settling."""
    if bits < 8 or bits > 24 or csh_pf <= 0 or tacq_ns <= 0 or cfilt_mult < 10.0:
        raise ValueError("invalid SAR ADC parameters (require 8<=bits<=24, cfilt_mult>=10)")
    cfilt_pf = cfilt_mult * csh_pf
    k_tau = math.log(2.0 ** (bits + 1))
    rfilt_max_ohm = (tacq_ns * 1e-9) / (k_tau * (cfilt_pf * 1e-12))
    fc_mhz = 1.0 / (2.0 * math.pi * rfilt_max_ohm * (cfilt_pf * 1e-12)) / 1e6
    return {
        "adc_bits": bits,
        "c_sh_pF": csh_pf,
        "t_acq_ns": tacq_ns,
        "settling_time_constants_K": round(k_tau, 2),
        "recommended_Cfilt_pF": round(cfilt_pf, 1),
        "max_Rfilt_ohm": round(rfilt_max_ohm, 1),
        "corner_freq_MHz": round(fc_mhz, 2),
        "dielectric": "C0G / NP0 (mandatory)",
        "note": f"选 Cfilt >= {cfilt_pf:.0f} pF (C0G/NP0) 且 Rfilt <= {rfilt_max_ohm:.1f} Ω（确保 {tacq_ns:.0f} ns 内建立至 <0.5 LSB @ {bits}-bit），同时核查驱动运放对 {cfilt_pf:.0f} pF 容性负载的相位裕度。",
    }


def calc_pdn_ztarget(
    vrail: float = 1.35,
    ripple_pct: float = 5.0,
    imax_a: float = 1.4,
    di_factor: float = 0.5,
    c_big_uf: float = 10.0,
    c_small_uf: float = 0.1,
    l_loop_big_nh: float = 1.2,
    l_loop_small_nh: float = 0.6,
    esr_big_mohm: float = 10.0,
    esr_small_mohm: float = 15.0,
) -> dict[str, Any]:
    """Calculate PDN target impedance (TI SPRABJ7 Eq. 3) & exact parallel MLCC anti-resonance peak."""
    if vrail <= 0 or ripple_pct <= 0 or imax_a <= 0 or di_factor <= 0:
        raise ValueError("vrail, ripple_pct, imax_a, di_factor must be positive")
    if c_big_uf <= 0 or c_small_uf <= 0 or l_loop_big_nh <= 0 or l_loop_small_nh <= 0:
        raise ValueError("capacitance and loop inductance must be positive")
    delta_v = vrail * (ripple_pct / 100.0)
    delta_i = di_factor * imax_a
    z_target_ohm = delta_v / delta_i
    z_target_mohm = z_target_ohm * 1e3

    c1 = c_big_uf * 1e-6
    c2 = c_small_uf * 1e-6
    l1 = l_loop_big_nh * 1e-9
    l2 = l_loop_small_nh * 1e-9
    r1 = esr_big_mohm * 1e-3
    r2 = esr_small_mohm * 1e-3

    f_srf_big_mhz = 1.0 / (2.0 * math.pi * math.sqrt(l1 * c1)) / 1e6
    f_srf_small_mhz = 1.0 / (2.0 * math.pi * math.sqrt(l2 * c2)) / 1e6
    c_eq = (c1 * c2) / (c1 + c2)
    f_anti_mhz = 1.0 / (2.0 * math.pi * math.sqrt((l1 + l2) * c_eq)) / 1e6

    # Exact complex parallel impedance sweep strictly between f_srf_big and f_srf_small (the parallel anti-resonance band)
    f_lo_srf = min(f_srf_big_mhz, f_srf_small_mhz) * 1e6
    f_hi_srf = max(f_srf_big_mhz, f_srf_small_mhz) * 1e6
    if f_hi_srf > f_lo_srf * 1.05:
        f_lo = f_lo_srf * 1.02
        f_hi = f_hi_srf * 0.98
    else:
        f_lo = f_lo_srf * 0.9
        f_hi = f_hi_srf * 1.1
    peak_z_ohm = 0.0
    peak_f_hz = f_anti_mhz * 1e6
    steps = 400
    log_lo, log_hi = math.log10(max(f_lo, 1e3)), math.log10(max(f_hi, 1e4))
    for k in range(steps + 1):
        f = 10.0 ** (log_lo + (log_hi - log_lo) * k / steps)
        w = 2.0 * math.pi * f
        z1 = complex(r1, w * l1 - 1.0 / (w * c1))
        z2 = complex(r2, w * l2 - 1.0 / (w * c2))
        z_par = (z1 * z2) / (z1 + z2)
        mag = abs(z_par)
        if mag > peak_z_ohm:
            peak_z_ohm = mag
            peak_f_hz = f

    peak_z_mohm = peak_z_ohm * 1e3
    status = "PASS" if peak_z_mohm <= z_target_mohm else ("WARN" if peak_z_mohm <= 2.0 * z_target_mohm else "FAIL")
    return {
        "vrail_V": vrail,
        "ripple_pct": ripple_pct,
        "delta_I_A": round(delta_i, 3),
        "z_target_mOhm": round(z_target_mohm, 2),
        "dc_ir_drop_limit_no_sense_mV": round(vrail * 0.01 * 1e3, 1),
        "dc_ir_drop_limit_remote_sense_mV": round(vrail * 0.025 * 1e3, 1),
        "f_srf_big_MHz": round(f_srf_big_mhz, 2),
        "f_srf_small_MHz": round(f_srf_small_mhz, 2),
        "f_anti_resonance_MHz": round(peak_f_hz / 1e6, 2),
        "z_anti_peak_mOhm": round(peak_z_mohm, 1),
        "status": status,
        "note": (
            f"目标阻抗 Z_target={z_target_mohm:.1f} mΩ；并联组合 ({c_big_uf}uF || {c_small_uf}uF) 在 {peak_f_hz/1e6:.2f} MHz 处产生反谐振尖峰 {peak_z_mohm:.1f} mΩ。"
            + (
                " 反谐振峰受控，满足目标阻抗。"
                if status == "PASS"
                else " 反谐振尖峰超出 Z_target！建议增加中间值/同值多颗并联、选用受控 ESR 阻尼电容（聚合物或 50-100 mΩ 阻尼支路）或缩减过孔回路电感 L_loop。"
            )
        ),
    }


def calc_snubber_rc(
    f0_mhz: float,
    vbus_v: float,
    fsw_khz: float,
    c_oss_pf: float | None = None,
    f1_mhz: float | None = None,
    c_test_pf: float | None = None,
    c_mult: float = 3.0,
) -> dict[str, Any]:
    """Calculate switch-node RC snubber via TI SLPA010 (Coss) or 2-frequency test-cap shift method (f0 -> f1)."""
    if f0_mhz <= 0 or vbus_v <= 0 or fsw_khz <= 0 or c_mult <= 0:
        raise ValueError("f0_mhz, vbus_v, fsw_khz, c_mult must be positive")
    f0_hz = f0_mhz * 1e6
    if f1_mhz is not None and c_test_pf is not None:
        if f1_mhz <= 0 or f1_mhz >= f0_mhz or c_test_pf <= 0:
            raise ValueError("require 0 < f1_mhz < f0_mhz and c_test_pf > 0")
        method = "2-frequency test-cap shift (f0 -> f1)"
        cp_f = (c_test_pf * 1e-12) / ((f0_mhz / f1_mhz) ** 2 - 1.0)
    elif c_oss_pf is not None and c_oss_pf > 0:
        method = "TI SLPA010 (Sync-FET Coss @ Vin)"
        cp_f = c_oss_pf * 1e-12
    else:
        raise ValueError("provide either (--c-oss-pf) or (--f1-mhz and --c-test-pf)")

    lp_h = 1.0 / (((2.0 * math.pi * f0_hz) ** 2) * cp_f)
    z0_ohm = math.sqrt(lp_h / cp_f)
    r_slpa010_ohm = 0.5 * z0_ohm  # TI SLPA010 parallel-LCR critical damping (1 / (4*pi*f0*Cp))
    c_snub_f = c_mult * cp_f
    p_single_edge_w = 0.5 * c_snub_f * (vbus_v ** 2) * (fsw_khz * 1e3)
    p_full_cycle_w = 2.0 * p_single_edge_w
    return {
        "method": method,
        "f0_ringing_MHz": f0_mhz,
        "extracted_Cp_pF": round(cp_f * 1e12, 1),
        "extracted_Lp_nH": round(lp_h * 1e9, 2),
        "tank_Z0_ohm": round(z0_ohm, 2),
        "r_snub_series_Z0_ohm": round(z0_ohm, 2),
        "r_snub_SLPA010_halfZ0_ohm": round(r_slpa010_ohm, 2),
        "c_snub_pF": round(c_snub_f * 1e12, 1),
        "power_single_edge_W": round(p_single_edge_w, 3),
        "power_full_cycle_W": round(p_full_cycle_w, 3),
        "min_resistor_rating_W_2x": round(2.0 * p_full_cycle_w, 3),
        "dielectric": "C0G / NP0 >= 2x Vbus (mandatory; never X7R)",
        "note": f"选 C_snub≈{c_snub_f*1e12:.0f} pF (C0G/NP0, 耐压>={2*vbus_v:.0f}V) + R_snub∈[{r_slpa010_ohm:.1f}, {z0_ohm:.1f}] Ω；全周期功耗 {p_full_cycle_w:.2f} W，电阻须按 >={2*p_full_cycle_w:.2f} W 选型（可如 MPPT-2420-HC 用两颗电阻并联均摊功率）。",
    }


def calc_precharge_rc(
    vbus_v: float,
    cbus_uf: float,
    r_pre_ohm: float | None = None,
    target_95pct_ms: float | None = None,
) -> dict[str, Any]:
    """Calculate BMS / DC-Link anti-spark pre-charge resistor, 3*tau time, pulse energy, and peak power."""
    if vbus_v <= 0 or cbus_uf <= 0:
        raise ValueError("vbus_v and cbus_uf must be positive")
    c_f = cbus_uf * 1e-6
    if r_pre_ohm is None:
        if target_95pct_ms is None or target_95pct_ms <= 0:
            raise ValueError("provide either --r-pre-ohm or --target-ms")
        r_pre_ohm = (target_95pct_ms * 1e-3) / (3.0 * c_f)
    elif r_pre_ohm <= 0:
        raise ValueError("r_pre_ohm must be positive")

    tau_ms = r_pre_ohm * c_f * 1e3
    t_95_ms = 3.0 * tau_ms
    t_98_ms = 4.0 * tau_ms
    i_peak_a = vbus_v / r_pre_ohm
    energy_j = 0.5 * c_f * (vbus_v ** 2)
    p_peak_w = (vbus_v ** 2) / r_pre_ohm
    p_avg_3tau_w = energy_j / max(t_95_ms * 1e-3, 1e-6)
    return {
        "vbus_V": vbus_v,
        "cbus_uF": cbus_uf,
        "r_precharge_ohm": round(r_pre_ohm, 2),
        "tau_ms": round(tau_ms, 1),
        "t_95pct_3tau_ms": round(t_95_ms, 1),
        "t_98pct_4tau_ms": round(t_98_ms, 1),
        "i_peak_A": round(i_peak_a, 2),
        "pulse_energy_J": round(energy_j, 3),
        "p_peak_instant_W": round(p_peak_w, 1),
        "p_avg_over_3tau_W": round(p_avg_3tau_w, 2),
        "note": f"预充至 95% Vbus 需 {t_95_ms:.0f} ms，单次脉冲能量 {energy_j:.2f} J、瞬态峰值功率 {p_peak_w:.0f} W（峰值电流 {i_peak_a:.2f} A）——必须选用抗浪涌线绕/厚膜脉冲电阻并核对单脉冲 I²t / 能量降额曲线，严禁普通 0805 贴片电阻！",
    }


def calc_battery_life(
    capacity_mah: float = 1000.0,
    vbat_v: float = 3.7,
    i_active_ma: float = 20.0,
    duty_pct: float = 1.0,
    i_sleep_ua: float = 15.0,
    ldo_iq_ua: float = 5.0,
    charger_iq_ua: float = 10.0,
    r_div_top_kohm: float | None = None,
    r_div_bot_kohm: float | None = None,
    usable_factor: float = 0.85,
) -> dict[str, Any]:
    """Calculate 1S-6S Li-Ion/LiPo runtime and catch passive voltage-divider / LDO Iq sleep-leakage traps."""
    if capacity_mah <= 0 or vbat_v <= 0 or i_active_ma < 0 or not (0.0 <= duty_pct <= 100.0):
        raise ValueError("invalid battery capacity, voltage, or duty cycle")
    i_div_ua = 0.0
    if r_div_top_kohm is not None and r_div_bot_kohm is not None:
        if r_div_top_kohm + r_div_bot_kohm <= 0:
            raise ValueError("divider sum must be positive")
        i_div_ua = (vbat_v / ((r_div_top_kohm + r_div_bot_kohm) * 1e3)) * 1e6

    sleep_total_ua = i_sleep_ua + ldo_iq_ua + charger_iq_ua + i_div_ua
    duty = duty_pct / 100.0
    i_avg_ma = duty * i_active_ma + (1.0 - duty) * (sleep_total_ua / 1e3)
    usable_mah = capacity_mah * usable_factor
    hours = usable_mah / max(i_avg_ma, 1e-6)
    days = hours / 24.0
    div_share_pct = round(100.0 * i_div_ua / max(sleep_total_ua, 1e-6), 1)
    status = "PASS"
    if i_div_ua > 0 and div_share_pct >= 50.0:
        status = "FAIL"
    elif i_div_ua > 0 and div_share_pct >= 25.0:
        status = "WARN"
    return {
        "capacity_mAh": capacity_mah,
        "usable_mAh_85pct": round(usable_mah, 1),
        "vbat_V": vbat_v,
        "i_divider_leakage_uA": round(i_div_ua, 1),
        "i_sleep_total_uA": round(sleep_total_ua, 1),
        "divider_share_of_sleep_pct": div_share_pct,
        "i_avg_mA": round(i_avg_ma, 4),
        "estimated_runtime_hours": round(hours, 1),
        "estimated_runtime_days": round(days, 1),
        "status": status,
        "note": (
            f"休眠总漏流 {sleep_total_ua:.1f} µA（分压电阻占 {div_share_pct}% = {i_div_ua:.1f} µA），综合续航约 {days:.1f} 天。"
            + (
                ""
                if status == "PASS"
                else " 警告：常挂电池分压电阻漏流过高！须改用高阻分压（>=1 MΩ 配 100 nF 电荷桶）或加 PMOS/负载开关按需使能采样！"
            )
        ),
    }


def calc_stencil_ratio(
    length_mm: float,
    width_mm: float,
    thickness_mm: float = 0.12,
    shape: str = "rect",
) -> dict[str, Any]:
    """Calculate IPC-7525 / TI SLUA271C stencil aperture area ratio (>=0.66 laser, >=0.57 nickel) & aspect ratio."""
    if length_mm <= 0 or width_mm <= 0 or thickness_mm <= 0:
        raise ValueError("length_mm, width_mm, thickness_mm must be positive")
    if shape not in ("rect", "circle"):
        raise ValueError("shape must be 'rect' or 'circle'")
    if shape == "circle":
        d = min(length_mm, width_mm)
        area_ratio = d / (4.0 * thickness_mm)
        aspect_ratio = d / thickness_mm
        max_t_066 = d / (4.0 * 0.66)
    else:
        area_ratio = (length_mm * width_mm) / (2.0 * thickness_mm * (length_mm + width_mm))
        aspect_ratio = min(length_mm, width_mm) / thickness_mm
        max_t_066 = (length_mm * width_mm) / (2.0 * 0.66 * (length_mm + width_mm))

    if area_ratio >= 0.66 and aspect_ratio >= 1.5:
        status = "PASS"
        verdict = f"标准激光不锈钢钢网 ({thickness_mm:.2f} mm) 脱模良好（AR={area_ratio:.2f} >= 0.66, Aspect={aspect_ratio:.2f} >= 1.5）。"
    elif area_ratio >= 0.57:
        status = "WARN"
        verdict = f"激光钢网脱模临界（AR={area_ratio:.2f} < 0.66）！建议减薄钢网至 <= {max_t_066:.3f} mm、做局部阶梯减薄（Step-Down）或选用电铸镍钢网（下限 0.57）。"
    else:
        status = "FAIL"
        verdict = f"锡膏严重黏壁少锡风险（AR={area_ratio:.2f} < 0.57）！必须改用 <= {max_t_066:.3f} mm 钢网或局部阶梯减薄钢网（Step Stencil），并升级 Type 4 细锡膏！"
    return {
        "shape": shape,
        "aperture_mm": f"{length_mm:.3f} x {width_mm:.3f}",
        "stencil_thickness_mm": thickness_mm,
        "area_ratio": round(area_ratio, 3),
        "aspect_ratio": round(aspect_ratio, 2),
        "ipc7525_laser_min_ar": 0.66,
        "ti_slua271_electroform_min_ar": 0.57,
        "max_thickness_for_ar066_mm": round(max_t_066, 3),
        "status": status,
        "note": verdict,
    }


def calc_panel_util(
    board_w_mm: float,
    board_h_mm: float,
    nx: int = 2,
    ny: int = 2,
    method: str = "vcut",
    rail_mm: float = 5.0,
    rail_sides: int = 2,
) -> dict[str, Any]:
    """Calculate SMT panelization dimensions, utilization %, and JLCPCB / V-Cut / Mouse-Bite DFA compliance."""
    if board_w_mm <= 0 or board_h_mm <= 0 or nx < 1 or ny < 1 or rail_mm < 0:
        raise ValueError("invalid panel dimensions or counts")
    if method not in ("vcut", "mouse_bite"):
        raise ValueError("method must be 'vcut' or 'mouse_bite'")
    if rail_sides not in (0, 2, 4):
        raise ValueError("rail_sides must be 0, 2, or 4")

    gap_mm = 0.0 if method == "vcut" else 2.0
    arr_w = nx * board_w_mm + (nx - 1) * gap_mm
    arr_h = ny * board_h_mm + (ny - 1) * gap_mm
    if rail_sides == 0:
        pan_w, pan_h = arr_w, arr_h
    elif rail_sides == 2:
        # Place breakaway rails on the two longest edges for SMT conveyor stability
        if arr_w >= arr_h:
            pan_w, pan_h = arr_w, arr_h + 2.0 * rail_mm
        else:
            pan_w, pan_h = arr_w + 2.0 * rail_mm, arr_h
    else:
        pan_w, pan_h = arr_w + 2.0 * rail_mm, arr_h + 2.0 * rail_mm

    util_pct = 100.0 * (nx * ny * board_w_mm * board_h_mm) / max(pan_w * pan_h, 1e-6)
    advisories = []
    status = "PASS"
    if pan_w > 300.0 or pan_h > 300.0:
        status = "FAIL"
        advisories.append(f"拼板尺寸 {pan_w:.1f}x{pan_h:.1f} mm 超出常规 SMT 拼板上限 (300x300 mm)，易过炉下垂变形！")
    elif pan_w < 70.0 or pan_h < 70.0:
        status = "WARN"
        advisories.append(f"拼板尺寸 {pan_w:.1f}x{pan_h:.1f} mm 小于 70x70 mm 常规贴片最小夹持宽度，建议增大拼板阵列。")
    if rail_sides > 0 and rail_mm < 5.0:
        advisories.append(f"工艺边宽度 {rail_mm:.1f} mm < 5.0 mm，贴片机轨道夹持与 3.0 mm 定位孔/Mark 点空间紧张。")
    if method == "vcut":
        advisories.append("V-Cut 规则：残厚约 1/3 板厚；铜距 V-Cut >= 0.4–0.6 mm；>=0805 MLCC 距 V-Cut >= 2.0–3.0 mm 且长边平行于 V-Cut！")
    else:
        advisories.append("邮票孔规则：钻孔 0.5–0.8 mm、孔边间距 0.35–0.4 mm、铣槽 2.0 mm；连接桥严禁正对 MLCC 或脆弱晶振！")
    return {
        "method": method,
        "array": f"{nx} x {ny} ({nx * ny} boards)",
        "board_mm": f"{board_w_mm:.1f} x {board_h_mm:.1f}",
        "inter_board_gap_mm": gap_mm,
        "rail_mm": rail_mm,
        "rail_sides": rail_sides,
        "panel_w_mm": round(pan_w, 2),
        "panel_h_mm": round(pan_h, 2),
        "area_utilization_pct": round(util_pct, 1),
        "status": status,
        "advisories": advisories,
    }


def calc_crystal_cl(
    cl_pf: float,
    cstray_pf: float = 4.5,
    c1_pf: float | None = None,
    c2_pf: float | None = None,
    freq_mhz: float | None = None,
    esr_ohm: float | None = None,
    c0_pf: float = 3.0,
    gm_ma_v: float | None = None,
) -> dict[str, Any]:
    """Verify ST AN2867 crystal load capacitance C_L1/C_L2 & optional gm_crit startup gain margin."""
    if cl_pf <= 0 or cstray_pf < 0:
        raise ValueError("cl_pf must be positive and cstray_pf non-negative")
    req_each = max(0.0, 2.0 * (cl_pf - cstray_pf))
    e12_pf = [4.7, 5.6, 6.8, 8.2, 10.0, 12.0, 15.0, 18.0, 20.0, 22.0, 27.0, 30.0, 33.0, 39.0, 47.0]
    nearest_std = min(e12_pf, key=lambda x: abs(x - req_each))

    res: dict[str, Any] = {
        "rated_CL_pF": cl_pf,
        "assumed_Cstray_pF": cstray_pf,
        "ideal_C1_C2_each_pF": round(req_each, 2),
        "recommended_C0G_pF": nearest_std,
    }
    status = "PASS"
    notes: list[str] = []

    if c1_pf is not None:
        c2_val = c1_pf if c2_pf is None else c2_pf
        if c1_pf <= 0 or c2_val <= 0:
            raise ValueError("c1_pf and c2_pf must be positive")
        cl_eff = (c1_pf * c2_val) / (c1_pf + c2_val) + cstray_pf
        err_pct = 100.0 * (cl_eff - cl_pf) / cl_pf
        res["chosen_C1_C2_pF"] = f"{c1_pf} / {c2_val}"
        res["effective_CL_pF"] = round(cl_eff, 2)
        res["cl_error_pct"] = round(err_pct, 1)
        if abs(err_pct) > 15.0:
            status = "FAIL"
            notes.append(
                f"实测有效负载电容 {cl_eff:.2f} pF 与晶振标称 CL={cl_pf} pF 偏差 {err_pct:+.1f}%（超 ±15% 红线）！"
                f"频偏过大且存在起振隐患，请按所选 MPN 手册 CL 改为 {nearest_std:.0f} pF C0G/NP0！"
            )
        elif abs(err_pct) > 10.0:
            status = "WARN"
            notes.append(
                f"有效负载电容 {cl_eff:.2f} pF 偏差 {err_pct:+.1f}%（建议控制在 ±10% 内，优选 {nearest_std:.0f} pF C0G/NP0）。"
            )
        else:
            notes.append(f"有效负载电容 {cl_eff:.2f} pF 与 CL={cl_pf} pF 匹配良好（偏差 {err_pct:+.1f}%），必须选用 C0G/NP0 介质。")
    else:
        notes.append(f"推荐选用 2× {nearest_std:.0f} pF (50V C0G/NP0) 紧贴晶振两脚放置，严禁凭经验混用 18pF/22pF 而不查晶振实测 CL。")

    if freq_mhz is not None and esr_ohm is not None:
        if freq_mhz <= 0 or esr_ohm <= 0:
            raise ValueError("freq_mhz and esr_ohm must be positive")
        f_hz = freq_mhz * 1e6
        c_tot_f = (c0_pf + cl_pf) * 1e-12
        gm_crit_ma_v = 4.0 * esr_ohm * ((2.0 * math.pi * f_hz) ** 2) * (c_tot_f ** 2) * 1e3
        res["gm_crit_mA_per_V"] = round(gm_crit_ma_v, 3)
        if gm_ma_v is not None and gm_ma_v > 0:
            margin = gm_ma_v / max(gm_crit_ma_v, 1e-9)
            res["gain_margin_gm_ratio"] = round(margin, 2)
            if margin < 5.0:
                status = "FAIL"
                notes.append(f"起振裕度 gm/gm_crit = {margin:.2f} < 5.0（ST AN2867 最低要求），请换低 ESR / 低 CL 晶振！")
            else:
                notes.append(f"起振裕度 gm/gm_crit = {margin:.2f} >= 5.0（ST AN2867 PASS）。")

    res["status"] = status
    res["notes"] = notes
    return res


def calc_pin_absmax(
    vin_nom: float,
    vin_max: float,
    pin_absmax: float,
    r_top_kohm: float = 0.0,
    r_bot_kohm: float = 0.0,
    i_pullup_ua: float = 0.0,
    v_en_on: float | None = None,
) -> dict[str, Any]:
    """Verify IC control/EN/UVLO/sense pin voltage against datasheet Absolute Maximum Rating under nominal & surge."""
    if vin_nom < 0 or vin_max < vin_nom or pin_absmax <= 0:
        raise ValueError("Require 0 <= vin_nom <= vin_max and pin_absmax > 0")
    if r_top_kohm < 0 or r_bot_kohm < 0:
        raise ValueError("resistor values must be non-negative")

    if r_bot_kohm <= 0.0:
        # Direct connection or single pull-up resistor to VIN with NO lower divider resistor!
        v_pin_nom = vin_nom
        v_pin_max = vin_max
        topology = "direct_or_single_pullup_no_divider"
    elif r_top_kohm <= 0.0:
        v_pin_nom = vin_nom
        v_pin_max = vin_max
        topology = "direct_vin"
    else:
        ratio = r_bot_kohm / (r_top_kohm + r_bot_kohm)
        r_par_kohm = (r_top_kohm * r_bot_kohm) / (r_top_kohm + r_bot_kohm)
        v_pu = (i_pullup_ua * 1e-6) * (r_par_kohm * 1e3)
        v_pin_nom = vin_nom * ratio + v_pu
        v_pin_max = vin_max * ratio + v_pu
        topology = "resistive_divider"

    safe_ceiling = 0.85 * pin_absmax
    notes: list[str] = []
    status = "PASS"

    if v_pin_max > pin_absmax:
        status = "FAIL"
        if topology == "direct_or_single_pullup_no_divider" and r_top_kohm > 0:
            notes.append(
                f"P0 阻断：单颗上拉电阻 ({r_top_kohm} kΩ) 无下分压接地电阻时无法分压！"
                f"引脚在常态承受 {v_pin_nom:.2f} V、浪涌/钳位承受 {v_pin_max:.2f} V，严重超过芯片引脚绝对最大耐压 {pin_absmax:.2f} V！"
                f"（若芯片内置 EN 上拉如 TPS54302，请直接悬空使能或改用上下双电阻分压确保 Vpin_max <= {safe_ceiling:.2f} V）。"
            )
        else:
            notes.append(
                f"P0 阻断：最坏工况引脚电压 {v_pin_max:.2f} V 超过绝对最大耐压 {pin_absmax:.2f} V！请调小下分压比或增加钳位保护。"
            )
    elif v_pin_max > safe_ceiling:
        status = "WARN"
        notes.append(
            f"引脚最高电压 {v_pin_max:.2f} V 虽低于绝对耐压 {pin_absmax:.2f} V，但不足 15% 安全降额（安全上限 {safe_ceiling:.2f} V）。"
        )
    else:
        notes.append(
            f"引脚电压常态 {v_pin_nom:.2f} V / 最坏浪涌 {v_pin_max:.2f} V <= 安全上限 {safe_ceiling:.2f} V（AbsMax {pin_absmax:.2f} V），降额充足。"
        )

    if v_en_on is not None:
        if v_pin_nom < v_en_on * 1.15:
            status = "FAIL" if v_pin_nom < v_en_on else ("WARN" if status == "PASS" else status)
            notes.append(f"常态开启电压 {v_pin_nom:.2f} V 低于/过于接近使能阈值 {v_en_on:.2f} V，低温或电阻公差下可能无法起机！")
        else:
            notes.append(f"常态开启电压 {v_pin_nom:.2f} V 显著高于使能阈值 {v_en_on:.2f} V。")

    return {
        "topology": topology,
        "vin_nom_V": vin_nom,
        "vin_max_or_tvs_clamp_V": vin_max,
        "pin_absmax_V": pin_absmax,
        "safe_85pct_ceiling_V": round(safe_ceiling, 2),
        "r_top_kOhm": r_top_kohm,
        "r_bot_kOhm": r_bot_kohm,
        "v_pin_nom_V": round(v_pin_nom, 3),
        "v_pin_max_V": round(v_pin_max, 3),
        "status": status,
        "notes": notes,
    }


LDO_PKG_RTHETA_JA = {
    "SOT-23-5": 180.0,
    "SOT-23-3": 200.0,
    "SOT-89": 110.0,
    "SOT-223": 75.0,
    "SOIC-8": 115.0,
    "TO-252": 55.0,
    "DPAK": 55.0,
    "TO-263": 40.0,
    "QFN-16": 50.0,
}


def calc_ldo_thermal(
    vin: float,
    vout: float,
    iout_ma: float,
    iq_ma: float = 5.0,
    rtheta_ja: float | None = None,
    package: str = "SOT-223",
    ta_c: float = 40.0,
    tj_max_c: float = 125.0,
    v_dropout: float = 0.0,
) -> dict[str, Any]:
    """Calculate linear regulator (LDO/78xx) power dissipation, junction temp Tj, and max safe Vin."""
    if vin <= 0 or vout <= 0 or iout_ma < 0 or iq_ma < 0 or tj_max_c <= ta_c:
        raise ValueError("Invalid thermal parameters")
    pkg_u = package.upper()
    rja = rtheta_ja if (rtheta_ja is not None and rtheta_ja > 0) else LDO_PKG_RTHETA_JA.get(pkg_u, 75.0)
    iout_a = iout_ma / 1000.0
    iq_a = iq_ma / 1000.0
    p_diss_w = max(0.0, (vin - vout) * iout_a + vin * iq_a)
    delta_t = p_diss_w * rja
    tj_c = ta_c + delta_t
    tj_safe_target = tj_max_c - 25.0  # 25C derating margin (100C for 125C IC)
    p_max_safe = max(0.0, (tj_safe_target - ta_c) / rja)
    vin_max_safe = (p_max_safe + vout * iout_a) / max(iout_a + iq_a, 1e-6)

    status = "PASS"
    notes: list[str] = []
    if v_dropout > 0 and vin < (vout + v_dropout):
        status = "FAIL"
        notes.append(f"P0 压差不足：Vin={vin:.2f}V < Vout+Vdo={vout + v_dropout:.2f}V，稳压器无法正常稳压！")
    elif v_dropout > 0 and vin < (vout + v_dropout + 0.3):
        status = "WARN"
        notes.append(f"压差余量偏紧：Vin={vin:.2f}V 仅高于 Vout+Vdo={vout + v_dropout:.2f}V 不足 0.3V，纹波抑制比(PSRR)将大幅恶化。")

    if tj_c > (tj_max_c - 15.0):
        status = "FAIL"
        notes.append(
            f"P0 过热阻断：功耗 {p_diss_w:.3f} W 使结温达 {tj_c:.1f}°C（距 {tj_max_c:.0f}°C 极限不足 15°C）！"
            f"请将输入降至 <= {vin_max_safe:.2f} V、换更低热阻封装/加散热铜皮，或改用同步 Buck 降压！"
        )
    elif tj_c > (tj_safe_target - 5.0):
        if status == "PASS":
            status = "WARN"
        notes.append(
            f"温升偏高：功耗 {p_diss_w:.3f} W，结温 {tj_c:.1f}°C（建议安全上限 <= {tj_safe_target:.0f}°C，推荐输入 <= {vin_max_safe:.2f} V）。"
        )
    else:
        notes.append(
            f"热裕量充足：功耗 {p_diss_w:.3f} W，结温 {tj_c:.1f}°C（温升 +{delta_t:.1f}°C，安全输入上限 {vin_max_safe:.2f} V）。"
        )

    return {
        "package": pkg_u,
        "rtheta_ja_C_per_W": round(rja, 1),
        "vin_V": vin,
        "vout_V": vout,
        "iout_mA": iout_ma,
        "iq_mA": iq_ma,
        "power_dissipation_W": round(p_diss_w, 4),
        "temp_rise_C": round(delta_t, 1),
        "estimated_Tj_C": round(tj_c, 1),
        "tj_max_C": tj_max_c,
        "safe_vin_max_V": round(vin_max_safe, 2),
        "status": status,
        "notes": notes,
    }


def check_dfm(
    layers: int,
    tier: str,
    trace_mil: float,
    space_mil: float,
    via_drill_mm: float,
    via_pad_mm: float,
    solder_bridge_mm: float | None = None,
    silk_width_mil: float | None = None,
    silk_height_mm: float | None = None,
    edge_copper_mm: float | None = None,
    board_w_mm: float | None = None,
    board_h_mm: float | None = None,
) -> dict[str, Any]:
    if layers not in (2, 4):
        raise ValueError("layers must be 2 or 4")
    if tier not in ("free", "standard"):
        raise ValueError("tier must be 'free' or 'standard'")

    if layers == 2:
        min_trace = 4.0
        min_space = 4.0
        min_drill = 0.30
        min_via_pad = 0.45
        min_ring = 0.075
    else:
        min_trace = 3.5
        min_space = 3.5
        min_drill = 0.30 if tier == "free" else 0.15
        min_via_pad = 0.45 if tier == "free" else 0.25
        min_ring = 0.075 if tier == "free" else 0.05

    rec_trace = 6.0
    rec_space = 6.0
    rec_drill = 0.30
    rec_via_pad = 0.50
    rec_ring = 0.10

    ring_mm = (via_pad_mm - via_drill_mm) / 2.0
    checks: list[dict[str, Any]] = []

    def eval_min(name: str, val: float, hard_min: float, rec_min: float, unit: str) -> None:
        if val < hard_min - 1e-9:
            status = "FAIL"
            msg = f"低于工艺极限 {hard_min} {unit}"
        elif val < rec_min - 1e-9:
            status = "WARN"
            msg = f"满足极限 (>={hard_min} {unit})，但低于工程推荐值 {rec_min} {unit}"
        else:
            status = "PASS"
            msg = f"满足工艺极限与推荐余量 (>={rec_min} {unit})"
        checks.append({"item": name, "value": f"{val:.3f} {unit}", "status": status, "detail": msg})

    eval_min("最小线宽", trace_mil, min_trace, rec_trace, "mil")
    eval_min("最小线距", space_mil, min_space, rec_space, "mil")
    eval_min("过孔钻孔内径", via_drill_mm, min_drill, rec_drill, "mm")
    eval_min("过孔焊盘外径", via_pad_mm, min_via_pad, rec_via_pad, "mm")
    eval_min("单边焊环 (Annular Ring)", ring_mm, min_ring, rec_ring, "mm")

    if solder_bridge_mm is not None:
        eval_min("阻焊桥宽度", solder_bridge_mm, 0.10, 0.10, "mm")
    if silk_width_mil is not None:
        eval_min("丝印线宽", silk_width_mil, 6.0, 6.0, "mil")
    if silk_height_mm is not None:
        eval_min("丝印字高", silk_height_mm, 0.80, 0.80, "mm")
    if edge_copper_mm is not None:
        eval_min("铜皮/走线距板边", edge_copper_mm, 0.20, 0.30, "mm")
    if board_w_mm is not None and board_h_mm is not None:
        if tier == "free" and (board_w_mm > 100.0 + 1e-9 or board_h_mm > 100.0 + 1e-9):
            checks.append({
                "item": "板框尺寸 (免费打样限制)",
                "value": f"{board_w_mm:.1f}x{board_h_mm:.1f} mm",
                "status": "FAIL",
                "detail": "超出嘉立创 2/4 层免费打样 <= 100x100 mm 尺寸限制",
            })
        else:
            checks.append({
                "item": "板框尺寸 (免费打样限制)",
                "value": f"{board_w_mm:.1f}x{board_h_mm:.1f} mm",
                "status": "PASS",
                "detail": "满足 <= 100x100 mm 免费打样尺寸上限" if tier == "free" else "常规尺寸档位通过",
            })

    overall = "PASS"
    if any(c["status"] == "FAIL" for c in checks):
        overall = "FAIL"
    elif any(c["status"] == "WARN" for c in checks):
        overall = "WARN"

    return {
        "profile": f"JLCPCB {layers}-Layer ({tier})",
        "overall": overall,
        "checks": checks,
    }


def build_drc_template(layers: int, tier: str) -> dict[str, Any]:
    if layers not in (2, 4):
        raise ValueError("layers must be 2 or 4")
    if tier not in ("free", "standard"):
        raise ValueError("tier must be 'free' or 'standard'")

    return {
        "target_profile": f"JLCPCB {layers}-Layer ({tier}) — IPC Class 2 安全余量基线",
        "stackup": (
            "L1(Top Signal/Power) / L2(Bottom Solid GND)"
            if layers == 2
            else "L1(Sig+PWR) / L2(Solid GND) / L3(Solid GND) / L4(Sig+PWR) [优先 JLC04161H-3313；精密模拟/混合信号首选]"
        ),
        "copper_weight": "外层 1 oz (35 um)" if layers == 2 else "外层 1 oz (35 um) / 内层 0.5 oz (17.5 um)",
        "rules": {
            "min_trace_width_mil": 6.0,
            "fab_limit_trace_width_mil": 4.0 if layers == 2 else 3.5,
            "default_signal_width_mil": 8.0,
            "min_clearance_mil": 6.0,
            "fab_limit_clearance_mil": 4.0 if layers == 2 else 3.5,
            "default_via_drill_mm": 0.30,
            "default_via_pad_mm": 0.60,
            "min_via_drill_mm": 0.30 if (layers == 2 or tier == "free") else 0.15,
            "min_annular_ring_mm": 0.10,
            "copper_to_board_edge_mm": 0.40,
            "vcut_copper_clearance_mm": 0.60,
            "solder_mask_bridge_min_mm": 0.10,
            "silkscreen_line_width_mil": 6.0,
            "silkscreen_text_height_mm": 0.80,
            "differential_intra_pair_skew_mil": 5.0,
            "high_speed_spacing_rule": ">= 3W",
            "inner_power_plane_pullback_mil": 20.0 if layers == 4 else None,
        },
    }


def _print_result(data: dict[str, Any], as_json: bool = False) -> None:
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    for key, val in data.items():
        if isinstance(val, list):
            print(f"{key}:")
            for item in val:
                if isinstance(item, dict):
                    print(f"  - [{item['status']}] {item['item']}: {item['value']} -> {item['detail']}")
                else:
                    print(f"  - {item}")
        elif isinstance(val, dict):
            print(f"{key}:")
            for k2, v2 in val.items():
                if v2 is not None:
                    print(f"  - {k2}: {v2}")
        else:
            print(f"{key}: {val}")


def run_self_test() -> int:
    # 1. IPC-2221 known benchmark: 2A, external, 1oz, 10C -> ~30.5 mil / 0.775 mm
    t = calc_trace_width(2.0, "external", 1.0, 10.0)
    assert 30.0 <= t["ipc2221_min_width_mil"] <= 31.0, f"Unexpected trace mil: {t}"
    assert 0.76 <= t["ipc2221_min_width_mm"] <= 0.79, f"Unexpected trace mm: {t}"
    assert t["ipc2152_ref_width_mil"] is not None, "IPC-2152 interpolation missing"

    # 2. IPC-2221 internal 0.5oz 5C
    ti = calc_trace_width(0.87, "internal", 0.5, 5.0)
    assert math.isclose(ti["ipc2152_ref_width_mil"], 35.0, abs_tol=0.1), f"Unexpected internal ref: {ti}"

    # 3. Via count check (24/12): 0.4A -> 1, 0.8A -> 2, 1.4A -> 3, 2.0A -> 4, 2.6A -> 6
    assert calc_vias(0.4, "24/12")["recommended_parallel_vias"] == 1
    assert calc_vias(0.8, "24/12")["recommended_parallel_vias"] == 2
    assert calc_vias(1.4, "24/12")["recommended_parallel_vias"] == 3
    assert calc_vias(2.0, "24/12")["recommended_parallel_vias"] == 4
    assert calc_vias(2.6, "24/12")["recommended_parallel_vias"] == 6

    # 4. Clearance check: 230V AC RMS -> ~325.27V peak -> B2 = 2.50 mm, B4 = 0.80 mm
    c230 = calc_clearance(230.0, ac_rms=True)
    assert 325.0 <= c230["peak_voltage_V"] <= 325.5
    assert c230["B2_external_uncoated_mm"] == 2.50
    assert c230["B4_external_coated_mm"] == 0.80

    # 5. Clearance >500V check: 600V DC -> B1 = 0.50, B2 = 3.00, B4 = 1.105
    c600 = calc_clearance(600.0, ac_rms=False)
    assert math.isclose(c600["B1_internal_mm"], 0.50, abs_tol=1e-3)
    assert math.isclose(c600["B2_external_uncoated_mm"], 3.00, abs_tol=1e-3)
    assert math.isclose(c600["B4_external_coated_mm"], 1.105, abs_tol=1e-3)

    # 6. DFM checks (2-layer & 4-layer free tier + board size limit)
    d_pass = check_dfm(2, "free", 6.0, 6.0, 0.30, 0.60, 0.10, 6.0, 0.80, 0.50, 95.0, 75.0)
    assert d_pass["overall"] == "PASS", f"Expected PASS: {d_pass}"

    d4_pass = check_dfm(4, "free", 6.0, 6.0, 0.30, 0.60, 0.10, 6.0, 0.86, 0.40, 95.0, 75.0)
    assert d4_pass["overall"] == "PASS", f"Expected 4L PASS: {d4_pass}"

    d4_oversize = check_dfm(4, "free", 6.0, 6.0, 0.30, 0.60, board_w_mm=105.0, board_h_mm=80.0)
    assert d4_oversize["overall"] == "FAIL", f"Expected >100mm free-tier FAIL: {d4_oversize}"

    d_warn = check_dfm(2, "free", 4.5, 5.0, 0.30, 0.50)
    assert d_warn["overall"] == "WARN", f"Expected WARN: {d_warn}"

    d_fail = check_dfm(2, "free", 3.5, 4.0, 0.20, 0.35)
    assert d_fail["overall"] == "FAIL", f"Expected FAIL: {d_fail}"

    # 7. L18 companion return-via spacing window (0.30/0.60mm via, 6mil copper clr -> min 0.7524mm, <=1.0mm feasible!)
    vp = calc_via_pitch(0.30, 0.60, 6.0, 0.254, 1.00)
    assert vp["l18_window_feasible"] is True and 0.75 <= vp["min_legal_diff_net_pitch_mm"] <= 0.76, f"Unexpected via pitch: {vp}"

    # 8. In-Amp REF pin impedance & CMRR degradation check (AD8231 R_int=14k, R34=100 ohm -> FAIL, ~42.9 dB!)
    ref_bad = calc_ref_cmrr(r_series_ohm=100.0, trace_length_mm=90.0, trace_width_mm=0.26, copper_oz=1.0, r_internal_ohm=14000.0, channels_shared=3)
    assert ref_bad["status"] == "FAIL" and 42.5 <= ref_bad["cmrr_ceiling_dB"] <= 43.2, f"Unexpected ref_bad: {ref_bad}"
    ref_ok = calc_ref_cmrr(r_series_ohm=0.0, trace_length_mm=50.0, trace_width_mm=0.50, copper_oz=1.0, r_internal_ohm=14000.0, channels_shared=1)
    assert ref_ok["status"] == "PASS" and ref_ok["r_total_ref_ohm"] < 0.1, f"Unexpected ref_ok: {ref_ok}"

    # 9. ISO 7089 M3 mounting hole keepout check (6.2mm < 7.0mm washer -> FAIL; 8.0mm -> PASS)
    mh_fail = calc_mounting_hole("M3", actual_keepout_diameter_mm=6.2)
    assert mh_fail["status"] == "FAIL", f"Expected M3 6.2mm FAIL: {mh_fail}"
    mh_pass = calc_mounting_hole("M3", actual_keepout_diameter_mm=8.0)
    assert mh_pass["status"] == "PASS", f"Expected M3 8.0mm PASS: {mh_pass}"

    # 10. Schematic circuit calculators (v4.0): I2C pull-up, Buck inductor, X-cap bleeder, Diff CMRR, SAR RC
    i2c_ok = calc_i2c_pullup(3.3, 150.0, "fast")
    assert i2c_ok["status"] == "PASS" and 960 <= i2c_ok["rp_min_ohm"] <= 975 and 2300 <= i2c_ok["rp_max_ohm"] <= 2400, f"Unexpected i2c: {i2c_ok}"
    i2c_bad = calc_i2c_pullup(3.3, 450.0, "fast")
    assert i2c_bad["status"] == "FAIL", f"Expected high-Cb I2C FAIL: {i2c_bad}"

    bk = calc_buck_inductor(24.0, 5.0, 2.0, 500.0, 0.30)
    assert 13.0 <= bk["calculated_L_uH"] <= 13.5 and 2.25 <= bk["i_peak_A"] <= 2.35 and bk["min_Isat_A_1p35x"] >= 3.1, f"Unexpected buck: {bk}"

    xb = calc_xcap_bleeder(0.47, 265.0, 2.0, 60.0, 150.0)
    assert xb["min_series_resistors"] == 3 and 2200 <= xb["r_bleeder_max_kOhm"] <= 2400, f"Unexpected xcap: {xb}"

    dc1 = calc_diff_cmrr(1.0, 1.0)
    dc01 = calc_diff_cmrr(1.0, 0.1)
    assert 33.8 <= dc1["worst_case_cmrr_dB"] <= 34.2 and 53.8 <= dc01["worst_case_cmrr_dB"] <= 54.2, f"Unexpected diff-cmrr: {dc1}, {dc01}"

    sar = calc_sar_rc(16, 45.0, 400.0, 20.0)
    assert sar["recommended_Cfilt_pF"] == 900.0 and 37.0 <= sar["max_Rfilt_ohm"] <= 38.5, f"Unexpected sar-rc: {sar}"

    # 11. v4.1 Domain gap-closure calculators: PDN Ztarget, RC Snubber, Precharge, Battery life
    # TI SPRABJ7 p.13 benchmark: 1.35V, 5%, Imax=1.4A, di_factor=0.5 -> Ztarget = 96.43 mOhm
    # Undamped 10uF (1.2nH, 10mOhm) || 0.1uF (0.6nH, 15mOhm) spikes ~321.2 mOhm at ~11.79 MHz -> FAIL!
    pdn = calc_pdn_ztarget(1.35, 5.0, 1.4, 0.5, 10.0, 0.1, 1.2, 0.6, 10.0, 15.0)
    assert 96.0 <= pdn["z_target_mOhm"] <= 96.8 and 11.0 <= pdn["f_anti_resonance_MHz"] <= 12.5 and 300.0 <= pdn["z_anti_peak_mOhm"] <= 340.0 and pdn["status"] == "FAIL", f"Unexpected pdn: {pdn}"
    # Adding intermediate decade 10uF || 1.0uF with controlled ESR (40/30 mOhm) -> ~30 mOhm <= 96.4 mOhm -> PASS!
    pdn_damped = calc_pdn_ztarget(1.35, 5.0, 1.4, 0.5, 10.0, 1.0, 1.2, 0.6, 40.0, 30.0)
    assert pdn_damped["status"] == "PASS" and pdn_damped["z_anti_peak_mOhm"] < 96.4, f"Expected damped PDN PASS: {pdn_damped}"

    snb = calc_snubber_rc(f0_mhz=80.0, vbus_v=48.0, fsw_khz=40.0, f1_mhz=40.0, c_test_pf=1500.0, c_mult=3.0)
    assert 495.0 <= snb["extracted_Cp_pF"] <= 505.0 and 7.5 <= snb["extracted_Lp_nH"] <= 8.3 and snb["c_snub_pF"] == 1500.0, f"Unexpected snubber: {snb}"
    snb_ti = calc_snubber_rc(f0_mhz=100.0, vbus_v=19.0, fsw_khz=500.0, c_oss_pf=600.0, c_mult=2.0)
    assert 1.25 <= snb_ti["r_snub_SLPA010_halfZ0_ohm"] <= 1.40, f"Unexpected SLPA010 snubber: {snb_ti}"

    pre = calc_precharge_rc(vbus_v=48.0, cbus_uf=2200.0, r_pre_ohm=47.0)
    assert 305.0 <= pre["t_95pct_3tau_ms"] <= 315.0 and 2.50 <= pre["pulse_energy_J"] <= 2.56, f"Unexpected precharge: {pre}"

    bat_bad = calc_battery_life(1000.0, 25.2, 5.0, 0.5, 15.0, 5.0, 10.0, r_div_top_kohm=10.0, r_div_bot_kohm=1.0)
    assert bat_bad["status"] == "FAIL" and bat_bad["i_divider_leakage_uA"] > 2200.0, f"Unexpected bat_bad: {bat_bad}"
    bat_ok = calc_battery_life(1000.0, 3.7, 10.0, 0.1, 15.0, 3.0, 5.0, r_div_top_kohm=1000.0, r_div_bot_kohm=1000.0)
    assert bat_ok["status"] == "PASS" and bat_ok["estimated_runtime_days"] > 900.0, f"Unexpected bat_ok: {bat_ok}"

    # 12. v4.2 Mass-Production DFA calculators: IPC-7525 Stencil Area Ratio & SMT Panelization
    st_ok = calc_stencil_ratio(0.75, 0.25, 0.12, "rect")  # 0.5mm QFN pad -> AR = 0.781 >= 0.66 -> PASS
    assert st_ok["status"] == "PASS" and 0.77 <= st_ok["area_ratio"] <= 0.79, f"Unexpected st_ok: {st_ok}"
    st_fail = calc_stencil_ratio(0.24, 0.24, 0.12, "circle")  # 0.4mm BGA 0.24mm pad on 0.12mm stencil -> AR=0.50 -> FAIL!
    assert st_fail["status"] == "FAIL" and 0.49 <= st_fail["area_ratio"] <= 0.51 and st_fail["max_thickness_for_ar066_mm"] <= 0.092, f"Unexpected st_fail: {st_fail}"

    pn_ok = calc_panel_util(60.0, 40.0, 2, 3, "vcut", 5.0, 2)  # 120x130 mm -> PASS
    assert pn_ok["status"] == "PASS" and pn_ok["panel_w_mm"] == 120.0 and pn_ok["panel_h_mm"] == 130.0, f"Unexpected pn_ok: {pn_ok}"
    pn_big = calc_panel_util(160.0, 160.0, 2, 2, "mouse_bite", 5.0, 2)  # >300mm -> FAIL
    assert pn_big["status"] == "FAIL", f"Expected oversize panel FAIL: {pn_big}"

    # 13. v4.3 Schematic Electrical-Principle Guards: Crystal CL (ST AN2867) & Control-Pin AbsMax (TPS54302 EN 7V)
    xtal_bad = calc_crystal_cl(cl_pf=20.0, cstray_pf=4.5, c1_pf=18.0, c2_pf=18.0)  # X32258MSB4SI 20pF w/ 18pF -> 13.5pF (-32.5%) -> FAIL!
    assert xtal_bad["status"] == "FAIL" and 13.4 <= xtal_bad["effective_CL_pF"] <= 13.6 and xtal_bad["recommended_C0G_pF"] == 30.0, f"Unexpected xtal_bad: {xtal_bad}"
    xtal_ok = calc_crystal_cl(cl_pf=20.0, cstray_pf=4.5, c1_pf=30.0, c2_pf=30.0, freq_mhz=8.0, esr_ohm=60.0, c0_pf=3.0, gm_ma_v=25.0)
    assert xtal_ok["status"] == "PASS" and xtal_ok["gain_margin_gm_ratio"] >= 5.0, f"Unexpected xtal_ok: {xtal_ok}"

    en_bad = calc_pin_absmax(vin_nom=12.0, vin_max=24.4, pin_absmax=7.0, r_top_kohm=100.0, r_bot_kohm=0.0)  # TPS54302 EN single pull-up -> FAIL!
    assert en_bad["status"] == "FAIL" and en_bad["v_pin_max_V"] == 24.4, f"Unexpected en_bad: {en_bad}"
    en_ok = calc_pin_absmax(vin_nom=12.0, vin_max=24.4, pin_absmax=7.0, r_top_kohm=100.0, r_bot_kohm=22.0, i_pullup_ua=1.6, v_en_on=1.22)
    assert en_ok["status"] == "PASS" and en_ok["v_pin_max_V"] < 5.0 and en_ok["v_pin_nom_V"] > 2.0, f"Unexpected en_ok: {en_ok}"

    # 14. v4.5 LDO / linear regulator thermal dissipation & junction temperature check
    ldo_ok = calc_ldo_thermal(vin=9.0, vout=5.0, iout_ma=80.0, iq_ma=5.0, package="TO-252", ta_c=40.0, tj_max_c=125.0, v_dropout=2.0)
    assert ldo_ok["status"] == "PASS" and 55.0 <= ldo_ok["estimated_Tj_C"] <= 65.0, f"Unexpected ldo_ok: {ldo_ok}"
    ldo_hot = calc_ldo_thermal(vin=12.0, vout=5.0, iout_ma=250.0, iq_ma=5.0, package="SOT-223", ta_c=45.0, tj_max_c=125.0)
    assert ldo_hot["status"] == "FAIL" and ldo_hot["estimated_Tj_C"] > 150.0, f"Expected hot LDO FAIL: {ldo_hot}"

    print("SELF-TEST PASSED: trace, via, via-pitch, clearance, ref-cmrr, mounting-hole, i2c-pullup, buck-inductor, xcap-bleeder, diff-cmrr, sar-rc, pdn-ztarget, snubber-rc, precharge-rc, battery-life, stencil-ratio, panel-util, crystal-cl, pin-absmax, ldo-thermal, and 2L/4L JLCPCB DFM checks all verified.")
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="PCB engineering calculator and JLCPCB DFM checker")
    sub = parser.add_subparsers(dest="command", required=True)

    p_trace = sub.add_parser("trace", help="Calculate trace width (IPC-2221 & IPC-2152)")
    p_trace.add_argument("--current", type=float, required=True, help="Current in Amps (A)")
    p_trace.add_argument("--layer", choices=["external", "internal"], default="external")
    p_trace.add_argument("--copper-oz", type=float, default=1.0, help="Copper weight in oz (e.g. 0.5, 1.0, 2.0)")
    p_trace.add_argument("--temp-rise", type=float, default=None, help="Allowed temp rise in C (default 10 outer / 5 inner)")
    p_trace.add_argument("--json", action="store_true", help="Output JSON")

    p_via = sub.add_parser("via", help="Recommend parallel via count")
    p_via.add_argument("--current", type=float, required=True, help="Current in Amps (A)")
    p_via.add_argument("--via-size", choices=list(VIA_SPECS.keys()), default="24/12")
    p_via.add_argument("--json", action="store_true")

    p_vp = sub.add_parser("via-pitch", help="Compute min legal diff-net via pitch & L18 <=1.0mm return-via window")
    p_vp.add_argument("--via-drill-mm", type=float, default=0.30)
    p_vp.add_argument("--via-pad-mm", type=float, default=0.60)
    p_vp.add_argument("--copper-clr-mil", type=float, default=6.0)
    p_vp.add_argument("--hole-wall-clr-mm", type=float, default=0.254)
    p_vp.add_argument("--l18-limit-mm", type=float, default=1.00)
    p_vp.add_argument("--json", action="store_true")

    p_clr = sub.add_parser("clearance", help="Lookup IPC-2221 Table 6-1 electrical clearance")
    p_clr.add_argument("--voltage", type=float, required=True, help="Voltage difference between adjacent nets (V)")
    p_clr.add_argument("--ac-rms", action="store_true", help="Treat input voltage as AC RMS (converts to peak * sqrt(2))")
    p_clr.add_argument("--json", action="store_true")

    p_ref = sub.add_parser("ref-cmrr", help="Calculate In-Amp REF pin impedance & CMRR degradation (ADI < 1 ohm)")
    p_ref.add_argument("--r-series-ohm", type=float, default=0.0, help="External series resistance on REF (ohms)")
    p_ref.add_argument("--trace-length-mm", type=float, default=0.0, help="PCB trace length to REF pin (mm)")
    p_ref.add_argument("--trace-width-mm", type=float, default=0.254, help="PCB trace width (mm)")
    p_ref.add_argument("--copper-oz", type=float, default=1.0)
    p_ref.add_argument("--r-internal-ohm", type=float, default=14000.0, help="In-Amp internal REF string resistance (AD8231=14000)")
    p_ref.add_argument("--channels-shared", type=int, default=1)
    p_ref.add_argument("--json", action="store_true")

    p_mh = sub.add_parser("mounting-hole", help="Check ISO 7089 mounting hole washer keepout diameter")
    p_mh.add_argument("--size", choices=list(MOUNTING_HOLE_SPECS.keys()), default="M3")
    p_mh.add_argument("--actual-keepout-mm", type=float, default=None)
    p_mh.add_argument("--json", action="store_true")

    p_i2c = sub.add_parser("i2c-pullup", help="Calculate NXP UM10204 I2C pull-up resistance min/max window")
    p_i2c.add_argument("--vdd", type=float, default=3.3)
    p_i2c.add_argument("--cb-pf", type=float, default=100.0, help="Total bus capacitance in pF")
    p_i2c.add_argument("--mode", choices=["standard", "fast", "fast_plus"], default="fast")
    p_i2c.add_argument("--vol", type=float, default=0.4)
    p_i2c.add_argument("--iol-ma", type=float, default=3.0)
    p_i2c.add_argument("--json", action="store_true")

    p_bk = sub.add_parser("buck-inductor", help="Calculate Buck inductor L, ripple, peak current, and min Isat")
    p_bk.add_argument("--vin", type=float, required=True)
    p_bk.add_argument("--vout", type=float, required=True)
    p_bk.add_argument("--iout", type=float, required=True)
    p_bk.add_argument("--fsw-khz", type=float, default=500.0)
    p_bk.add_argument("--ripple-ratio", type=float, default=0.30)
    p_bk.add_argument("--json", action="store_true")

    p_xc = sub.add_parser("xcap-bleeder", help="Calculate IEC 62368-1 X-cap bleeder resistor, series split, and power")
    p_xc.add_argument("--cx-uf", type=float, default=0.47)
    p_xc.add_argument("--vac-rms", type=float, default=265.0)
    p_xc.add_argument("--t-sec", type=float, default=2.0)
    p_xc.add_argument("--vsafe-v", type=float, default=60.0)
    p_xc.add_argument("--max-vpk-per-res", type=float, default=150.0)
    p_xc.add_argument("--json", action="store_true")

    p_dc = sub.add_parser("diff-cmrr", help="Calculate 4-resistor differential amp worst-case CMRR floor")
    p_dc.add_argument("--gain", type=float, default=1.0)
    p_dc.add_argument("--tol-pct", type=float, default=0.1)
    p_dc.add_argument("--json", action="store_true")

    p_sar = sub.add_parser("sar-rc", help="Calculate SAR ADC charge-kickback RC filter bounds for <0.5 LSB")
    p_sar.add_argument("--bits", type=int, default=16)
    p_sar.add_argument("--csh-pf", type=float, default=45.0)
    p_sar.add_argument("--tacq-ns", type=float, default=400.0)
    p_sar.add_argument("--cfilt-mult", type=float, default=20.0)
    p_sar.add_argument("--json", action="store_true")

    p_pdn = sub.add_parser("pdn-ztarget", help="Calculate PDN target impedance (TI SPRABJ7) & parallel MLCC anti-resonance")
    p_pdn.add_argument("--vrail", type=float, default=1.35)
    p_pdn.add_argument("--ripple-pct", type=float, default=5.0)
    p_pdn.add_argument("--imax-a", type=float, default=1.4)
    p_pdn.add_argument("--di-factor", type=float, default=0.5)
    p_pdn.add_argument("--c-big-uf", type=float, default=10.0)
    p_pdn.add_argument("--c-small-uf", type=float, default=0.1)
    p_pdn.add_argument("--l-big-nh", type=float, default=1.2)
    p_pdn.add_argument("--l-small-nh", type=float, default=0.6)
    p_pdn.add_argument("--esr-big-mohm", type=float, default=10.0)
    p_pdn.add_argument("--esr-small-mohm", type=float, default=15.0)
    p_pdn.add_argument("--json", action="store_true")

    p_snb = sub.add_parser("snubber-rc", help="Calculate switch-node RC snubber (TI SLPA010 or f0->f1 test-cap shift)")
    p_snb.add_argument("--f0-mhz", type=float, required=True)
    p_snb.add_argument("--vbus-v", type=float, required=True)
    p_snb.add_argument("--fsw-khz", type=float, required=True)
    p_snb.add_argument("--c-oss-pf", type=float, default=None)
    p_snb.add_argument("--f1-mhz", type=float, default=None)
    p_snb.add_argument("--c-test-pf", type=float, default=None)
    p_snb.add_argument("--c-mult", type=float, default=3.0)
    p_snb.add_argument("--json", action="store_true")

    p_pre = sub.add_parser("precharge-rc", help="Calculate BMS/DC-link anti-spark pre-charge R, 3*tau, and pulse energy")
    p_pre.add_argument("--vbus-v", type=float, required=True)
    p_pre.add_argument("--cbus-uf", type=float, required=True)
    p_pre.add_argument("--r-pre-ohm", type=float, default=None)
    p_pre.add_argument("--target-ms", type=float, default=None)
    p_pre.add_argument("--json", action="store_true")

    p_bat = sub.add_parser("battery-life", help="Calculate 1S-6S Li-Ion runtime & passive divider/LDO sleep leakage")
    p_bat.add_argument("--capacity-mah", type=float, default=1000.0)
    p_bat.add_argument("--vbat-v", type=float, default=3.7)
    p_bat.add_argument("--i-active-ma", type=float, default=20.0)
    p_bat.add_argument("--duty-pct", type=float, default=1.0)
    p_bat.add_argument("--i-sleep-ua", type=float, default=15.0)
    p_bat.add_argument("--ldo-iq-ua", type=float, default=5.0)
    p_bat.add_argument("--charger-iq-ua", type=float, default=10.0)
    p_bat.add_argument("--r-div-top-kohm", type=float, default=None)
    p_bat.add_argument("--r-div-bot-kohm", type=float, default=None)
    p_bat.add_argument("--json", action="store_true")

    p_st = sub.add_parser("stencil-ratio", help="Calculate IPC-7525 / TI SLUA271C stencil aperture area ratio & step-stencil need")
    p_st.add_argument("--length-mm", type=float, required=True)
    p_st.add_argument("--width-mm", type=float, required=True)
    p_st.add_argument("--thickness-mm", type=float, default=0.12)
    p_st.add_argument("--shape", choices=["rect", "circle"], default="rect")
    p_st.add_argument("--json", action="store_true")

    p_pn = sub.add_parser("panel-util", help="Calculate SMT panel size, utilization %, and V-Cut/Mouse-Bite compliance")
    p_pn.add_argument("--board-w-mm", type=float, required=True)
    p_pn.add_argument("--board-h-mm", type=float, required=True)
    p_pn.add_argument("--nx", type=int, default=2)
    p_pn.add_argument("--ny", type=int, default=2)
    p_pn.add_argument("--method", choices=["vcut", "mouse_bite"], default="vcut")
    p_pn.add_argument("--rail-mm", type=float, default=5.0)
    p_pn.add_argument("--rail-sides", type=int, choices=[0, 2, 4], default=2)
    p_pn.add_argument("--json", action="store_true")

    p_xt = sub.add_parser("crystal-cl", help="Verify ST AN2867 crystal load capacitance CL vs C1/C2 and gain margin")
    p_xt.add_argument("--cl-pf", type=float, required=True, help="Crystal datasheet rated load capacitance CL (pF)")
    p_xt.add_argument("--cstray-pf", type=float, default=4.5, help="PCB + MCU pin stray capacitance (pF)")
    p_xt.add_argument("--c1-pf", type=float, default=None, help="Chosen load cap C1 (pF)")
    p_xt.add_argument("--c2-pf", type=float, default=None, help="Chosen load cap C2 (pF, defaults to C1)")
    p_xt.add_argument("--freq-mhz", type=float, default=None, help="Crystal frequency (MHz) for gm_crit")
    p_xt.add_argument("--esr-ohm", type=float, default=None, help="Crystal max ESR (ohm) for gm_crit")
    p_xt.add_argument("--c0-pf", type=float, default=3.0, help="Crystal shunt capacitance C0 (pF)")
    p_xt.add_argument("--gm-ma-v", type=float, default=None, help="MCU oscillator transconductance gm (mA/V)")
    p_xt.add_argument("--json", action="store_true")

    p_am = sub.add_parser("pin-absmax", help="Verify IC EN/UVLO/control pin voltage vs datasheet AbsMax under nominal & surge")
    p_am.add_argument("--vin-nom", type=float, required=True, help="Nominal supply/source rail voltage (V)")
    p_am.add_argument("--vin-max", type=float, required=True, help="Max input or TVS clamping voltage (V)")
    p_am.add_argument("--pin-absmax", type=float, required=True, help="Target pin datasheet AbsMax voltage (V)")
    p_am.add_argument("--r-top-kohm", type=float, default=0.0, help="Top pull-up/divider resistor (kOhm)")
    p_am.add_argument("--r-bot-kohm", type=float, default=0.0, help="Bottom divider resistor to GND (kOhm; 0=none)")
    p_am.add_argument("--i-pullup-ua", type=float, default=0.0, help="Pin internal pull-up current source (uA)")
    p_am.add_argument("--v-en-on", type=float, default=None, help="Optional enable rising threshold (V)")
    p_am.add_argument("--json", action="store_true")

    p_ldo = sub.add_parser("ldo-thermal", help="Calculate LDO/78xx power dissipation, Tj, and max safe Vin")
    p_ldo.add_argument("--vin", type=float, required=True, help="Input voltage (V)")
    p_ldo.add_argument("--vout", type=float, required=True, help="Output voltage (V)")
    p_ldo.add_argument("--iout-ma", type=float, required=True, help="Load current (mA)")
    p_ldo.add_argument("--iq-ma", type=float, default=5.0, help="Quiescent ground pin current (mA)")
    p_ldo.add_argument("--rtheta-ja", type=float, default=None, help="Override thermal resistance Rtheta_JA (C/W)")
    p_ldo.add_argument("--package", default="SOT-223", help="Package preset (SOT-23-5/SOT-89/SOT-223/TO-252/SOIC-8/QFN-16)")
    p_ldo.add_argument("--ta-c", type=float, default=40.0, help="Max ambient temperature (C)")
    p_ldo.add_argument("--tj-max-c", type=float, default=125.0, help="IC max junction temperature (C)")
    p_ldo.add_argument("--v-dropout", type=float, default=0.0, help="Min dropout voltage (V)")
    p_ldo.add_argument("--json", action="store_true")

    p_dfm = sub.add_parser("dfm-check", help="Validate design rules against JLCPCB capabilities")
    p_dfm.add_argument("--layers", type=int, choices=[2, 4], required=True)
    p_dfm.add_argument("--tier", choices=["free", "standard"], default="free")
    p_dfm.add_argument("--trace-mil", type=float, required=True)
    p_dfm.add_argument("--space-mil", type=float, required=True)
    p_dfm.add_argument("--via-drill-mm", type=float, required=True)
    p_dfm.add_argument("--via-pad-mm", type=float, required=True)
    p_dfm.add_argument("--solder-bridge-mm", type=float, default=None)
    p_dfm.add_argument("--silk-width-mil", type=float, default=None)
    p_dfm.add_argument("--silk-height-mm", type=float, default=None)
    p_dfm.add_argument("--edge-copper-mm", type=float, default=None)
    p_dfm.add_argument("--board-w-mm", type=float, default=None)
    p_dfm.add_argument("--board-h-mm", type=float, default=None)
    p_dfm.add_argument("--json", action="store_true")

    p_drc = sub.add_parser("drc-template", help="Generate starter EDA DRC rules")
    p_drc.add_argument("--layers", type=int, choices=[2, 4], default=2)
    p_drc.add_argument("--tier", choices=["free", "standard"], default="free")
    p_drc.add_argument("--format", choices=["markdown", "json"], default="markdown")

    sub.add_parser("self-test", help="Run built-in unit checks")

    args = parser.parse_args(argv)

    if args.command == "self-test":
        return run_self_test()
    if args.command == "trace":
        _print_result(calc_trace_width(args.current, args.layer, args.copper_oz, args.temp_rise), args.json)
        return 0
    if args.command == "via":
        _print_result(calc_vias(args.current, args.via_size), args.json)
        return 0
    if args.command == "via-pitch":
        _print_result(calc_via_pitch(args.via_drill_mm, args.via_pad_mm, args.copper_clr_mil, args.hole_wall_clr_mm, args.l18_limit_mm), args.json)
        return 0
    if args.command == "clearance":
        _print_result(calc_clearance(args.voltage, args.ac_rms), args.json)
        return 0
    if args.command == "ref-cmrr":
        res = calc_ref_cmrr(args.r_series_ohm, args.trace_length_mm, args.trace_width_mm, args.copper_oz, args.r_internal_ohm, args.channels_shared)
        _print_result(res, args.json)
        return 1 if res["status"] == "FAIL" else 0
    if args.command == "mounting-hole":
        res = calc_mounting_hole(args.size, args.actual_keepout_mm)
        _print_result(res, args.json)
        return 1 if res["status"] == "FAIL" else 0
    if args.command == "i2c-pullup":
        res = calc_i2c_pullup(args.vdd, args.cb_pf, args.mode, args.vol, args.iol_ma)
        _print_result(res, args.json)
        return 1 if res["status"] == "FAIL" else 0
    if args.command == "buck-inductor":
        _print_result(calc_buck_inductor(args.vin, args.vout, args.iout, args.fsw_khz, args.ripple_ratio), args.json)
        return 0
    if args.command == "xcap-bleeder":
        _print_result(calc_xcap_bleeder(args.cx_uf, args.vac_rms, args.t_sec, args.vsafe_v, args.max_vpk_per_res), args.json)
        return 0
    if args.command == "diff-cmrr":
        _print_result(calc_diff_cmrr(args.gain, args.tol_pct), args.json)
        return 0
    if args.command == "sar-rc":
        _print_result(calc_sar_rc(args.bits, args.csh_pf, args.tacq_ns, args.cfilt_mult), args.json)
        return 0
    if args.command == "pdn-ztarget":
        res = calc_pdn_ztarget(
            args.vrail, args.ripple_pct, args.imax_a, args.di_factor,
            args.c_big_uf, args.c_small_uf, args.l_big_nh, args.l_small_nh,
            args.esr_big_mohm, args.esr_small_mohm,
        )
        _print_result(res, args.json)
        return 1 if res["status"] == "FAIL" else 0
    if args.command == "snubber-rc":
        _print_result(
            calc_snubber_rc(args.f0_mhz, args.vbus_v, args.fsw_khz, args.c_oss_pf, args.f1_mhz, args.c_test_pf, args.c_mult),
            args.json,
        )
        return 0
    if args.command == "precharge-rc":
        _print_result(calc_precharge_rc(args.vbus_v, args.cbus_uf, args.r_pre_ohm, args.target_ms), args.json)
        return 0
    if args.command == "battery-life":
        res = calc_battery_life(
            args.capacity_mah, args.vbat_v, args.i_active_ma, args.duty_pct,
            args.i_sleep_ua, args.ldo_iq_ua, args.charger_iq_ua,
            args.r_div_top_kohm, args.r_div_bot_kohm,
        )
        _print_result(res, args.json)
        return 1 if res["status"] == "FAIL" else 0
    if args.command == "stencil-ratio":
        res = calc_stencil_ratio(args.length_mm, args.width_mm, args.thickness_mm, args.shape)
        _print_result(res, args.json)
        return 1 if res["status"] == "FAIL" else 0
    if args.command == "panel-util":
        res = calc_panel_util(args.board_w_mm, args.board_h_mm, args.nx, args.ny, args.method, args.rail_mm, args.rail_sides)
        _print_result(res, args.json)
        return 1 if res["status"] == "FAIL" else 0
    if args.command == "crystal-cl":
        res = calc_crystal_cl(args.cl_pf, args.cstray_pf, args.c1_pf, args.c2_pf, args.freq_mhz, args.esr_ohm, args.c0_pf, args.gm_ma_v)
        _print_result(res, args.json)
        return 1 if res["status"] == "FAIL" else 0
    if args.command == "pin-absmax":
        res = calc_pin_absmax(args.vin_nom, args.vin_max, args.pin_absmax, args.r_top_kohm, args.r_bot_kohm, args.i_pullup_ua, args.v_en_on)
        _print_result(res, args.json)
        return 1 if res["status"] == "FAIL" else 0
    if args.command == "ldo-thermal":
        res = calc_ldo_thermal(args.vin, args.vout, args.iout_ma, args.iq_ma, args.rtheta_ja, args.package, args.ta_c, args.tj_max_c, args.v_dropout)
        _print_result(res, args.json)
        return 1 if res["status"] == "FAIL" else 0
    if args.command == "dfm-check":
        res = check_dfm(
            args.layers,
            args.tier,
            args.trace_mil,
            args.space_mil,
            args.via_drill_mm,
            args.via_pad_mm,
            args.solder_bridge_mm,
            args.silk_width_mil,
            args.silk_height_mm,
            args.edge_copper_mm,
            args.board_w_mm,
            args.board_h_mm,
        )
        _print_result(res, args.json)
        return 1 if res["overall"] == "FAIL" else 0
    if args.command == "drc-template":
        tpl = build_drc_template(args.layers, args.tier)
        if args.format == "json":
            print(json.dumps(tpl, ensure_ascii=False, indent=2))
        else:
            print(f"# {tpl['target_profile']}\n")
            print(f"- **推荐叠层**: {tpl['stackup']}")
            print(f"- **铜厚**: {tpl['copper_weight']}\n")
            print("| 规则项 | 推荐设定值 |")
            print("| :--- | :--- |")
            for k, v in tpl["rules"].items():
                if v is not None:
                    print(f"| `{k}` | `{v}` |")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
