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
| **ST / TI / ADI 原厂硬件应用笔记** | ADI `MT-031`/`MT-070`/`MT-101`/`AN-772`/`AN-1142`；TI `SLOA089`/`SBOA092`/Precision Labs；ST `AN2586`/`AN2867` | 英文 / 免费 | 精密模拟 / 仪表放大器 / MCU / 电源 / LFCSP | **芯片级与模拟前端绝对权威依据**。覆盖仪表放大器 CMRR/RFI（$C_{\text{diff}}\ge 10 C_{\text{cm}}$、C0G 介质、`REF < 1 Ω` 与环内双反馈）、Sallen-Key 反相端地挖空、LFCSP 50–70% 窗格钢网与散热孔阵列、统一地平面分区。 |
| **Rick Hartley & Eric Bogatin（SI/EMI 泰斗）** | AltiumLive 公开大师课 / Signal Integrity Journal（https://www.signalintegrityjournal.com/） | 英文 / 公开演讲与文章免费 | 4/6 层叠层 / 电磁场回流 / 铺铜误区 / PDN | **从“画通线”跃升为“掌控电磁场”的必修课**。深入讲透 1.6 mm 四层板 `Sig-GND-GND-Sig` 为何优于 `S-G-P-S`、外层盲目铺地铜的弊端（悬臂铜刺与寄生电容）、去耦电容侧出过孔低安装电感（0.5 nH vs 4 nH）。 |
| **Henry Ott & Lee Ritchey（经典工程圣经）** | 《*Electromagnetic Compatibility Engineering*》/《*Right The First Time*》 | 英文 / 专著与公开论文 | 混合信号接地 / 机壳安装孔 / 高速 PDN | **工业级 EMC 与一次成功法则**。系统阐述“统一地平面 + 拓扑分区”、I/O 端机壳接地与安装孔避槽、去耦电容几何电感定量计算。 |
| **Robert Feranec (FEDEVEL) & Phil's Lab** | https://fedevel.com/ / Phil's Lab（YouTube & GitHub 开源审板清单） | 英文 / 免费实战视频 + 课程 | 商业级手工布局布线工艺 / 审板方法论 | **向资深 PCB 专家看齐的最佳视觉与工艺标杆**。深入示范人机接插件齐边、扇出与总线走廊规划、多通道 Room Copy、拒绝自动布线碎线、逐颗位号丝印规范与测试点 DFT 实战。 |
| **IPC 标准体系与嘉立创 DFM 实战** | `IPC-2221` / `IPC-2152` / `IPC-7351B` / `IPC-A-610`；JLCPCB 叠层（`3313` vs `7628`）与嘉立创 DFM 客户端 | 中/英文 | 可制造性与组装良率（DFM/DFA） | **消除生产打回与焊接不良的硬标准**。掌握 M3 垫片 7.5–8.0 mm 禁布、0°/90° 丝印朝向、阻焊桥 0.10 mm、QFN 窗格钢网、防立碑热对称与 `JLC04161H-3313` 低串扰叠层。 |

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
4. **阶段 4：DFM / PCBA 制造、精密模拟与大师级工艺深化（长期）**
   - 精读 ADI `MT-031`/`MT-070`/`AN-772`、TI `SLOA089`、Rick Hartley《How to Achieve Proper Grounding》、Eric Bogatin 铺铜与 PDN 专题、Robert Feranec/Phil's Lab 真实审板录像与 `IPC-7351B` / 嘉立创 DFM 工艺红线。
   - 树立“**DRC 归零只是地板，不是终点**”的审板标准：逐一严苛复核 4 层叠层回流闭环、精密模拟对称与 `REF < 1 Ω`、去耦侧出低电感、外层铺铜退让与铜刺清理、碎线率 `< 20%`、板边接插件人机与 M3 垫片禁布、全板逐颗 `0°/90°` 丝印整理以及调试测试点（DFT）。
