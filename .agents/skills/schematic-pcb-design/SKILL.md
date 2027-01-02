---
name: schematic-pcb-design
description: >-
  Use this skill when designing, reviewing, or troubleshooting electronic
  schematics and PCB layouts/routing (KiCad, EasyEDA/嘉立创EDA, Altium Designer),
  calculating trace width/via current capacity or IPC-2221 clearance, checking
  JLCPCB DFM rules, planning 2-layer/4-layer stackups, routing MCU/power/crystal/
  differential/RS485/USB/I2C/SPI circuits, or recommending schematic & PCB
  learning resources.
---

# 原理图与 PCB 走线工程设计技能（Schematic & PCB Design）

本技能提供从架构规划、原理图绘制、规则前置、PCB 布局布线到 DFM 投板校验的标准化工程工作流，融合嘉立创EDA/板厂工艺能力、KiCad 官方规范、Altium 高速布局指南、ST/TI 硬件应用笔记及 IPC-2221/IPC-2152 标准。

> 开始执行任何具体设计或评审前，请确保同时遵守工作区硬性规则：
> [schematic-pcb-design.md](../../rules/schematic-pcb-design.md)

---

## 按需查阅资料（Progressive Disclosure）

仅在当前任务涉及对应领域时读取对应参考文档，避免冗余上下文：

- **领域 1（精密模拟 10/10 经典实板专著）**：查阅 10 块原厂/开源精密模拟实板拆解、微观走线实测与前后试改图集，阅读 [references/domain-01-precision-analog-10cases.md](./references/domain-01-precision-analog-10cases.md)。
- **领域 2（开关电源与电源完整性 10/10 经典实板专著）**：查阅 Buck / HotRod / Boost / 4 开关升降压 / 隔离反激 / 80A 双相 / 磁珠滤波超低纹波 10 大实板四维拆解与图集，阅读 [references/domain-02-smps-power-integrity-10cases.md](./references/domain-02-smps-power-integrity-10cases.md)。
- **领域 3（高速数字与差分串行总线 10/10 经典实板专著）**：查阅千兆以太网 RGMII/SGMII、5G/10G USB 3.x/DP1.4、HDMI 流经式 ESD 细线补偿、8 层 OCP DC-SCM / Zynq / Logicbone DDR3+PCIe+GbE+USB3 10 大实板四维拆解与图集，阅读 [references/domain-03-highspeed-digital-10cases.md](./references/domain-03-highspeed-digital-10cases.md)。
- **领域 4（射频、无线通信与天线 10/10 经典实板专著）**：查阅 Sub-1G/2.4G 巴伦与 IPC、2.4G MIFA PCB 天线、双频 2.4/5G Wi-Fi CPWG、15 GHz 混压 RO4003 PLL、L1/L2 GNSS RTK Bias-Tee、6 GHz LibreVNA 真圆弧微带与 HackRF/OperaCake/LNA915 10 大实板四维拆解与图集，阅读 [references/domain-04-rf-wireless-antenna-10cases.md](./references/domain-04-rf-wireless-antenna-10cases.md)。
- **领域 5（大功率电机驱动、逆变与 BMS 10/10 经典实板专著）**：查阅 TI `SLVA959B` 电机驱动布局圣经、48V `100 V/ns` GaN 逆变器、`BQ76952` 16S BMS 与均衡防护、`moteus-x1` 6L 2kW FOC、`LibreSolar 16S100A`、`Vedder VESC 4` 与 `STSPIN32G4` 10 大实板四维拆解与图集，阅读 [references/domain-05-motor-drive-bms-10cases.md](./references/domain-05-motor-drive-bms-10cases.md)。
- **领域 6（高压、安规隔离与工业/车载强抗扰 10/10 经典实板专著）**：查阅 `ISOW7841` 内层 30 pF 缝合电容与板边三角切角、`ISO1042` 车规隔离 CAN-FD、`ISO1412`/`SLLA292A` 浪涌 EFT 防护、`AMC1311` 5 kVrms 高压分压、`UCC28740` 230VAC 开槽爬电与 `OpenEVSE`/`ESPGate`/`TouCAN`/`IronNode` 10 大实板四维拆解与图集，阅读 [references/domain-06-hv-isolation-emc-10cases.md](./references/domain-06-hv-isolation-emc-10cases.md)。
- **领域 7（高密互联、细间距 BGA / POFV 与柔性电路板 10/10 经典实板五维专著）**：查阅 TI `AN-1112` DSBGA/WCSP、`AM62x`/`AM62Lx` 0.5 mm VCA 6 层逃逸、`AM654x` 14 层 DDR4 奇偶字节分层、`OrangeCrab` 6L 0.5 mm BGA、`ButterStick` 8L 616 颗 VIPPO、`Antmicro CM4` 双 0.4 mm 板对板真圆弧与工业标杆 `.kicad_sch`、及 `Alvium MIPI CSI-2`/`RPi LED`/`CPQ` 柔性 FPC 10 大实板五维拆解与图集，阅读 [references/domain-07-hdi-bga-fpc-10cases.md](./references/domain-07-hdi-bga-fpc-10cases.md)。
- **领域 8（通用嵌入式混合信号与传感器融合 10/10 经典实板五维收官专著）**：查阅 TI `SLVA888C`/`TPS25750EVM` 百瓦 USB-C PD、ST `TN0018 Rev 8` MEMS 防应力净空、TI `SLAA872` Class-D/I2S 音频、双核 `STM32H753` 三冗余 IMU 飞控、`Pandore CS4272` 25 页音频与 4 条真实回板勘误、`PocketPD`/`STUSB4500`/`SGTL5000`/`ICM-42688`/`STM32H7S3` 10 大实板五维拆解与图集，阅读 [references/domain-08-embedded-sensor-fusion-10cases.md](./references/domain-08-embedded-sensor-fusion-10cases.md)。
- **真实大师板与官方 EVM 视觉拆解图鉴（跨领域母本总览）**：需要对比原厂实板铜皮、过孔阵、外层留白与识别反例时，阅读 [references/reference-board-teardowns.md](./references/reference-board-teardowns.md)。
- **整板布局学、空间均衡与 Pin-Swap 平面化专著（v5.0 Module 1）**：查阅 Feranec/Altium/Henry Ott/IPC-7351B/ST AN2867 五大布局铁律、12 块商业板 vs 2 块 70 分板全量化实测对标及 `FLR-*` 正向门禁，阅读 [references/floorplan-architecture-mastery.md](./references/floorplan-architecture-mastery.md)。
- **功率电源铜皮造型学与低阻抗回流配方手册（v5.0 Module 2）**：查阅 TI `SLVA773`/`AN-1028`/ADI `AN-136`/MPS `AN045` 铜皮铁律、12 块商业电源板 vs 2 基线板实测对标、5 大 Buck/LDO 铜岛造型配方及 `PWR-POLY-*` 自动检测，阅读 [references/power-polygon-cookbook.md](./references/power-polygon-cookbook.md)。
- **商业级拓扑走线美学与总线编队算法手册（v5.0 Module 3）**：查阅 12 块商业大师板 vs 2 块 A\* 板的正向走线美学实测（`DetP90`/`BusPar`/`Orth` 盒状比/`ViaAln`）、四步河流编队走廊算法与 `RT-TOPO-*` 硬门禁，阅读 [references/topological-bus-routing-playbook.md](./references/topological-bus-routing-playbook.md)。
- **精密多通道模拟与仪表放大器架构专著（v5.0 Module 4 — Track A）**：查阅 8 块商业精密模拟实板（`uCurrent`/`BenchPod`/`Pandore`/`SGTL5000`/`JFE150`/`OpenCOVG`/`GeoMCU`/`OpenBCI` 反例）vs `AD8231 V2` 的 18 板全维对标、`ANA-ARCH-001/002` 前端零侵入守卫与 `AD8231 V3` 重构蓝图，阅读 [references/playbook-analog-multich.md](./references/playbook-analog-multich.md)。
- **工业级 STM32/MCU 多外设控制板架构专著（v5.0 Module 4 — Track B）**：查阅 8 块商业工业 MCU 实板（`STM32F4`/`LibreSolar BMS & MPPT`/`RP2040-VGA`/`STRF`/`IMU_RC_Car`/`IronNode`/`TouCAN`）vs `SmartParking V2` 对标、`MCU-ARCH-001` ESD 第一防线、Pin-Swap 映射与 `SmartParking V3` 重构蓝图，阅读 [references/playbook-mcu-multiio.md](./references/playbook-mcu-multiio.md)。
- **工程级布局与走线几何范式图谱（Layout Patterns Cookbook）**：动手布局和走线前，按模块直接查表套用经实板验证的 8 大几何配方，阅读 [references/layout-patterns-cookbook.md](./references/layout-patterns-cookbook.md)。
- **高精度模拟、仪表放大器（AD8231/INA）、有源滤波与 LFCSP 工艺**：阅读 [references/precision-analog-inamp-layout.md](./references/precision-analog-inamp-layout.md)。
- **学习平台与成长路径**：当用户询问去哪学画原理图/PCB 走线或需要学习路线时，阅读 [references/learning-platforms.md](./references/learning-platforms.md)。
- **原理图工程架构、制图标准、48 板审计与三重签核手册**：阅读 [references/schematic-standards.md](./references/schematic-standards.md)。
- **原理图 10 大核心电路范式与避坑手册（Schematic Patterns Cookbook）**：查阅电源树/时序/防倒灌、MLCC DC-Bias 降额、SAR ADC / 差分 CMRR / TIA、Buck 核算、I2C 上拉边界、电平转换器选型陷阱（禁 `TXB010x` 接 I2C）、复位监控 IC、栅驱/预充、230VAC 市电前级与 `Pandore` 引脚功能防呆表，阅读 [references/schematic-patterns-cookbook.md](./references/schematic-patterns-cookbook.md)。
- **PCB 布局分区、2/4 层叠层、DC-DC/LDO/去耦、晶振、差分与总线走线**：阅读 [references/pcb-layout-routing.md](./references/pcb-layout-routing.md)。
- **载流查表、IPC-2221 安规间隙、嘉立创 2/4 层工艺边界、量产 DFA（MLCC 防裂/拼板/阶梯钢网/ICT DFT）与投板输出**：阅读 [references/dfm-manufacturing-jlcpcb.md](./references/dfm-manufacturing-jlcpcb.md)。
- **三阶段评审打勾清单模板**：评审原理图、PCB 或投板文件时使用 [resources/design-review-checklist.md](./resources/design-review-checklist.md)。
- **嘉立创 EDA V4.1.x 安全原语与防返工工作流手册**：实测验证的 API 签名、`NO_POURS` 禁铜、Phase 1 3D 预检与底面独立渲染规范，见 [references/easyeda-pro-workflow-kit.md](./references/easyeda-pro-workflow-kit.md)。
- **实板反馈与持续迭代日志（含 `v5.0.0` 双板 70→100 A+ 实盘重构终极大考与四联图）**：记录每次画板/审板/打样踩坑与规则升级，见 [references/iteration-log.md](./references/iteration-log.md)（实测数据 [references/measurements/v50_module5_before_after.csv](./references/measurements/v50_module5_before_after.csv) 与四联对比图 [references/figures/v50_final_exam_before_after.png](./references/figures/v50_final_exam_before_after.png)）。
- **结构化可机检规则库与自动化校验脚本**：
  - 规则 Schema（含证据等级、来源追溯与量化门禁，Schema `5.0.1` / **78 条规则**）：[rules/pcb-design-rules.json](./rules/pcb-design-rules.json)（运行 [scripts/validate_rules.py](./scripts/validate_rules.py) 校核）；
  - 多格式原理图架构、跨 EDA 电路物理（KiCad 6–9 + 嘉立创EDA 均覆盖 `EN` 绝对耐压/晶振 $C_L$/SPDT 电源开关防短路/仪表放大器 `REF` 开环与 `C0G` 介质/极性反转/4 脚开关分网）、BOM/降额与 SCH↔PCB 一致性审查器：[scripts/sch_auditor.py](./scripts/sch_auditor.py)（单测：[scripts/test_sch_auditor.py](./scripts/test_sch_auditor.py)）；
  - 跨 EDA 正向整板布局、Pin-Swap 平面化与 ESD 第一防线（`MCU-ARCH-001`）审查器（原生支持 KiCad 5–10 `.kicad_pcb` 与嘉立创EDA `.epro2`/`.epru`，0–100 正向打分）：[scripts/placement_auditor.py](./scripts/placement_auditor.py)（单测：[scripts/test_placement_auditor.py](./scripts/test_placement_auditor.py)）；
  - 跨 EDA 坐标级量产 DFA 与 MLCC 防弯曲裂纹审查器（支持 KiCad `.kicad_pcb` 与嘉立创EDA `.epro2`/`.epru` 板边定向/螺丝应力/Mark/TP/丝印朝向）：[scripts/dfa_auditor.py](./scripts/dfa_auditor.py)（单测：[scripts/test_dfa_auditor.py](./scripts/test_dfa_auditor.py)）；
  - 多格式坐标级走线、正向拓扑走线美学（`RT-TOPO-001..004`）、功率电源铜皮岛（`PWR-POLY-001/002/003`）、品类守卫（`ANA-ARCH-001/002`）与内层禁铜硬门禁审查器（原生支持 KiCad 5–10 `.kicad_pcb`、嘉立创EDA `.epcb/.epcb2/.epru/.epro2` 与 `board.json`）：[scripts/route_auditor.py](./scripts/route_auditor.py)；
  - 商业级河流总线编队、单调 Pin-Swap、激光对齐过孔列阵、细间距直出扇出（`qfp_safe_fanout`）、分支保护倒角（`safe_chamfer_polyline`）、`L18` 自动回流地孔与通道克隆规划器（零依赖，支持嘉立创 JS 直出）：[scripts/bus_corridor_planner.py](./scripts/bus_corridor_planner.py)；
  - 净空验证几何拐角与八方向阶梯去碎线试改器（共线归并、焊盘/过孔狗腿对齐、多段阶梯化简、微折消除、`90°→45°` 斜切、`RT-11B` 长斜线约束）：[scripts/route_surgeon.py](./scripts/route_surgeon.py)；
  - 嘉立创 EDA 复用工作流工具（一键 `preflight` 离线铜距/非45°/异网穿体预检、`audit-all --strict-commercial` 全栈商业就绪总分 `SCH+PLACE+ROUTE+AESTH+POWER+ARCH+DFA`、`plan-nc-keepouts`、`render-layer`）：[scripts/lceda_workflow_helper.py](./scripts/lceda_workflow_helper.py)；
  - 自动化回归单元测试：[scripts/test_route_tools.py](./scripts/test_route_tools.py)；
  - 工程计算、原理图电路核算（含 `ldo-thermal` 线性稳压器热耗结温）与 DFM 自动化校核脚本：[scripts/pcb_calc.py](./scripts/pcb_calc.py)。

---

## 标准全流程工作流（设计 6 阶段 + 实板迭代闭环）

**严禁跳过前置阶段直接开始盲目走线。** 每个阶段必须满足对应门禁后方可进入下一阶段。

### 阶段 0：需求收敛与规则前置（Architecture & Rule-First）
1. 明确系统供电树（输入电压、各电源轨电流峰值与散热余量）、关键接口（USB/RS485/I2C/SPI/UART/ADC/传感器）、外壳/机械尺寸与连接器方向。
2. 确定目标板厂、层数（2 层 vs 4 层）、板厚、铜厚与可靠性等级（默认 IPC Class 2 + 嘉立创常规/免费工艺）。
3. 运行辅助脚本生成目标 DRC 参数基线，并核算大电流电源线宽、并联过孔数及高压安全间隙：
   ```bash
   python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py drc-template --layers 2 --tier free
   python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py trace --current 2.0 --layer external --copper-oz 1.0 --temp-rise 10
   python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py via --current 2.0 --via-size 24/12
   python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py clearance --voltage 24
   ```
4. **阶段门禁**：电源预算、板层叠构、DRC 规则表已明确，无拍脑袋估算。

### 阶段 1：原理图绘制、电路核算与三重签核（Schematic, Calc & Audit）
1. 按 [references/schematic-standards.md](./references/schematic-standards.md) 规划层次化分页架构（`>= 3` 页采用具名层级总线框图、0 孤儿页）、图内设计契约（电源预算、I2C 地址表、计算依据、布局强约束）与 Net Class。
2. 对照 [references/schematic-patterns-cookbook.md](./references/schematic-patterns-cookbook.md) 与原厂最新 Datasheet 完成电路设计与关键参数定量核算：
   ```bash
   python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py i2c-pullup --vdd 3.3 --cb-pf 150 --mode fast
   python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py buck-inductor --vin 24 --vout 5 --iout 2.0 --fsw-khz 500
   python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py diff-cmrr --gain 1.0 --tol-pct 0.1
   python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py sar-rc --bits 16 --csh-pf 45 --tacq-ns 400
   python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py xcap-bleeder --cx-uf 0.47 --vac-rms 265 --t-sec 2.0
   python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py pdn-ztarget --vrail 1.35 --ripple-pct 5 --imax-a 1.4
   python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py snubber-rc --f0-mhz 80 --vbus-v 48 --fsw-khz 40 --f1-mhz 40 --c-test-pf 1500
   python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py precharge-rc --vbus-v 48 --cbus-uf 2200 --r-pre-ohm 47
   python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py battery-life --capacity-mah 1000 --vbat-v 3.7 --r-div-top-kohm 1000 --r-div-bot-kohm 1000
   python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py crystal-cl --cl-pf 20 --cstray-pf 4.5 --c1-pf 30 --c2-pf 30
   python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py pin-absmax --vin-nom 12 --vin-max 24.4 --pin-absmax 7.0 --r-top-kohm 100 --r-bot-kohm 22 --v-en-on 1.22
   python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py ldo-thermal --vin 9 --vout 5 --iout-ma 80 --package TO-252 --v-dropout 2.0
   ```
3. 为所有电气器件绑定 100% 封装、完整 MPN/立创编号与降额规格（电容耐压/介质 `C0G/X7R`、晶振标称 `CL`、电阻功率/耐压、电感 $I_{\text{sat}}$、TVS $V_C < V_{\text{AbsMax}}$），未用引脚显式放 NC，跨磁珠供电补 `PWR_FLAG`；脚本/手工连线严格按符号真实引脚名（`A/K`、`+/-`、`EN`）绑定，严禁盲用几何位置，严禁后续在 PCB 直接手改焊盘网络。
4. **四重阶段门禁**：① EDA 原生 ERC 0 Error；② 运行 `scripts/sch_auditor.py <root.kicad_sch|root.sch|project.epro2> [--pcb-board board.json]` 退出码 `0`（`p0_count == 0`、0 `EN` 超压、0 晶振 $C_L$ 失配、0 反接/穿体短路、0 SCH↔PCB 漂移）；③ 逐模块框放大目视检查零文字压线/端口撞件；④ 逐项签核 [resources/design-review-checklist.md](./resources/design-review-checklist.md) 原理图项（含隔离器/`YC124`/RJ45/FPC 及极性三方脚号核对）。

### 阶段 2：机械约束与功能分区布局（Floorplan & Placement）
1. 导入板框，优先锁定固定结构件（安装孔、外部接插件、开关、显示/传感器、天线净空区）。
2. 按“电源区 / 数字核心区 / 模拟敏感区 / 接口与 ESD 防护区”划分区块与总线走廊（先对照 [references/layout-patterns-cookbook.md](./references/layout-patterns-cookbook.md) 套用对应模块几何范式，严禁把数字排针插在模拟通道中间），核心 IC 居中摆放，多通道模块采用单通道精雕 + 坐标克隆（Room Copy）。
3. 遵循“核心器件单面优先 + 关键外围紧贴”：去耦电容紧贴电源引脚、晶振紧贴时钟引脚、TVS 紧贴接口焊盘、DC-DC 输入电容/电感/二极管形成最小高频热环路。
4. **阶段门禁**：在锁定布线前即导出 **Phase 1 3D 预览**核查金属罩通孔件（拨动开关/DC 座/端子排）真实 3D 外壳距邻近 SMD `>= 2.0 mm`、无机械干涉；完成二端对称阻容 `0°/180°` 飞线解缠与 MCU/排针 Pin-Swap 平面化；并运行 `scripts/placement_auditor.py <board.epro2|board.kicad_pcb> --min-score 85` 确认正向布局分 `>= 85`（`p0_count == 0`、`intruding_headers == 0`、单带占比 `<= 43%`、`XingN <= 0.60`、`Y1↔L_SW >= 20 mm`），未达标禁止开始走线！

### 阶段 3：关键网络优先布线（Critical-First Routing）
按严格优先级并对照 [references/layout-patterns-cookbook.md](./references/layout-patterns-cookbook.md) 几何走廊范式依次布线（严禁直接用网格自动寻路拼出锯齿碎线），详见 [references/pcb-layout-routing.md](./references/pcb-layout-routing.md)：
1. **时钟与晶振**：最短最直、下方禁走无关线、外围包地屏蔽。
2. **DC-DC 开关电源与大电流主干**：最小 Hot Loop、宽线或铜皮、FB 远离 SW/电感并从输出电容后取样、先经去耦电容再进引脚。
3. **高速差分与敏感模拟信号**：固定阻抗线宽/间距、对内等长（`±5 mil`）、严禁跨参考面分割、换层必伴回流地过孔、距邻线 `>= 3W`。
4. **常规数字与低速接口**：45°/圆弧走线、相邻信号层正交、合理配置端接/阻尼/上拉。
5. **阶段门禁**：所有高优先级网络均具备连续低阻抗回流路径，无跨分割与长 Stub。

### 阶段 4：铺铜、缝合过孔、丝印与 DRC（Copper Pour, Silk & DRC）
1. 铺设完整参考地平面，清理孤铜（死铜）；在高频区域、板边与地平面空白处补充 GND 缝合过孔（Stitching Vias）。
2. 对焊盘与过孔合理添加泪滴（Teardrops）；核查片式小封装两侧热对称与热焊盘（Thermal Relief）防立碑。
3. 整理丝印（位号清晰、不压焊盘、明确极性/1 脚/接口功能/板名版本号）。
4. 重新灌铜（Refill Zones），执行完整 DRC、网表一致性检查（Parity Check）及**坐标级走线与内层禁铜门禁**：
   ```bash
   python .agents/skills/schematic-pcb-design/scripts/route_auditor.py <board.epro2|board.epru|board.json|board.kicad_pcb> --compact
   python .agents/skills/schematic-pcb-design/scripts/route_surgeon.py <board.epro2|board.json|board.kicad_pcb> --min-clearance-mm 0.14
   ```
5. **阶段门禁**：DRC 0 Error、**`free_space_right_angles == 0`、`free_space_acute_foldbacks == 0`、`dangling_stubs == 0`、`unprotected_nc_th_pads == 0`、`fragments_lt_0_5mm_pct <= 30%`（目标 `< 20%`）且 `short_jogs_pct <= 10%`**（`route_auditor.py` 退出码 `0`；脚本/网格布线后必经 `route_surgeon.py` 去碎线微折并回写复跑 DRC）、无未连飞线、无孤立铜皮、无丝印压焊盘。

### 阶段 5：DFM 校验与生产文件交付（DFM & Manufacturing Signoff）
1. 按 [references/dfm-manufacturing-jlcpcb.md](./references/dfm-manufacturing-jlcpcb.md) 检查板厂能力上限与 SMT 工艺要求（Mark 点、工艺边、阻焊桥、最小孔径与焊环）。
2. 使用脚本核查关键几何工艺、钢网面积比、拼板利用率与 MLCC 防弯曲裂纹应力：
   ```bash
   python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py dfm-check --layers 2 --tier free --trace-mil 6 --space-mil 6 --via-drill-mm 0.3 --via-pad-mm 0.6 --silk-width-mil 6 --silk-height-mm 0.8 --edge-copper-mm 0.5
   python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py stencil-ratio --length-mm 0.75 --width-mm 0.25 --thickness-mm 0.12 --shape rect
   python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py panel-util --board-w-mm 60 --board-h-mm 40 --nx 2 --ny 3 --method vcut --rail-mm 5
   python .agents/skills/schematic-pcb-design/scripts/dfa_auditor.py <board.kicad_pcb|board.epro2|board.epru>
   ```
3. 输出并复核全套生产包：Gerber + Excellon 钻孔 + BOM（含完整 MPN 与封装）+ CPL 坐标文件 + 独立顶/底层 2D 视图（断言底面图与顶面图哈希不同）与 3D 装配图，并用独立 Gerber 查看器复查各层对齐与开窗。
4. **阶段门禁**：`dfm-check` 全部通过，且 [resources/design-review-checklist.md](./resources/design-review-checklist.md) 全部关键项签核完成。

### 阶段 6：实板复盘与 Skill 持续迭代（Post-Board Retro & Skill Evolution）
每次完成一轮**原理图审图、PCB 布局布线机检（如 `lceda-layout-skill` 的 `route_score.py`/`cli_bridge.py --drc`）、嘉立创 DFM 反馈或实板焊接上电调试**后，执行闭环迭代：
1. **收集实测证据**：汇总本轮出现的 P0/P1 缺陷、走线反例、板厂工艺打回/加价原因或回板电气/温升/EMC 实测偏差。
2. **沉淀复盘日志**：按模板在 [references/iteration-log.md](./references/iteration-log.md) 追加一条带版本号与根因分析的记录。
3. **反向固化到规则与工具**：
   - 高频或致错率高的问题 → 升级为 [schematic-pcb-design.md](../../rules/schematic-pcb-design.md) 硬红线或 [design-review-checklist.md](./resources/design-review-checklist.md) P0 项；
   - 领域细节与电路反例 → 补充到对应 `references/*.md`；
   - 可量化校核的约束 → 写入 [scripts/pcb_calc.py](./scripts/pcb_calc.py) 并补充 `self-test` 断言。
4. **回归验证与同步**：运行 `validate_rules.py`、`test_sch_auditor.py`、`test_route_tools.py`、`test_dfa_auditor.py`、`pcb_calc.py self-test` 与 Markdown 链接检查全绿通过后，视用户确认同步推送至 `PCB-skill` 仓库。

---

## 回答与评审输出要求

当用户让你**设计电路、审查原理图/PCB、制定布线方案或排查硬件问题**时，输出必须：
1. **先给风险定级**：按 `P0 阻断投板（会导致不工作/烧板/无法制板）`、`P1 严重隐患（EMI/稳定性/良率风险）`、`P2 优化建议` 分级列出问题。
2. **附可验证数值依据**：涉及线宽、过孔、间距、阻抗、电容容值、终端电阻时，必须给出具体数值与标准来源（如 IPC-2221/2152、嘉立创工艺表或原厂 AN）。
3. **提供落地修正动作**：明确指出“改哪条网络 / 换什么封装参数 / 怎么重排器件位置 / 怎么设置 EDA 规则”。
