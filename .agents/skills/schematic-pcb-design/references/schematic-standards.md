# 原理图工程架构、制图标准与签核手册（Schematic Standards — v4.0）

> **目标**：将原理图从“能连上飞线的 60 分草稿”升级为 **100/100 工业量产级设计契约（Design Contract）**——图纸本身即为活的系统架构图、可采购的精确 BOM、可追溯的电气降额依据，以及 PCB 布局布线工程师与固件工程师无需口头沟通即可 100% 还原意图的单一事实源（Single Source of Truth）。
>
> **实证基础**：基于本项目自动化脚本 [`scripts/sch_auditor.py`](../scripts/sch_auditor.py) 对全 8 大工程领域 **48 块开源实板（共 236 张原理图）**的跨平台量化审计（完整 CSV 见 [`measurements/all_domains_schematics_summary.csv`](./measurements/all_domains_schematics_summary.csv) 及 `domain01–08_schematics.csv`），并融合 KiCad 5–9、嘉立创 EDA 专业版（`lceda-sch-rules`）、TI / ADI / ST 官方应用笔记（AN2586 / AN4488 / AN2867 / SLVA888C）及真实回板勘误复盘。
>
> **配套电路范式**：涉及电源树、降额计算、模拟前端、开关电源、I2C/电平转换、栅极驱动、市电前级、引脚功能审图等具体电路拓扑与选型公式时，直接查阅 [`references/schematic-patterns-cookbook.md`](./schematic-patterns-cookbook.md)。

---

## 一、48 块实板（236 页）跨 8 领域原理图量化审计全景

下表汇总 8 大工程领域代表性实板的实测指标（直接由 `scripts/sch_auditor.py` 跑出，数据见 [`measurements/all_domains_schematics_summary.csv`](./measurements/all_domains_schematics_summary.csv)），直观呈现 **100 分工业标杆**与 **60 分典型失误**的本质分野：

| 领域 | 实板案例 | 评分/等级 | 图页(+孤儿) | 器件数 | H-Label / G-Label | 封装绑定 | MPN 绑定 | 电容耐压/介质标注 | 图内注释 | 核心工程启示（正面标杆 / 真实缺陷） |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| D1 精密模拟 | `OpenCOVG_DAQ_v2` | **100 (A+)** | 9 (+0) | 295 | 153 / 10 | 100.0% | 89.1% | 43.3% | 83 | 多实例复用子页（4×DAC + 4×ADC 同一模板）、图内 MUX 真值表与基准输出阻抗标注 |
| D1 精密模拟 | `BenchPod_Analog_DAQ` | **95 (A+)** | 9 (+0) | 287 | 32 / 9 | 100.0% | 100.0% | **0.0%** | 72 | 架构与 MPN 满格，但 137 颗电容画布未标耐压/介质（易错装 X5R 进模拟滤波器） |
| D1 精密模拟 | `OpenBCI_Ganglion` | **73 (C)** | 4 (+0) | 140 | **0 / 105** | 100.0% | **0.0%** | 0.0% | 17 | 典型多页“全局标签汤”且 BOM 零 MPN 追溯 |
| D2 开关电源 | `TPS54308` / `MP1584` | **85 (B)** | 1–2 (+0) | 16–18 | 0–5 / 0 | 100.0% | **5.6–6.2%** | **0.0%** | 4–11 | 开源参考电路通病：仅标容值不标耐压/X7R/纹波电流与电感 $I_{\text{sat}}$ |
| D3 高速数字 | `Antmicro_ECP5_DC_SCM` | **88 (A)** | 10 (+0) | 489 | **0 / 788** | 100.0% | 100.0% | 42.9% | 138 | BOM/注释极佳，但 788 个全局标签使顶层 9 个子页变成空壳框，被迫贴静态框图 |
| D3 高速数字 | `JulianCoy_Zynq_8L` | **78 (B)** | 8 (+2) | 295 | 0 / 501 | 100.0% | 100.0% | 1.5% | 42 | **2 个孤儿图页（`SD_USB.sch`/`hdmi.sch`）** + 501 全局标签汤 + 仅 1.5% 电容耐压标注 |
| D4 射频天线 | `HackRF_OperaCake` | **100 (A+)** | 1 (+0) | 152 | 0 / 0 | 100.0% | 96.6% | **100.0%** | 49 | 射频原理图标杆：100% 电容耐压/介质标注 + 49 条射频路径/开关逻辑注释 |
| D4 射频天线 | `LibreVNA_6GHz_6L` | **78 (B)** | 11 (+0) | 592 | **0 / 212** | 100.0% | 20.5% | 49.6% | 54 | 电源树极佳（6V Boost + 11 颗隔离 LDO），但 11 页仅用全局标签且缺 80% MPN |
| D4 射频天线 | `Fred_ESP32S3_4L` | **65 (C)** | 1 (+0) | 29 | 0 / 0 | **17.2%** | 0.0% | 0.0% | 5 | **24 颗器件未在原理图绑定封装**（在 PCB 手改封装未反标，改版极易飞线崩坏） |
| D5 电机 BMS | `LibreSolar_BMS_C1` | **100 (A+)** | 5 (+0) | 209 | **71 / 0** | 100.0% | **99.4%** | **82.5%** | 37 | **全库最干净 KiCad 9 范本**：0 全局标签、图内电荷泵公式、`NT1` 星形接地点、0R 隔离跳线 |
| D5 电机 BMS | `mjbots_moteus_x1` | **100 (A+)** | 14 (+0) | 151 | 122 / 81 | 100.0% | 94.7% | 52.5% | 9 | 14 页高功率 FOC 架构清晰，100% 封装与高 MPN 覆盖 |
| D6 高压隔离 | `ESPGate` / `TouCAN` | **95 (A+)** | 1–6 (+0) | 97–174 | 0–49 / 0–82 | 98.8–100% | 92.6–97.1% | **0.0%** | 8–46 | 高压/隔离板普遍遗漏画布级电容耐压（`Y2/X2` 与 `50V/1kV` 必须明文标出！） |
| D6 高压隔离 | `OpenEVSE_v5` / `Deurnode` | **85 (B)** | 1 (+0) | 38–108 | 0 / 0–31 | 100.0% | 0–5.3% | 0–11.1% | 5–27 | 目视抓出硬伤：`OpenEVSE v5` 单页叠字且单电阻承压 `340 Vpk`；`Deurnode` `ESP32 GPIO36/39` 缺外置上拉、`A4988` 缺 `VMOT` 电容 |
| D7 HDI/FPC | `Antmicro_CM4_Base` | **100 (A+)** | 9 (+0) | 404 | **66 / 14** | 100.0% | **100.0%** | 71.9% | **82** | **工业级 100 分巅峰**：顶层 Typed Bus 框图、世纪分段位号、电源/I2C 表、4 级二供、0R 22.4A 调试断口 |
| D7 HDI/FPC | `OrangeCrab_r0.2.1` | **78 (B)** | 7 (+1) | 160 | **0 / 298** | 100.0% | 100.0% | 6.8% | 31 | 反面教材：孤儿页 `decopling.sch`、298 全局标签汤、仅 6.8% 电容耐压标注与过时 `1V5` 注释 |
| D8 嵌入式 | `Pandore_CS4272` | **100 (A+)** | 25 (+0) | 626 | **204 / 0** | 100.0% | **100.0%** | **98.3%** | 41 | **最深刻教训**：画图与 ERC 满分，却因未做“引脚功能净表核验”回板连踩 3 个 P0 硬伤（`SDA/SCL` 接反、`YC124` 排阻旋转、RJ45 顺号错配） |
| D8 嵌入式 | `AnyShake_ICM42688P` | **85 (B)** | 1 (+0) | 20 | 0 / 0 | 100.0% | 0.0% | 0.0% | 0 | `sch_auditor.py` 自动命中 `SCH-LEVEL-001`：**`TXB0104PW` 推挽转换器挂在 `SCL_SCLK/SDA_DIN` 上**（I2C 带上拉会振荡！） |

> **跨 48 块实板的三大统计发现**：
> 1. **超过 60% 的开源板电容耐压/介质标注率为 `0%`**：哪怕在精密模拟（`BenchPod` 137 颗）和高压隔离（`TouCAN`/`ESPGate`/`IronNode`）工程中也普遍漏标，导致贴片时极易误用低耐压 X5R/Y5V，引发 DC-Bias 容值腰斩或耐压击穿。
> 2. **多页板泛滥“全局标签汤（Global-Label Soup）”**：`Antmicro ECP5`（788 个）、`Artix`（752 个）、`JulianCoy`（501 个）、`OrangeCrab`（298 个）、`LibreVNA`（212 个）均因 0 层级标签而失去顶层数据流可读性；一旦升级为 `LibreSolar BMS-C1` / `Antmicro CM4` / `Pandore` 的层次化顶层框图，可读性与跨页纠错率质变跃升。
> 3. **画图满分 ≠ 电路零错（`Pandore` 定律）**：ERC 只验证“同名网络连通、引脚电气类型不冲突”，**绝不验证芯片功能映射是否正确、降额是否足够、电平转换器是否与开漏总线兼容**——必须叠加 `sch_auditor.py` + 引脚功能对照表 + 降额核算三重门禁！

---

## 二、图纸架构、分页规范与双 EDA 统一制图标准

### 2.1 层次化分页架构（Rule `SCH-HIER-001`）

1. **单页密度上限**：
   - A4 图纸单页建议 **20–50 个器件、2–4 个清晰功能区**；复杂主控/BGA 可用 **A3**。超过密度立即按功能域拆页（严禁像 `OpenEVSE v5` 把全系统 100+ 器件与高压继电器硬塞在一页上互相叠字）。
   - 标准页序：**`1. 顶层架构框图 → 2. 电源树与保护 → 3. 主控/FPGA 核心 → 4. 时钟/复位/调试 → 5. 存储/高速总线 → 6. 模拟/传感器/功率驱动 → 7. 对外接口与 ESD`**。
2. **多页工程必须层次化（杜绝全局标签汤）**：
   - **KiCad 工程（`>= 3` 页）**：顶层页必须绘制**真实连线的层次化子页框图**（`Hierarchical Sheet` + `Hierarchical Pin` + Typed `Bus Alias`），子页信号通过 `Hierarchical Label` 进出顶层；全局标签（`Global Label`）仅限电源符号与极少数全局复位/测试信号，严禁出现 `0` 个层次标签配几十上百个全局标签的空壳顶层页。
   - **多通道同构复用**：像 `OpenCOVG DAQ v2`（4 路 DAC + 4 路 ADC）或双路电机驱动，多路相同电路优先复用同一个子页模板（KiCad Multi-Instance Sheet）或 100% 同坐标克隆页（EasyEDA Pro `4_DRV_M0` / `5_DRV_M1`），避免“改了通道 1 忘改通道 2”。
   - **零孤儿图页（0 Orphan Sheets）**：工程目录下任何不再引用的旧版 `.kicad_sch`/`.sch` 必须立即删除或移入 `archive/`，严禁留在原理图同级目录误导审图与 BOM 脚本（反例：`OrangeCrab` `decopling.sch`、`ButterStick` `TestPonts.kicad_sch`、`JulianCoy` `SD_USB.sch`/`hdmi.sch`）。
3. **跨平台制图纪律对照（KiCad vs 嘉立创 EDA 专业版）**：

| 维度 | KiCad 6–9 标准做法 | 嘉立创 EDA 专业版（协同 `lceda-sch-rules`） |
|---|---|---|
| **图幅与标题栏** | 标准 A4/A3 图框；必填工程名、页名、页码 `k/N`、硬件版本号 `Rev`、日期、作者 | 原点 `(0,0)` 放 `Drawing-Symbol_A4`；右下标题栏 **`X∈[460,1160], Y∈[10,190]` 硬禁布区**，右下框底 `Y≥230`，左下探框 `X_right≤445` |
| **模块化分区** | 层次化子页 + 页内虚线矩形框分块 + 粗体大标题 | 短虚线钢蓝圆角框（`#4A7EBB`, `SHORT_DASH`, `w=1`, `r=6`）+ 深蓝粗体标题（`#1F4E79`, `12pt`, 左上角内偏 `(+12,-18)`）；框间缝 `15`，0 器件/导线越框 |
| **栅格与信号流** | 锁定 `50 mil / 100 mil` 栅格；主信号**左进右出**，正电源**朝上**，地符号**朝下** | 100% 锁死 `5`（50 mil）副栅格、优先 `10`；全局 **`isMirror=false`**；IC 100% `0°` 正放；串联件水平、并联/上下拉件垂直 |
| **导线与颜色** | 纯正交 `0°/90°`；禁止四线十字连通（拆为两个 T 型节点）；长距离跨区改用网络标签/总线 | 100% 纯正交；**正电源线全工程统一红粗线 `#D90000`, `w=2`**，信号/地线默认主题色 `w=1`（禁手动涂绿 `#008800`）；引脚直出短桩 `≥10`（MCU 齐平扇出 `65`） |
| **网络符号与分域地** | 电源用 `power:*` 符号，跨磁珠/无源元件供电后显式挂 **`PWR_FLAG`**；不同地用清晰符号（`GND`/`GNDA`/`GNDP`）并通过 `NetTie` 单点桥接 | 弃用裸 `NETLABEL`，统一用 `Power`/`Ground`/`Netport-BI/IN/OUT`（左 `180°`、右 `0°`，**禁贴脚**、**禁密集引脚竖挂 `90°/270°` 叠字**）；分域地强区分 `Ground-GND`/`Ground-PGND`/`Ground-AGND` |
| **画布属性可见性** | 仅展示位号与关键规格值（如 `10uF 25V X7R`）；隐藏封装名、URL、长描述，保持零文字碰撞 | 画布 **仅显 `Designator` + `Name`**，100% 隐藏 `Footprint`/`MPN`/`Supplier Part` 于属性表内；文字零压线零重叠 |

### 2.2 位号分段与网络命名规范

1. **世纪分段或按页递增位号（拒绝全板乱跳）**：
   - 多页工程推荐按图页采用世纪段（Sheet 1: `R101/C101/U101`，Sheet 2: `R201/C201/U201`，如 `Antmicro CM4`）或按页顺序递增（页 1 `C1–C19`、页 2 `C20–C30`）；严禁任何位号保留 `?`（未编号直接判 **P0 阻断**）。
2. **网络命名 `UPPER_SNAKE_CASE` 铁律**：
   - 统一全大写下划线，带模块/通道前缀（如 `M0_PWM_AH`、`ADC_CH1_P`、`I2C1_SDA`、`ETH_TXD0`）；禁止中文、空格与裸默认网名 `Net-(R1-Pad2)` 跨区飞线。
   - **电压轨写法**：用大写 `V` 替小数点并标明域归属（`+3V3_DIG`、`+3V3_ANA`、`+5V_VBUS`、`+1V8_FPGA`、`VREF_2V5`）。
   - **低电平有效写法**：统一用前缀 `N` / `n`（如 `NRST`、`SPI_NCS`、`M0_NFAULT`，EasyEDA 禁用 `~`/`/`/`!` 防乱码；KiCad 若用 `~{RST}` 需全工程统一）。
   - **差分对严格成对**：统一使用 `_P`/`_N`（如 `USB_DP`/`USB_DN` 或 `MIPI_CLK_P`/`MIPI_CLK_N`），绝不可混用 `CAN+` 配 `CAN_N`。

---

## 三、图内“设计契约（In-Canvas Design Contracts）”规范

顶级工业原理图（`Antmicro CM4 Baseboard` 82 条注释、`LibreSolar BMS-C1` 37 条注释、`OpenCOVG DAQ` 83 条注释）与普通原理图的最大差距，在于**把关键设计意图直接写进原理图画布**：

1. **顶层页必含“系统级契约表”**：
   - **电源树与电流预算表**：列出每条电源轨的输入源、输出电压、最大峰值电流、供电芯片与使能顺序（例：`12V → 5V/3A (TPS54302) → 3V3/1A (LMR38010)，ESP32-C3 峰值需求 ≥ 500 mA`）。
   - **I2C / SPI 地址与总线分配表**：列出每条 I2C 总线上所有从机的 7-bit 十六进制地址、电平域与上拉阻值，杜绝地址冲突。
   - **阻抗与等长约束说明**：直接标注关键网络阻抗目标（如 `USB 90 Ω ±10%`、`DDR3 50 Ω SE / 100 Ω Diff`、`RGMII ±50 mil`）以及是否含过孔 `vialength`（借鉴 `ButterStick r1.0` 顶层 `LENGTH MATCHING` 表格）。
2. **子页关键电路旁必含“局部设计说明”**：
   - **关键参数计算依据**：如 `LibreSolar BMS-C1` 在电荷泵电容旁直接写 `"CP = n_MOS × C_iss × 10 = 640 nF → Choose 1 uF"`，或在分压旁写 `"Vref = 1.0 V → Vout = 1.0 × (1 + 82k/35.7k) = 3.30 V"`。
   - **布局强约束直通 PCB 工程师**：对去耦电容/滤波/采样/屏蔽区直接加框注明，如 `"Place C104/C105 < 2 mm from U1 pins 70, 72, 74"`、`"Kelvin sense directly on R_shunt pads"`、`"Keep > 3 mm creepage between PRI and SEC"`。
   - **真值表与固件陷阱提醒**：在多路开关、硬件 Strap 电阻、中断合并引脚旁写清电平含义（如 `OpenCOVG` `"0 ==> B to D, 1 ==> A to D"`、`Antmicro CM4` `"Configure IOCON.MIRROR = 1 in firmware"`、`LibreSolar` `"WAKE floats in normal mode, pulled to 5 V in SHUTDOWN"`）。
   - **改版同步铁律**：每次改版必须复核全部画布文字，严禁残留过时电压/旧针数注释（反例：`OrangeCrab` 残留 `1V5` 旧注释）。

---

## 四、符号、封装、BOM 与降额属性强制绑定（Rules `SCH-BOM-001` & `SCH-DERATE-001`）

1. **多单元功能拆解符号（拒绝“引脚顺号大黑盒”）**：
   - 大于 48 脚的 MCU/FPGA/Codec/高速桥片，**严禁按物理封装引脚号顺序（1, 2, 3…）堆成一个无法阅读的大方块**；必须拆分为多单元功能符号（如 `Unit A: Power & Ground`、`Unit B: Clock/Reset/Debug`、`Unit C: Analog/ADC`、`Unit D: High-Speed Bus/GPIO`）。
   - 符号建库时逐脚对照原厂最新 Datasheet 核对引脚号、名称、电气类型（`Power Input`/`Power Output`/`Input`/`Output`/`Bidirectional`/`Open Collector`/`Passive`）；**严禁隐藏电源/地引脚**。
2. **封装与 BOM 属性门禁（`SCH-BOM-001`）**：
   - **封装绑定率必须 = `100%`**（所有物理电气器件；测试点/安装孔/SPICE 虚拟件需显式标 `(on_board no)` 或机械类型）；严禁在 PCB 阶段手动替换封装而不反标回原理图（反例：`Fred_ESP32S3` 仅 17.2% 绑定）。
   - **MPN / 供应商料号（立创编号 `Cxxxxxx` / DigiKey / Mouser）**：量产板必须 **`100%`**，原型板建议 **`≥ 85%`**；核心缺货风险料（电源 IC、MOSFET、连接器、LDO）在属性或注释中列出 **Second Source（二供替代料）**。
   - **DNP / DNI（不焊接）显式化**：占位调试电阻、预留滤波位必须在属性勾选原生 `DNP`（同步排除出 BOM / 贴片坐标）并在画布明文显示 `DNP`，不可仅靠口头说明。
3. **无源器件画布级降额标注（`SCH-DERATE-001`）**：
   - **电容**：画布 `Value` 或可见规格中必须明确 **容值 + 耐压 + 介质**（如 `10uF 25V X7R`、`22pF 50V C0G`、`100nF 50V X7R`、`4.7nF 250VAC Y2`）。凡涉及直流偏压敏感的 MLCC（`≥ 1 µF`），选型前必须核对 DC-Bias 降额曲线（详见 `schematic-patterns-cookbook.md` §2）。
   - **电阻**：常规阻值外，凡涉反馈分压/差分放大/电流采样/限流/市电分压，必须明文标注 **精度 + 功率（或耐压）**（如 `10.0k 0.1% 25ppm`、`10mR 1% 2W 2512`、`220k 1% 1206 200V`）。
   - **电感 / 磁珠**：标明 **感值 + 饱和电流 $I_{\text{sat}}$（或额定电流）+ DCR / 阻抗频率**（如 `22uH 2.5A Isat`、`120R@100MHz 2A`）。

---

## 五、MCU 最小系统与通用接口核心核查基线

以 STM32（`AN2586` / `AN4488` / `AN2867`）及 ESP32 / 通用 ARM MCU 为代表：

1. **电源与去耦（`VDD`/`VDDA`/`VREF+`/`VBAT`/`VCAP`）**：
   - 每个 `VDD` 紧邻 1 颗 **`100 nF` X7R**（画在对应引脚旁，便于 PCB 继承）+ 全片 `4.7–10 µF` 储能。
   - `VDDA` 经 `120–600 Ω@100MHz` 磁珠或 RC 滤波接 `VDD`，并联 `100 nF + 1 µF` 至 `VSSA`（跨磁珠后在 KiCad 中补 `PWR_FLAG`）。
   - `VBAT` 不接纽扣电池时必须直连 `VDD`，严禁悬空。
   - **`VCAP1/VCAP2`（STM32F4/F7/H7 内部稳压内核电容）**：必须严格按手册放低 ESR **`2.2 µF`（双脚）或 `4.7 µF`（单脚）**，**严禁错放 `100 nF` 或直连 `VDD`**（直连 `VDD` 直接烧芯片！）。
2. **时钟（HSE/LSE）**：
   - 负载电容公式：$C_L = \frac{C_{L1} C_{L2}}{C_{L1} + C_{L2}} + C_{\text{stray}}$（$C_{\text{stray}} \approx 3\text{–}5\text{ pF}$），**必须用 `C0G/NP0` 介质**；按 `AN2867` 在 `OSC_OUT` 侧预留串联阻尼电阻 $R_S$（`0 Ω` 占位或实测阻值）防止驱动过载老化。
3. **复位（`NRST`）与启动（`BOOT0` / ESP32 Strapping Pins）**：
   - `NRST` 就近对地接 `100 nF`；对工业/电机/电池慢爬升供电系统，**不得仅靠裸 RC 电容上电复位**，必须使用带精确阈值与延迟的专用复位监控 IC（`SCH-RESET-001`，详见 `cookbook §6`）。
   - `BOOT0` 经 `10 kΩ` 下拉至 GND 并预留拉高救砖口；ESP32 系列严格核查 `GPIO0/GPIO2/GPIO12/GPIO15` 启动 Strap 电平，**且铭记 ESP32 `GPIO34–39` 为纯输入脚、无内部上下拉电阻**（`Deurnode 230V` 实板踩坑：光耦输出直连 `GPIO36/39` 未加外部上拉导致常态浮空误触发！）。
4. **未用引脚与调试口**：
   - 所有有意悬空的输出/未用脚必须显式放置 **NC（No-Connect）**；芯片手册要求固定拉高/拉低/接地的控制脚（`EN`、`WP`、`HOLD`、`ADDR`、`VREF`）严禁悬空。
   - 调试口（SWD/JTAG）固定包含 `VTREF/VDD`、`SWDIO`、`SWCLK`、`GND`、`NRST` 五线并做防呆丝印。

---

## 六、三重签核门禁：ERC + `sch_auditor.py` + “引脚功能”净表强审

> **血的教训（`Pandore Rev A0` 4 条真实回板勘误）**：`Pandore` 是 25 页、0 孤儿、0 全局标签、100% 封装/MPN、ERC 0 Error 的“满分图纸”，却因为省略了**引脚功能对照审图**，在首次回板时连续遭遇 3 个 P0 阻断性硬件故障（`CS4272` `SDA/SCL` 跨隔离器反接、`YC124` 排阻旋转导致 I2S 推挽对顶、RJ45 按 `3-4/5-6` 顺号错接破坏 TIA-568 绞对）。

### 6.1 门禁一：EDA 原生 ERC 0 Error
- 修复全部未连引脚、单端悬空网络（多为拼写错误）、双输出冲突、无驱动源供电（补 `PWR_FLAG`）。

### 6.2 门禁二：运行自动化原理图审查器 `scripts/sch_auditor.py`
```bash
# 审计 KiCad 6-9 / KiCad 5 / EasyEDA Pro (.esch2 / .epro2)，入板后必加 --pcb-board 核验零漂移！
python .agents/skills/schematic-pcb-design/scripts/sch_auditor.py <root.kicad_sch | root.sch | sheet.esch2 | project.epro2> [--pcb-board board.json]
# 输出完整 JSON 供 CI/归档
python .agents/skills/schematic-pcb-design/scripts/sch_auditor.py <path> --json
```
- **硬性退出门禁**：返回码必须为 **`0`（`p0_count == 0`）**，且推荐综合卫生与电路物理分 **`≥ 90/100 (A)`**。
- 自动拦截项：未编号 `?` 位号（P0）、同单元重号（P0）、封装绑定 `< 95%`（P0）、EasyEDA 二端无源器件同网穿体短路（P0）、**低耐压 `EN` 控制脚（如 `TPS54302 ≤ 7 V`）单电阻直拉高母线（P0 `SCH-ABSMAX-001`）**、**晶振实测 $C_L$ 与负载电容失配 `> 15%`（P0 `SCH-XTAL-001`）**、**LED 反接与 `Pin 1=A / Pin 2=K` 反标库告警（P0/P1 `SCH-POLARITY-001`）**、**4 脚开关内部短接脚分网（P0 `SCH-PINFUNC-001`）**、**原理图-PCB 网络拓扑漂移（P0 `SCH-PARITY-001`）**、孤儿图页（P1）、多页全局标签汤（P1）、MPN `< 50%`（P1）、`TXB010x` + I2C 振荡陷阱（P1）、无 PD 控制器 USB-C 缺 `5.1k` `Rd`（P1）、电容耐压/介质漏标（P2）、高危引脚功能审核靶标（`YC124`/数字隔离器/RJ45，P2）、1 字符网络标签拼写嫌疑（P2）。
- 若使用嘉立创 EDA 专业版，须同时运行 `lceda-sch-rules/scripts/check_sch_rules.py` 清零视觉与图框规范违例，并对每页原理图**逐模块框放大目视排查文字碰撞、端口撞件与交叉引线**。

### 6.3 门禁三：ERC 绝对拦不住的 9 类致命隐性 Bug 人工 + 脚本强审清单（投板前逐项签字）

| 序号 | 隐性致命缺陷（ERC = 0 Error 仍会漏过） | 真实实板案例 | 强制拦截手段 |
|---:|---|---|---|
| **1** | **二端无源器件穿体短路**（导线直穿电阻/电容/二极管本体致两端同网） | 本项目 `v1.1` Buck 前馈电容 `Cff` 两端同挂一网 | EasyEDA 用 `sch_auditor.py` 机检；KiCad 导出网表脚本检查所有 2 脚 R/C/L/D 两端网名不等 |
| **2** | **同名网络但芯片引脚功能反接**（如 UART `TX↔TX`、I2C `SDA↔SCL`、差分 `P↔N`、隔离器两侧反接） | `Pandore ERR-001`（`ISO1640` 到 `CS4272` 的 `SDA/SCL` 接反） | 导出网表按 **“源引脚功能名 → 网络名 → 宿引脚功能名”** 逐条手核，禁止只看网络名一致就打勾（Rule `SCH-PINFUNC-001`） |
| **3** | **多联排阻 / 排容内部引脚映射误判**（`YC124` 为对穿 `1↔8, 2↔7, 3↔6, 4↔5`，而非相邻 `1↔2`） | `Pandore ERR-002`（`YC124` 旋转 90° 导致 I2S `TX` 与 `SDOUT` 推挽对顶） | 逐颗核对排阻 Datasheet 封装俯视图内部连接线 |
| **4** | **RJ45 / Type-C / 接插件物理线序错配**（RJ45 误按 `1-2, 3-4, 5-6, 7-8` 连线） | `Pandore ERR-003`（破坏千兆以太网 TIA-568 `1-2, 3-6, 4-5, 7-8` 绞对） | 凡 RJ45、USB-C、HDMI、FPC 排线座（上接/下接翻转！），逐脚核对连接器机械图纸引脚号 |
| **5** | **推挽自动电平转换器接开漏/上拉总线**（`TXB010x` 遇外部 `< 50 kΩ` 上拉或 I2C 拉不动且振荡） | `AnyShake_ICM42688P`（`TXB0104PW` 接 `SCL_SCLK/SDA_DIN`） | 按 `SCH-LEVEL-001` 核查：I2C/开漏必用 `TXS010x` / `PCA9306` / 双 NMOS，严禁 `TXB010x` |
| **6** | **器件耐压/浪涌/倒灌失配**（TVS 钳位高于芯片 AbsMax、VBUS 电容超 USB-IF `10 µF`、未上电域被 IO 倒灌） | `PocketPD`（32V TVS 配 24V `AP33772`；100 µF 挂在 eFuse 前的原始 VBUS） | 逐条核对电源树 + TVS 钳位窗 + USB 入口容值 + 跨电源域上电时序（Rule `SCH-DERATE-001` / `SCH-SEQ-001` / `SCH-PROT-001`） |
| **7** | **低耐压控制/使能脚单电阻直拉高母线（`SCH-ABSMAX-001`）**（`EN ≤ 7 V` 引脚经单电阻拉到 `12V`/`24V` 且无下分压） | 本项目 `SmartParking V1 & V2`：`TPS54302 EN` 经单颗 `100k` 拉 `VIN_12V`（浪涌 `24.4V > 7V`！） | 动笔前跑 `pcb_calc.py pin-absmax` + 入板前跑 `sch_auditor.py v4.3+` 拦截；内置上拉芯片悬空使能或配双电阻 UVLO 分压 |
| **8** | **凭经验配晶振负载电容无视所选 MPN 实测 $C_L$（`SCH-XTAL-001`）**（对 `20 pF` 晶振习惯性配 `18 pF` 致偏差 `-32.5%`） | 本项目 `SmartParking V2`：`X32258MSB4SI (20pF)` 错配 `18pF`（实效 `13.5pF`） | 锁定晶振 MPN 后必跑 `pcb_calc.py crystal-cl`，并在原理图明文标注 `CL` 与 `C0G/NP0` |
| **9** | **盲用几何位置连线与库符号 Pin 1/2 极性反标 + 手改 PCB 网络（`SCH-POLARITY-001` / `SCH-PARITY-001`）** | 本项目 `V2`：`C2286 (KT-0603R)` 符号 `Pin 1=A` 与手册 `Pin 1=K` 相反；`SW2/SW3` 分网曾被 PCB 侧手改掩盖 | 脚本/手工按真实 `Pin Name` 绑定；极性器件三方核对（符号↔手册↔封装丝印/CPL）；严禁 PCB 手改网络，必过 `--pcb-board` 零漂移检查 |

### 6.4 工程变更管理（ECN）纪律
- 凡已投板过的硬件修订，必须同步递增原理图标题栏 `Rev`（如 `r0.2 → r1.0`），并在项目目录维护简明 **`ECN_xxx.md/pdf`**（借鉴 `ButterStick` `ECN_001.pdf` 与 `Pandore` `errata.md`），记录每条改动的故障现象、根因、受影响位号与验证结果。
