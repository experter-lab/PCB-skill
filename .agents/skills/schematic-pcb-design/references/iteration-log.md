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

---

### v1.1 — 2026-12-24 | SmartParking_6Slot_4L（4 层 STM32 + TPS54302 + RS-485 首次全流程实板闭环）

- **板卡与载体**：4 层对称板（`95.0 × 75.0 mm` R2 圆角，`L1 Top / L2 Solid GND / L3 Split PWR_5V+PWR_3V3 / L4 Bottom`，外层 1 oz / 内层 0.5 oz），103 颗器件 / 302 个焊盘（242 SMD）/ 67 条网络；嘉立创EDA专业版 V4.1.128 CLI 闭环（`STM32F103C8T6` + `TPS54302DDCR` 12V→5V/3A + `AMS1117-3.3` + `SP3485EN + SM712` + 6× `HC-SR04` + `OLED` + 蜂鸣器/按键）。
- **实测证据来源**：
  - 原理图：3 页模块化原理图（`1_PWR`/`2_MCU`/`3_SENS_COMM`），ERC `0` Error，`check_sch_rules.py` 0 ERROR/WARN，67 网络逐脚网表审计通过。
  - 官方严格 DRC（`lceda-pro 4.1.128` `checkDetailed(true, false, true)` + `rebuildAllCopperRegions()`）：**`state="passed", totalCount=0`**。
  - 原生质检（`epru_reader.py` + `route_score.py` on `SmartParking_6Slot_4L_Final.epro2`）：`records=11763, errors=0, lines=680, vias=248, non_45=0, long_diag=0, passThrough=0, foldbacks=0, via_in_pad=0, sw_oversize=0 (TOP_DC_SW=16.17 mm² <= 100 mm²), parallel_redundant=0, return_via_le_1mm=75/92 (81.52%), delta_cost=-4028.67 (improved=true)`。
  - 交付门禁（`gerber_gate.py`）：**`passed=True`**（板框 `95.0×75.0 mm`、248 颗 `0.3 mm` 过孔钻孔命中、103 颗飞针器件、4 层铜箔 `GTL/G1/G2/GBL` 100% 一致）。
- **暴露问题与根因（P0/P1）**：
  1. **`[P0]` 二端无源器件穿体短路被 ERC 漏检**：前馈电容 `C8`（75 pF）连线误穿本体导致 `PWR_5V` 与 `TPS54302.FB` 同网短路，ERC 未报错 → 根因：同网络穿体导线不触发电气冲突，必须做全网表二端阻容异网核查。
  2. **`[P0]` 四脚轻触开关内部导通引脚在网表中分裂**：`SW2/SW3` 仅接单侧引脚引发 `KEY1/KEY2` 原理图与 PCB 导通不一致 → 根因：4 脚开关 1-2/3-4 内部短接但符号未自动并网，须在原理图显式跨接或同侧引出。
  3. **`[P0]` 原始源码坐标 Y 轴反向导致极性误判**：蜂鸣器 `BZ1`（`TMB12A05`）在 `.esch2` 原始坐标与画布 Y-UP 相反，初版脚本误判正负极 → 根因：禁止仅靠底层坐标推测极性，必须以渲染图 `+`/1 脚标识实拍核对为准。
  4. **`[P0]` 嘉立创EDA CLI 原理图与 DRC 接口陷阱**：`createNetPort` 默认隐藏网络名；`SCH_SourcePrimitiveComponent.update` 移件会清空封装绑定；`pcb_Drc.check()` 按二级嵌套返回，直接取顶层长度会把 25 条间距错误报为 2 条；`getCurrentRuleConfiguration()` 规则结构键为 `tables["1"].content` 而非 `table` → 根因：DRC 必须读 `checkDetailed().totalCount` 并递归拍平叶子错误。
  5. **`[P1]` 密脚 LQFP-48 四边逃逸拥堵 & 走线穿越多脚贴片器件中心（RT-33）**：初版 `U3` 4 颗 `VSS` 外拉地线堵塞信号逃逸；且仅屏蔽二端阻容导致 `SWDIO` 穿 `KEY2`（4 脚开关）、`PWR_3V3` 穿 `AMS1117-3.3`（SOT-223）中心 → 根因：按 ST AN2586 将无底盘 LQFP-48 的 4 颗 `VSS` 地孔内向打入芯片空心中心区（净距焊盘边缘 `0.70 mm`、零盘中孔），并对多脚开关/LDO 同步设本体禁穿区。
  6. **`[P1]` 网格化布线微碎段、未归一化 90° 判定与逃逸折返死端（RT-34）**：初版网格 `r < grid` 引发 24 条 1.9 mil 间距报错；未归一化点积跳过长臂 90° 倒角；预逃逸短桩折返遗留 11 条真实死端（`RT-34`）→ 根因：须用真实欧氏净距预检 + 焊盘中心轴对齐 + 归一化余弦倒角 + `route_score.py` 死端体检配合 DRC 防呆回滚删除。
  7. **`[P1]` 单页 `.epcb2` 缺失封装焊盘与换层回流地孔（L18）偏低**：单页 `.epcb2` 不含 `.efoo` 焊盘定义导致 `route_score.py` 误报 390 条死端；未补伴随地孔前 `L18` 覆盖率仅 `4.35%` → 根因：质检必须基于完整 `.epro2`（`getProjectFile()`），并在外层覆铜前按 `0.88–0.97 mm` 环补齐伴随 `GND` 回流过孔（实测拉升至 `81.52%`）。
- **反向固化到 Skill 的改动**：
  - 规则更新（`.agents/rules/schematic-pcb-design.md`）：补强 ERC 前全网表异网/极性目视核查、禁止走线穿多脚贴片器件中心与残留死端线头、DRC 叶子总数归零与 Gerber 一致性门禁。
  - 手册更新（`references/schematic-standards.md`、`references/pcb-layout-routing.md`）：补充 ERC 漏检的 3 类高频隐性缺陷、ST AN2586 LQFP-48 内向 `VSS` 扇出范式与 `L18` 伴随回流地孔量化目标。
  - 签核表更新（`resources/design-review-checklist.md`）：新增二端阻容异网与极性渲染核对（P0）、DRC 叶子归零与零穿器件/零死端（P0）、`L18` 伴随地孔覆盖率（P1）及 Gerber 交付一致性校验（P0）。
  - 脚本更新（`scripts/pcb_calc.py`）：新增 `via-pitch` 子命令（核算 `L18 <= 1.0 mm` 伴随回流过孔最小合法中心距与安全窗口），为 `dfm-check` 增加板框尺寸免费档（`<= 100×100 mm`）自动核验，并扩展 `self-test` 覆盖 4 层免费档与 `via-pitch` 断言。
- **迭代验证**：已对本板 4 层参数执行 `pcb_calc.py dfm-check`（`PASS`）、`via-pitch` 与 `self-test`（全绿通过），且待回板焊接上电后补充实测纹波、温升与 RS-485/超声波实机数据（计划 `v1.2`）。

---

### v2.0 — 2026-12-25 | 大师级深度学习与 `AD8231_Redesign_4L` 深度自审升级（突破“0 DRC 即合格”初级局限）

- **板卡与载体**：`AD8231_Redesign_4L`（4 层 3 通道二级可编程仪表放大与 Sallen-Key 滤波板，`96.0 × 64.0 mm`，128 颗器件 / 85 网络，虽通过官方严格 DRC `totalCount=0` 与 `gerber_gate=True`，但在大师级标准深度审板下暴露出 10 项系统性差距）。
- **深度学习权威来源**：Analog Devices（`AD8231` 官方手册、`AN-772`、`MT-031`、`MT-070`、`MT-101`）、Texas Instruments（`SLOA089`、`TPS7A20`/`REF3025`/`OPA365` 手册、环内双反馈容性补偿）、Rick Hartley（1.6 mm 4 层 `S-G-G-S` vs `S-G-P-S` 电磁场回流）、Eric Bogatin（信号层盲目铺铜误区与去耦安装电感）、Henry Ott（*EMC Engineering* 统一地平面分区与机壳孔）、Lee Ritchey（侧出过孔低电感去耦）、Robert Feranec (FEDEVEL) & Phil's Lab（商业级手工走线/审板工艺）、IPC-7351B / ISO 7089 与嘉立创 `JLC04161H-3313/7628` + DFM 实战规范。
- **自审暴露的核心问题与根因（P0/P1/P2）**：
  1. **`[P0]` 差分输入对对称性被毁**：`2.5V` 竖向走线穿插在模拟输入前端（`x=19.6`），迫使 `CH2 (+INA)` 与 `CH3 (-INA)` 单腿换层到 L4（2 颗过孔、长出 `2.37 mm` 且参考 `5V` 电源层），破坏高频 CMRR 与通道一致性。
  2. **`[P0]` 原理图级模拟精度隐患漏审**：`1.65V` 路径在 `OPA365` 环外开环串联 `R34=100 Ω` 驱动 3 颗 `AD8231 REF` 引脚（违背 `< 1 Ω` 铁律，`pcb_calc.py ref-cmrr` 核算 CMRR 天花板坍塌至 `42.9 dB` 并引发三通道串扰）；前端耦合/滤波电容 `C1/C2/C11/C13/C22/C23`（3.3 nF）与 `C5/C16/C39`（1 µF）误用 X7R 铁电陶瓷而非 C0G/NP0；`1.65V` 由 5V LDO 分压而非 `REF3025` 派生。
  3. **`[P0]` 4 层叠层回流误区（Rick Hartley）**：采用 `S-G-P-S`（`L3=5V`）却在 L4 走 `244.21 mm`（58 段）基准与模拟线，L4 实际参考 `5V` 电源层，伴随 GND 过孔无法桥接 `L2(GND)` 与 `L3(5V)` 间回流。
  4. **`[P0]` LFCSP-16 底部散热焊盘 `EP` 零过孔（ADI `AN-772`）**：6 颗 `AD8231` 底部 EP 内 `0` 颗散热/接地过孔，仅拉一根 `10 mil` 细线连至 Pin 11，且未校核 50%–70% 窗格分割钢网。
  5. **`[P1]` 机械人机与 M3 垫片禁布不足**：`DC1`（`rot=180°` 倒置）与 `SW1` 深藏板内腹地不齐边；M3 孔禁布脚本仅设半径 `3.1 mm`（直径 `6.2 mm < 7.0 mm` ISO 7089 垫片外径）且顶层地铜未设 8 mm 净空环。
  6. **`[P1]` 斩波芯片去耦电感过高 & 外层盲目满铺地铜（Eric Bogatin / TI `SLOA089`）**：`AD8231` 去耦电容距 Pin 11/12 达 `3.42–4.27 mm` 且用端部狗骨头过孔；4 层板外层无脑满铺 GND 铜贴近 `49.9 kΩ` Sallen-Key 高阻滤波节点，产生大量未缝合细长铜刺且无通道间地孔栅栏。
  7. **`[P1]` A* 网格自动布线碎线僵化与全板位号丝印未整理**：`< 0.5 mm` 碎线率高达 `40.85%`（442 段）、745 噪点、电源区用细线未用铜皮、`2.5V/1.65V` 细线长链串联（176 mm / 153 mm）；仅加 11 个大标题，128 颗器件原始位号大量压焊盘/重叠/倒置；无测试点（DFT=0）。
- **反向固化到 Skill 的改动**：
  - 新增权威手册 `references/precision-analog-inamp-layout.md`（仪表放大器 CMRR/RFI/C0G/`REF < 1 Ω` 双反馈、Sallen-Key 反相端挖空、多通道 Room Copy + Via Fence、`AN-772` LFCSP 工艺）。
  - 升级 `.agents/rules/schematic-pcb-design.md`、`references/pcb-layout-routing.md`、`references/dfm-manufacturing-jlcpcb.md`、`references/learning-platforms.md` 与 `resources/design-review-checklist.md`：写入 `S-G-G-S` 4 层首选叠层与嘉立创 `3313` vs `7628`、Eric Bogatin 外层铺铜克制、Lee Ritchey 侧出过孔低电感、碎线率 `< 20%` 工艺红线、M3 `8 mm` 垫片禁布、全板逐颗 `0°/90°` 丝印与 DFT 测试点门禁。
  - 升级 `scripts/pcb_calc.py`：新增 `ref-cmrr`（核算仪表放大器 `REF` 阻抗与 CMRR 劣化）与 `mounting-hole`（核验 ISO 7089 垫片禁布区），更新 `drc-template` 4 层首选叠层为 `S-G-G-S / JLC04161H-3313`，扩展 `self-test` 至 9 组断言。
- **迭代验证**：`pcb_calc.py self-test` 全部通过，已用新标准完成 `AD8231_Redesign_4L` 全维度深度复审，待用户确认后按 v2.0 标准重塑工程。
