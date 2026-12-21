# 原理图与 PCB 走线深度学习平台与路线图

以下平台均经过内置浏览器实地访问或官方文档检索核验，按“入门体系 → 工具权威文档 → 开源案例拆解 → 高速进阶与板厂 DFM”分阶段组织。

---

## 一、精选学习平台清单（已核验）

| 平台名称 | 官方网址 | 语言 / 费用 | 适用 EDA / 方向 | 核心价值与适合阶段 |
| :--- | :--- | :--- | :--- | :--- |
| **嘉立创EDA教育与开源文档中心** | https://wiki.lceda.cn/zh-hans/design-production/ | 中文 / 免费 | 立创EDA（工程规则全平台通用） | **国内入门到进阶首选**。9 大模块 155 篇文档，含原理图规范、52 篇布局布线知识点（差分、载流、安规、双层板）、17 篇生产工艺，直接对接国内打样。 |
| **立创开源硬件平台（OSHWHub）** | https://oshwhub.com/ | 中文 / 免费 | 立创EDA / 实战工程 | **实战临摹与项目拆解**。大量 STM32、ESP32、传感器、电源板开源工程，适合对照学习模块划分、选型与双层/四层板走线。 |
| **KiCad 10.0 官方文档** | https://docs.kicad.org/ | 英文（支持多语言）/ 免费开源 | KiCad 全流程 | **开源 EDA 标准工具与语义手册**。涵盖 Getting Started、Eeschema（层级图纸/Net Class/ERC）、PCBnew（推挤布线/差分/等长/泪滴/DRC）、PCB Calculator（IPC-2221/阻抗）。 |
| **Altium Learning Hub** | https://resources.altium.com/ | 英文 / 公开技术文章免费 | 通用工程原理 + Altium | **进阶到高速高密度必读**。重点推荐 `/pcb-design-layout` 与 `/pcb-routing`，深入讲透 Rule-First、回流路径、低层数地平面、IPC-2152 载流、高速串扰与阻抗控制。 |
| **Sierra Circuits PCB Guides & Blog** | https://www.protoexpress.com/pcb-design-guides/ | 英文 / 博客免费（手册需填表） | 制造端 DFM / 高可靠 | **DFM 与制板工艺深度参考**。25+ 专题手册覆盖 DFM、Controlled Impedance、Via Design、Trace & Space、High-Power、IPC Class 3、Differential Pair。 |
| **Cadence PCB Resource Center** | https://resources.pcb.cadence.com/layout-and-routing-page | 英文 / 公开阅读 | OrCAD X / Allegro X / 通用高速 | **企业级高速布线专题库**。144 页专题索引，涵盖电源地回流禁忌、低层板配电、差分对高级布线等（建议常规浏览器直接阅读正文）。 |
| **GitHub `weypro/pcb-design-tutorial`** | https://github.com/weypro/pcb-design-tutorial | 中文 / 免费开源 | Altium Designer / 通用流程 | **大学生竞赛与毕设零到一指南**。串起“立创查 Datasheet → IPC 封装 → 电源/下载电路 → 原理图 → PCB → 焊接调试”完整闭环。 |
| **ST / TI 原厂硬件应用笔记** | ST AN2586 / AN4488 / AN2867；TI PCB Layout Guides | 英文 / 免费 | STM32 / DC-DC / 工业接口 | **芯片级绝对权威依据**。掌握 MCU 去耦/VDDA/VCAP/晶振起振计算、DC-DC 热环路与反馈布线、RS-485/USB/ESD 防护电路原厂标准。 |

---

## 二、重点直达文档目录（高频速查）

- **嘉立创EDA关键专题**：
  - 原理图设计指导：`https://wiki.lceda.cn/zh-hans/design-production/schematic-guidance.html`
  - 差分对布线规范：`https://wiki.lceda.cn/zh-hans/design-production/knowledge-point/difference-pairs.html`
  - 电流与线宽/过孔：`https://wiki.lceda.cn/zh-hans/design-production/knowledge-point/electricity&wire.html`
  - 安全间距与 20H：`https://wiki.lceda.cn/zh-hans/design-production/knowledge-point/safety-spacing.html`
  - 两层板设计规范：`https://wiki.lceda.cn/zh-hans/design-production/knowledge-point/two-layer-board-specification.html`
- **KiCad 核心文档模块**：
  - 快速上手：`https://docs.kicad.org/10.0/en/getting_started_in_kicad/getting_started_in_kicad.html`
  - 原理图编辑器：`https://docs.kicad.org/10.0/en/eeschema/eeschema.html`
  - PCB 编辑器：`https://docs.kicad.org/10.0/en/pcbnew/pcbnew.html`
  - 工程计算器：`https://docs.kicad.org/10.0/en/pcb_calculator/pcb_calculator.html`
- **Altium 专题指南**：
  - 布局规范：`https://resources.altium.com/p/pcb-layout-guidelines`
  - 高速布线技巧：`https://resources.altium.com/p/high-speed-pcb-layout-techniques`

---

## 三、四阶段系统学习路线（从 0 到可量产）

1. **阶段 1：规范入门（1–2 周）**
   - 选一款主力工具（国内打样推荐立创EDA专业版，开源跨平台推荐 KiCad）。
   - 通读嘉立创EDA《原理图指导》《两层板规范》或 KiCad Getting Started，完成一块 2 层最小系统板（电源 + MCU + LED + 下载口）从建库、ERC、布线、DRC 到打样焊接全流程。
2. **阶段 2：外设与接口实战（2–4 周）**
   - 在 OSHWHub 拆解 3–5 个高质量 STM32 / ESP32 / 传感器开源工程，学习模块分区、LDO vs DC-DC 选型、5V/3.3V 电平匹配、USB/UART/I2C/SPI/RS485 接口保护。
   - 对照 ST AN2586/AN4488/AN2867 逐条校核最小系统与晶振电路。
3. **阶段 3：4 层板与信号/电源完整性（1–2 个月）**
   - 系统精读 Altium Learning Hub（布局、回流路径、高速串扰、阻抗）与嘉立创 4 层标准叠层阻抗模板。
   - 掌握 4 层板 `Sig-GND-PWR-Sig` 叠构、USB 90Ω 差分、高速 SPI/SDIO 等长与 3W/20H 规则。
4. **阶段 4：DFM / PCBA 制造与可靠性深化（长期）**
   - 研读 Sierra Circuits DFM 手册与 IPC-2221/2152/6012 标准，掌握焊环、阻焊桥、热对称防立碑、Mark 点、拼板工艺边、BOM/CPL 一致性与 Gerber 复查。
