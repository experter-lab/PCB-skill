# PCB-skill — 原理图与 PCB 走线工程规范（Rules + Skill）

一套面向硬件工程师与 AI Coding Agent 的**原理图绘制、PCB 布局布线、DFM 制板工艺核查与工程计算**标准化规范与技能包。

融合嘉立创EDA/板厂 2 层与 4 层工艺边界（含 `JLC04161H-3313` vs `7628`）、Analog Devices（`MT-031`/`MT-070`/`MT-101`/`AN-772`）、TI（`SLOA089`/双反馈容性补偿及 `ADS1299`/`DEM-OPA-RGV`/`TPS7A8801`/`TPS7H3301`/`ADS1256`/`INA826` 官方 EVM 实板拆解）、ST（`AN2586`/`AN2867`）、Rick Hartley / Eric Bogatin / Henry Ott / Lee Ritchey 电磁场回流与去耦理论、Robert Feranec (FEDEVEL) & Phil's Lab（`STM32F4`/`STRF` 实板拆解）商业级手工工艺、EasyEDA Pro `FOC_LL Board2`、KiCad 10.0、Altium、Sierra Circuits 及 IPC-2221 / IPC-2152 / IPC-7351B / ISO 7089 标准。

---

## 目录结构

```text
.
├── AGENTS.md                                            # 通用项目级总规则入口（Rule-First 铁律）
├── README.md
└── .agents/
    ├── rules/
    │   └── schematic-pcb-design.md                      # 原理图与 PCB 硬性工程规则（数值基线与零报错门禁）
    └── skills/
        └── schematic-pcb-design/
            ├── SKILL.md                                 # 主技能（六阶段门禁工作流 + 渐进式披露索引）
            ├── rules/
            │   └── pcb-design-rules.json                # 结构化可机检规则库（Schema 5.0.1，78 条带证据等级与量化门禁）
            ├── references/
            │   ├── domain-01-precision-analog-10cases.md# 领域 1：精密模拟 10/10 经典实板专著 + 微观走线实测 + 前后试改图集
            │   ├── domain-02-smps-power-integrity-10cases.md # 领域 2：开关电源与电源完整性 10/10 经典实板专著 + 图集
            │   ├── domain-03-highspeed-digital-10cases.md # 领域 3：高速数字与差分串行总线 10/10 经典实板专著 + 图集
            │   ├── domain-04-rf-wireless-antenna-10cases.md # 领域 4：射频、无线通信与天线 10/10 经典实板专著 + 真圆弧/地孔墙图集
            │   ├── domain-05-motor-drive-bms-10cases.md # 领域 5：大功率电机驱动、GaN 逆变与 16S BMS 10/10 专著 + 图集
            │   ├── domain-06-hv-isolation-emc-10cases.md# 领域 6：高压安规隔离、230VAC 开槽与工业/车载抗扰 10/10 专著 + 图集
            │   ├── domain-07-hdi-bga-fpc-10cases.md     # 领域 7：高密 BGA / VIPPO / WCSP 与高速柔性 FPC 10/10 五维专著 + 图集
            │   ├── domain-08-embedded-sensor-fusion-10cases.md # 领域 8：USB-C PD / MEMS IMU / 音频 Codec / 多核飞控 10/10 五维收官专著 + 图集
            │   ├── reference-board-teardowns.md         # 跨领域真实大师 PCB/TI 官方 EVM + 反例板逐层拆解图鉴
            │   ├── floorplan-architecture-mastery.md    # v5.0 Module 1：整板布局学、12 商用板 vs 2 基线板对标与 Pin-Swap 平面化专著
            │   ├── power-polygon-cookbook.md            # v5.0 Module 2：功率电源铜皮造型学、12 商用电源板实测与 5 大 Buck/LDO 铜岛配方
            │   ├── topological-bus-routing-playbook.md  # v5.0 Module 3：商业级拓扑走线美学、12 大师板实测与河流总线编队算法手册
            │   ├── playbook-analog-multich.md           # v5.0 Module 4 (Track A)：8 块精密模拟板对标、前端零侵入守卫与 AD8231 V3 蓝图
            │   ├── playbook-mcu-multiio.md              # v5.0 Module 4 (Track B)：8 块工业 MCU 板对标、ESD 第一防线与 SmartParking V3 蓝图
            │   ├── layout-patterns-cookbook.md          # 9 大工程级几何布局与微观走线范式图谱（直接查表复用）
            │   ├── schematic-standards.md               # 原理图双 EDA 工程架构、48 块实板（236 页）审计与三重签核手册（v4.0）
            │   ├── schematic-patterns-cookbook.md       # 原理图 10 大核心电路范式与降额避坑手册（电源树/MLCC/I2C/电平/市电/引脚映射）
            │   ├── precision-analog-inamp-layout.md     # 精密模拟、仪表放大器 CMRR/RFI/C0G/REF<1Ω、保护环、开尔文与 LFCSP 工艺
            │   ├── learning-platforms.md                # 国内外权威大师与原厂学习平台清单与四阶段成长路线
            │   ├── pcb-layout-routing.md                # 布局分区、4层 S-G-G-S vs S-G-P-S 叠构、外层铺铜误区、低电感去耦与手工工艺
            │   ├── dfm-manufacturing-jlcpcb.md          # IPC-2152/2221/7351B/7525、MLCC 防弯裂纹、拼板、阶梯钢网、ICT DFT 与嘉立创 DFM
            │   ├── easyeda-pro-workflow-kit.md          # 嘉立创 EDA V4.1.x 实测安全 API 原语与 Phase 0-4 防返工标准清单
            │   ├── iteration-log.md                     # 实板反馈、踩坑复盘与 Skill 版本持续迭代日志（已正式发布 v5.0.1，78 条规则 + 双板 100/100 A+ 实证与实战复盘反哺）
            │   ├── measurements/                        # SHA-256 校验的原始工程来源、48 板原理图审计、逐网坐标量测与试改 CSV 数据库
            │   └── figures/                             # 白底抗锯齿出版级实板走线图集与直角试改前后对照图
            ├── resources/
            │   └── design-review-checklist.md           # 三阶段（原理图 / PCB / DFM）P0/P1 评审签核表
            └── scripts/
                ├── validate_rules.py                    # 规则库 JSON Schema 校验器（78 条规则）
                ├── sch_auditor.py                       # 跨 EDA 原理图架构/电路物理/BOM/降额/SCH↔PCB 审查器（KiCad 5-9 & EasyEDA .esch2/.epru/.epro2）
                ├── test_sch_auditor.py                  # 原理图审查器自动化回归单元测试（17 项单测）
                ├── placement_auditor.py                 # 跨 EDA 正向整板布局、2D 外框/Mark 阻焊圈（FLR-COURT-001）、Pin-Swap 与 ESD 第一防线审查器（含 DeviceName 回退）
                ├── test_placement_auditor.py            # 正向布局审查器自动化回归单元测试（9 项单测）
                ├── dfa_auditor.py                       # 跨 EDA 坐标级量产 DFA 与 MLCC 防弯曲裂纹审查器（KiCad .kicad_pcb + EasyEDA .epro2/.epru）
                ├── test_dfa_auditor.py                  # 量产 DFA 审查器自动化回归单元测试（5 项单测）
                ├── route_auditor.py                     # 多格式坐标级走线、离线铜距预检、异网 SMD 穿体（RT-33）、正向美学（RT-TOPO-*）、功率铜皮岛、品类守卫与内层禁铜审查器
                ├── bus_corridor_planner.py              # 商业级河流总线编队、单调 Pin-Swap、细间距直出扇出、分支保护倒角、L18 自动回流地孔与通道克隆规划器
                ├── route_surgeon.py                     # 净空验证几何拐角与八方向阶梯去碎线试改器（90°→45°、焊盘狗腿对齐、阶梯化简）
                ├── test_route_tools.py                  # 规则、离线预检、走线美学、总线走廊、功率铜皮与品类守卫自动化回归单元测试（19 项单测）
                ├── lceda_workflow_helper.py             # 嘉立创 EDA 复用工作流助手（preflight / audit-all --strict-commercial / plan-nc-keepouts / render-layer）
                └── pcb_calc.py                          # 零依赖 Python 电路/晶振CL/AbsMax/LDO结温/PDN/DFA 核算与嘉立创 DFM 校核工具（20 类）
```

---

## 快速使用

### 1. 在硬件项目中直接启用（推荐）
将本仓库中的 `AGENTS.md` 与 `.agents/` 目录复制到你的硬件项目根目录，Antigravity 等支持 `.agents/` 规范的 Agent 会自动发现规则与 `schematic-pcb-design` 技能。

### 2. 作为全局 Skill 跨项目复用
将 `.agents/skills/schematic-pcb-design` 复制到你的全局技能目录（例如 `~/.agents/skills/schematic-pcb-design`）。

### 3. 独立运行工程计算与 DFM 校核脚本（Python 3，零第三方依赖）

```bash
# 校验规则库 Schema（78 条）+ 四大引擎 50 项单元测试 + 20 类计算器自测
python .agents/skills/schematic-pcb-design/scripts/validate_rules.py
python .agents/skills/schematic-pcb-design/scripts/test_sch_auditor.py
python .agents/skills/schematic-pcb-design/scripts/test_placement_auditor.py
python .agents/skills/schematic-pcb-design/scripts/test_route_tools.py
python .agents/skills/schematic-pcb-design/scripts/test_dfa_auditor.py
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py self-test

# 跨 EDA 正向整板布局、2D 外框/Mark 阻焊圈（FLR-COURT-001）与 ESD 第一防线门禁（商业级 >=85）
python .agents/skills/schematic-pcb-design/scripts/placement_auditor.py board.epro2 --min-score 85

# 0.2s 离线铜距/非45°/异网SMD穿体预检（RT-FANOUT-001）+ 全栈商业就绪一键验收（--strict-commercial >=88）
python .agents/skills/schematic-pcb-design/scripts/lceda_workflow_helper.py preflight board.epro2
python .agents/skills/schematic-pcb-design/scripts/lceda_workflow_helper.py audit-all board.epro2 --strict-commercial
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py ldo-thermal --vin 9 --vout 5 --iout-ma 80 --package TO-252 --v-dropout 2.0

# 跨 EDA 坐标级量产 DFA 与 MLCC 防弯曲裂纹审查（支持 .kicad_pcb / .epro2 / .epru）+ 晶振 CL / 引脚 AbsMax / 钢网 / 拼板核算
python .agents/skills/schematic-pcb-design/scripts/dfa_auditor.py board.epro2
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py crystal-cl --cl-pf 20 --cstray-pf 4.5 --c1-pf 30 --c2-pf 30
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py pin-absmax --vin-nom 12 --vin-max 24.4 --pin-absmax 7.0 --r-top-kohm 100 --r-bot-kohm 22 --v-en-on 1.22
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py stencil-ratio --length-mm 0.24 --width-mm 0.24 --thickness-mm 0.12 --shape circle
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py panel-util --board-w-mm 60 --board-h-mm 40 --nx 2 --ny 3 --method vcut --rail-mm 5

# 多格式原理图架构、BOM/降额与电路陷阱审查（KiCad 5-9 .kicad_sch/.sch & EasyEDA .esch2/.epro2）
python .agents/skills/schematic-pcb-design/scripts/sch_auditor.py root.kicad_sch

# 原理图电路关键参数定量核算（I2C 上拉边界 / Buck 电感 / X2 泄放电阻 / 差分 CMRR / SAR ADC RC）
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py i2c-pullup --vdd 3.3 --cb-pf 150 --mode fast
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py buck-inductor --vin 24 --vout 5 --iout 2.0 --fsw-khz 500
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py xcap-bleeder --cx-uf 0.47 --vac-rms 265 --t-sec 2.0
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py diff-cmrr --gain 1.0 --tol-pct 0.1
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py sar-rc --bits 16 --csh-pf 45 --tacq-ns 400

# 电源完整性 / 功率级 / 低功耗核心核算（PDN 目标阻抗反谐振 / RC Snubber / 预充能量 / 锂电休眠漏流）
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py pdn-ztarget --vrail 1.35 --ripple-pct 5 --imax-a 1.4
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py snubber-rc --f0-mhz 80 --vbus-v 48 --fsw-khz 40 --f1-mhz 40 --c-test-pf 1500
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py precharge-rc --vbus-v 48 --cbus-uf 2200 --r-pre-ohm 47
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py battery-life --capacity-mah 1000 --vbat-v 3.7 --r-div-top-kohm 1000 --r-div-bot-kohm 1000

# 多格式坐标级走线审查（支持 KiCad 5-9 .kicad_pcb / EasyEDA .epcb/.epcb2/.epro2 / board.json）
python .agents/skills/schematic-pcb-design/scripts/route_auditor.py board.kicad_pcb --compact

# 离线净空验证几何拐角试改（90°→45° 斜切 + 微碎折消除 + 共线归并，重算边到边铜距）
python .agents/skills/schematic-pcb-design/scripts/route_surgeon.py board.kicad_pcb --min-clearance-mm 0.14

# 估算走线载流最小线宽（IPC-2221 + IPC-2152 双重参考）
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py trace --current 2.0 --layer external --copper-oz 1.0 --temp-rise 10

# 估算大电流换层并联过孔数量
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py via --current 1.8 --via-size 24/12

# 计算换层信号过孔的最小合法异网中心距与 L18 (<=1.0 mm) 伴随回流地孔窗口
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py via-pitch --via-drill-mm 0.30 --via-pad-mm 0.60 --copper-clr-mil 6.0

# 查询 IPC-2221 电气间隙（支持 AC RMS 自动转峰值电压）
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py clearance --voltage 230 --ac-rms

# 核算仪表放大器 REF 基准引脚源阻抗与 CMRR 劣化（ADI < 1 Ω 铁律）
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py ref-cmrr --r-series-ohm 0 --trace-length-mm 50 --trace-width-mm 0.50 --r-internal-ohm 14000

# 校核 ISO 7089 螺丝/垫片安装孔禁布直径（M2 / M2.5 / M3 / M4）
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py mounting-hole --size M3 --actual-keepout-mm 8.0

# 校核嘉立创 2 层 / 4 层免费或标准打样工艺参数（含免费打样 <=100x100 mm 板框核查）
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py dfm-check --layers 4 --tier free --trace-mil 6 --space-mil 6 --via-drill-mm 0.3 --via-pad-mm 0.6 --silk-width-mil 6 --silk-height-mm 0.86 --edge-copper-mm 0.4 --board-w-mm 95 --board-h-mm 75

# 一键生成 EDA DRC 规则基线（支持 markdown / json）
python .agents/skills/schematic-pcb-design/scripts/pcb_calc.py drc-template --layers 4 --tier standard
```

---

## 核心工程方法论

1. **规则先于布局（Rule-First）**：先定板厂工艺、层数叠构与 IPC 等级并配置 DRC，再摆件布线。
2. **数据手册优先（Datasheet-First）**：引脚定义、去耦、内核电容（如 `VCAP`）、封装尺寸均以原厂 Datasheet 为唯一依据。
3. **关键回流不可破坏**：高速信号、时钟线、差分对下方必须保持连续参考平面，严禁跨分割；两层板优先保证底层完整 GND。
4. **先电容后引脚**：供电路径须先经去耦电容焊盘再进芯片电源引脚，电容地孔紧靠焊盘就近入地。
5. **全流程门禁与实板迭代闭环**：`架构与规则前置 → 原理图 ERC 0 Error → 机械与分区布局 → 关键网络优先布线 → 铺铜/丝印/DRC 0 Error → DFM 与 Gerber/BOM/CPL 复查 → 实板复盘反哺规则与脚本升级`。

---

## v5.0.0 实板闭环大考验证（70 分基线 → `100/100 A+` 商业级）

两块 4 层 `S-G-G-S` 实板均在 **EasyEDA Pro V4.1.148** 中按本 Skill 规范完整重塑并导出全套 Gerber/BOM/CPL（详细实测见 [v50_module5_before_after.csv](.agents/skills/schematic-pcb-design/references/measurements/v50_module5_before_after.csv) 与 [v50_final_exam_before_after.png](.agents/skills/schematic-pcb-design/references/figures/v50_final_exam_before_after.png)）：

| 实板项目 | 版本 | 官方严格 DRC | `SCH` | `PLACE` | `AESTH` | `POWER` | `DFA` | 物理四维分 | 全栈商业总分 | 关键物理指标跃升 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **`AD8231_3CH_2StageFilter`** (3通道精密模拟, 135器件) | V2 基线 | `0` | `100` | `63 (D)` | `55 (D)` | `72 (C)` | `100` | `66 (C)` | `75 (C)` | `Int=2`, `ColMax=49.3%`, `Decap=75%`, `SkinnyPwr=69%`, `FE_Xing=10` |
| **`AD8231_3CH_2StageFilter`** (`100×76mm 4L S-G-G-S`) | **V3 重塑** | **`0`** | **`100`** | **`100 (A+)`** | **`100 (A+)`** | **`100 (A+)`** | **`100`** | **`100 (A+)`** | **`100 (A+)`** | `Int=0`, `ColMax=26.1%`, `Decap=100%`, `Polys=8/Skinny=0%`, `FE_Xing=0`, `DetP90=1.28×` |
| **`SmartParking_6Slot_4L`** (工业STM32+Buck+RS485, 108器件) | V2 基线 | `0` | `100` | `71 (C)` | `62 (D)` | `90 (A)` | `100` | `75 (C)` | `82 (B)` | `Edge=76.9%`, `XingN=0.858`, `Y1↔L1=18.1mm`, `ESD=50%`, `AsymCh=2`, `Orth=88.7%` |
| **`SmartParking_6Slot_4L`** (`95×75mm 4L S-G-G-S`) | **V3 重塑** | **`0`** | **`100`** | **`100 (A+)`** | **`100 (A+)`** | **`100 (A+)`** | **`100`** | **`100 (A+)`** | **`100 (A+)`** | `Edge=100%`, `XingN=0.244`, `Y1↔L1=30.1mm`, `ESD=100%`, `Polys=8/Skinny=0.8%`, `AsymCh=0`, `DetP90=1.19×` |
