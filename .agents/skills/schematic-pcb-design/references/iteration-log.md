# Skill 实板反馈与持续迭代日志（Iteration Log）

本文件用于记录每一轮**真实原理图绘制、PCB 布局布线、DRC/DFM 机检、打样回板焊接与上电调试**中暴露的真实问题，并将经验反向固化到规则（`rules/schematic-pcb-design.md`）、参考手册（`references/*.md`）、评审签核表（`resources/design-review-checklist.md`）与校验脚本（`scripts/pcb_calc.py`）中，推动本 Skill 随实战不断进化。

---

## 一、迭代触发条件（什么时候必须更新 Skill）

每当发生以下任意事件之一，应在本轮结束后执行一次复盘迭代：
1. **原理图/PCB 评审踩坑**：ERC/DRC、`lceda-layout-skill`（`route_score.py` / `check_sch_rules.py` / `gerber_gate.py`）或人工审板暴露出本 Skill 尚未覆盖的 P0/P1 缺陷。
2. **板厂/DFM 打回或加价**：嘉立创下单审核提出工艺整改、隐性加价项、阻焊/丝印/孔径/盘中孔或 SMT 贴片坐标问题。
3. **回板焊接与上电调试异常**：出现起振失败、电源纹波/发热超标、电平不兼容/倒灌、I2C/RS-485/USB 通信异常、立碑虚焊、封装不符或结构干涉。
4. **验证有效的更优工程实践**：在实板上验证出更高良率或更优 EMC/散热表现的布局、叠层、器件选型或走线范式。

---

## 二、标准复盘记录模板（新增条目直接复制）

```markdown
### v1.x — YYYY-MM-DD | <板卡名称 / 迭代主题>

- **板卡与载体**：<层数 / 尺寸 / EDA 工具 / 核心芯片与主要接口>
- **实测证据来源**：<DRC 报告 / route_score.py / 嘉立创 DFM / 实板示波器或上电结果>
- **暴露问题与根因（P0/P1）**：
  1. `<现象>` → 根因：`<具体电气/几何/工艺原因>`
- **反向固化到 Skill 的改动**：
  - 规则更新（`rules/schematic-pcb-design.md`）：<新增/收紧哪条硬红线>
  - 手册更新（`references/*.md`）：<补充哪些量化判据或反例>
  - 签核表更新（`resources/design-review-checklist.md`）：<新增哪项检查条目>
  - 脚本更新（`scripts/pcb_calc.py`）：<新增哪些自动计算/检查项与单测>
- **迭代验证**：<重新审板或 `pcb_calc.py self-test` 结果>
```

---

## 三、版本演进记录

### v1.0 — 2026-12-22 | 初始工程基线建立

- **来源与依据**：基于嘉立创EDA教学文档、OSHWHub、KiCad 10.0 官方文档、Altium Learning Hub、Sierra Circuits DFM Guides、Cadence Resource Center、ST AN2586/AN4488/AN2867 及 IPC-2221/IPC-2152 建立首版全流程规范与 `pcb_calc.py`。
- **迭代机制接入**：新增阶段 6“实板复盘与 Skill 持续迭代”闭环，支持与 `lceda-layout-skill` 机检结果及实板调试反馈持续联动升级。
- **待实板验证的重点清单（下一轮实战优先回填）**：
  - 双层板 6 路传感器（如 HC-SR04 5V/3.3V 电平匹配）+ OLED + RS-485 + STM32 实际布线密度、底层 GND 完整率与回流表现；
  - 嘉立创EDA专业版免费打样真实 DFM 反馈与回板焊接/上电实测温升数据。
