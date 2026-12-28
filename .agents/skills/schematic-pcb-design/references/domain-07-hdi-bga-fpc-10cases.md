# 领域 7：高密互联、细间距 BGA / POFV 与柔性电路板（HDI / WCSP / FPC — 10/10 经典实板五维拆解专著）

> **研究方法（升级至全五维闭环）**：在领域 1–6 的“原厂电路 + 布局结构 + 叠层参考面 + 坐标微观走线”四维之上，自本领域起新增**第 2 维：开源 `.kicad_sch` / `.sch` 生产级原理图架构、层级总线、位号命名与可维护性全量机检审计**。全领域精选 **10 份真实一线原厂与开源工程**（4 份 TI 官方细间距 BGA / DSBGA-WCSP 工艺与 6–14 层逃逸指南 + 6 块真正在量产/开源社区流通的 6–8 层 HDI BGA、0.4 mm 板对板与高密 MIPI CSI-2 Polyimide 柔性电路板，配合 IPC-2223 柔性/刚挠标准），全部原始文件经过 SHA-256 哈希核验、全网坐标审查与净空试改。
>
> **实测数据与复现入口**：
> - 16 份原始文件 SHA-256 来源清单：[measurements/domain07_sources.csv](./measurements/domain07_sources.csv)
> - 6 套开源原理图结构与工程规范审计表：[measurements/domain07_schematics.csv](./measurements/domain07_schematics.csv)
> - 659 条 HDI/BGA/DDR3L/MIPI/FPC 关键网络逐网坐标量测库：[measurements/domain07_nets.csv](./measurements/domain07_nets.csv)
> - 27 处高密直角斜切、微碎折消除与净空拦截记录：[measurements/domain07_turns_and_surgery.csv](./measurements/domain07_turns_and_surgery.csv)

---

## 一、10 大经典实板五维拆解总览矩阵

| 编号 | 母本名称 / 权威来源 | 载体与层数 / 关键间距 | 维度 1 & 2：原厂电路与 `.kicad_sch` 原理图深度拆解 | 维度 3 & 4：布局、叠层、VIPPO/VCA 与补强结构 | 维度 5：微观坐标走线实测与试改 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **D7-01** | **TI `AN-1112` (`SNVA009AI`)**<br>DSBGA / WCSP 晶圆级封装工艺圣经 | `0.3–0.5 mm` pitch<br>WCSP / PicoStar | **阻焊定义反直觉**：首选 **NSMD（铜定义）**而非 SMD（阻焊定义），减少焊球颈部应力；对称 X/Y 扇出防回流偏转；下填料（Underfill）必须爬升芯片边缘，停在焊球下反致失效 | **外层铜厚 `< 1 oz`（推荐 `0.5 oz`）** 保焊球站立高度；**表面处理限 OSP 或 ENIG（`Au < 0.2 µm` 防金脆），严禁 HASL**；`0.4 mm` 间距取 `0.230 mm` 铜盘 / `0.310 mm` 阻焊开窗 / `0.275 mm` 钢网 | **进盘线宽铁律**：进入 NSMD 焊盘的走线宽度 **`<= 2/3` 焊盘直径**；微孔镀壁 `>= 15 µm` 配激光电抛光钢网 + 3 号（`25–45 µm`）及以上细锡膏 |
| **D7-02** | **TI `SPRAD13A`**<br>`AM62x` 25×25 `0.5 mm` BGA VCA 逃逸 | 6 层 PTH 非 HDI<br>`0.5 mm` VCA BGA | 利用 **VCA（Via Channel Array）缺球通道封装**在原理图选型阶段规避昂贵盲埋孔，将 `0.5 mm` BGA 降本至常规 6 层通孔板 | 径向通道内排布 **`18/10 mil` 通孔**，相邻同网电源/地焊球共享过孔（Via Sharing）释放出线通道 | 外层 `3.2/3.2 mil`、内层 `3.7/4.0 mil` 线宽/线距，`10 mil (0.25 mm)` NSMD 焊盘完成全阵列无盲孔逃逸 |
| **D7-03** | **TI `SPRUIL9`**<br>`AM654x / DRA80xM` 14 层 28×28 实心 BGA | 14 层企业级<br>`0.8 mm` 实心 BGA | **表 2 强制布线优先级**：`PCIe/USB3 (10) → DDR4 (9) → USB2/OSPI/CSI2 (8) → PDN 电源分配 (7，严禁留最后!) → RGMII (6) → eMMC/时钟 (5) → SPI (4) → GPIO/UART (1)` | **DDR4 奇偶字节分层隔离（图 5–6）**：同字节 11 条线锁在同一带状线层（`L10`=Byte 1/3，`L12`=Byte 0/2/ECC），上下由 `L9/L11/L13` 双 GND 夹心，保证过孔残桩等长并消灭宽边串扰 | 外环 SERDES 零过孔直接 L1 扇出并在球间缩颈（Neck-down），内环逐层剥洋葱式进入双地夹心带状线 |
| **D7-04** | **TI `SPRADI2`**<br>`AM62Lx` 23×23 `0.5 mm` 6 层 VCA 逃逸 | 6 层 PTH 非 HDI<br>`0.5 mm` VCA BGA | 面向低成本 Linux SoC 验证 `0.5 mm` 细间距 BGA 在 6 层常规通孔工艺下的逃逸上限与去耦布局 | `18/8 mil` 通孔落于 VCA 十字走廊，底层贴背部署 `0201` 陶瓷去耦矩阵，保留 2 层完整参考地 | 对比非 VCA 全阵列 `0.4–0.5 mm` 封装（必须转 **VIPPO/POFV 盘中孔** 或 `1-N-1` 激光微孔）给出清晰选型分水岭 |
| **D7-05** | **`OrangeCrab r0.2.1`**<br>Lattice ECP5 + DDR3L Feather HDI | **6 层 HDI**<br>`csfBGA285 (0.5 mm)` + DDR3L (`0.8 mm`) | **KiCad 5 老架构反例对照**：7 页 `.sch` + **1 个拼写错误孤儿文件 `decopling.sch`**；顶层无连线框图、全靠 **`298` 个全局标签**、`0` 个 `PWR_FLAG`；Bank 标注写 `1V5` 但实际供 `P1.35V`（过期注释隐患） | `22.86×50.8 mm` Feather 极致塞入 285 球 `0.5 mm` BGA；`In1.Cu` 污染 **`0.8%`**、`In4.Cu` 污染 **`0.7%`**；最小过孔 **`0.15/0.28 mm`（6/11 mil 机械微孔）**、10 颗 VIPPO、`0.089 mm (3.5 mil)` 细线 | `7,280` 段（含 `RoundTracks` 圆角折线），`RAM_CK± 21.7038/21.7069 mm`（`3.1 µm` 偏斜），`RAM_LDQS± 15.8501/15.8500 mm`（**`0.1 µm` 偏斜**），奇偶字节分锁 `F+In2` 与 `F+B` |
| **D7-06** | **`ButterStick r1.0`**<br>ECP5 + DDR3L + GbE + 3×SYZYGY 5G | **8 层 VIPPO HDI**<br>`caBGA381 (0.8 mm)` + `0.5 mm` PHY/J5 | **同作者 1 年后 KiCad 6 架构蜕变典范**：16 页真层级总线顶图（全局标签 `298 → 27`）、**顶页嵌入机器可读 `LENGTH MATCHING` 约束块（含 `vialength: 1.6 mm` Z 轴孔长）**、SKU 兼容标 `Not Available on 25F/45F`、附真实换料 **`ECN_001.pdf`**（留 1 孤儿 `TestPonts.kicad_sch`） | **`616` 颗 VIPPO 盘中孔（占全板 1,163 孔的 `53.0%`！）**；**`In1.Cu = 0.0%`、`In6.Cu = 0.0%` 双纯地层**，4 层信号均衡分担（20–26%）；`min_trace = 0.0889 mm`、`0.20/0.40 mm` 树脂塞孔电镀盖帽 | 引擎升级解析 `locked` 焊盘/过孔后，`pad_exits = 80.5%` 轴向 / `0.0%` 非标；`CK0± 31.8001/31.8001 mm`（**`0.0 µm`**）、5G `SYZYGY2 RX0–RX3` 全 8 线齐平 **`27.7600 ± 0.0001 mm`** |
| **D7-07** | **`Antmicro CM4 Baseboard`**<br>工业级 CM4 + NVMe + MIPI + PoE+ | **6 层高密板**<br>双 100 脚 **`0.4 mm` DF40HC** + `0.4 mm` QFN | **全 6 板原理图工业标杆（100 分母本）**：9 页 A3、**`0` 孤儿、`17` `PWR_FLAG`、`76` `NC`、`83` 注释、`36` `DNP`、`87.2%` MPN/Datasheet**；按页分百段位号（`2xx/3xx/4xx`）、页内系统功耗表、各轨 **`0R 22.4A` 调试隔离跳线**、PoE 四档替代料表、寄存器与电容贴脚坐标注释 | **`In1.Cu = 0.0%` 与 `In4.Cu = 0.0%` 双 100% 纯地层**；`1,129` 孔中 **`617` 颗地孔（`54.7%`）**、`35` 颗 VIPPO、`min_drill = 0.10 mm`；PoE 侧 `GNDD` 与主地 `GND` 经 `ULS-12` 与光耦严格隔离 | **`439` 条原生真圆弧 `(arc ...)`**，`pad_exits = 87.9%` 轴向 / `0.0%` 非标；`CSI1 D0/D1/D2` 真圆弧蛇形调长 **`0.0000 mm` 对内偏斜**；`route_surgeon` 试改自由直角 **`21 → 15`**、消碎折 `23` 处、高密净空精准拦截 `3` 处 |
| **D7-08** | **`Antmicro RPi LED Flex`**<br>I2C RGB LED 阵列柔性板 | **2 层 Polyimide FPC**<br>+ `0.2 mm` FR4 补强 | 单页清晰 `.sch`（29 颗器件、`100%` 封装、`89.7%` MPN、`6` `NC`、`1` `DNP`），`Dwgs.User` 层明确标定 `Stiffener 0,2mm` 与精确折弯尺寸 | 柔性躯干内 `F.Cu` 占 `72.2%`，补强区设在 LED 贴片区与金手指端，6 颗散热盘微孔锁在补强刚性区 | **零瑕疵柔性走线**：`free90 = 0`、`acute = 0`、`off_axis = 0`、`pad_exits = 91.0%` 轴向；`/SDA (102.9 mm)`、`/SCL (101.5 mm)`、`/CLK (99.7 mm)` **全程零过孔锁在 `F.Cu` (`0.200 mm`)** |
| **D7-09** | **`Silvervest CPQ Curved FPC`**<br>U 型单层软排线（嘉立创 FPC 工艺） | **1 层 Polyimide FPC**<br>`0.11 mm` + `0.15 mm` PI 补强 | 极简 2 连接器点对点 `.kicad_sch` + README 固化嘉立创 FPC 工艺参数：**`0.11 mm` 柔板 + `0.15 mm` PI 补强 ≈ `0.30 mm` 标准 ZIF 插接厚度** | `Eco1/Eco2.User` 精绘补强与外框，U 型内切角全部采用大圆角（`R > 3 mm`）阻断聚酰亚胺撕裂扩展 | **IPC-2223 教科书单层软板**：`263` 段、**`0` 颗过孔（`100% B.Cu`）**、`free90 = 0`、`acute = 0`、`off_axis = 0`、`<0.5 mm` 碎线 **`3.42%`**、`90.6%` 轴向出盘 |
| **D7-10** | **`Antmicro Alvium CSI-2 Flex`**<br>100 mm 双摄高速 MIPI CSI-2 软板 | **2 层高速 Polyimide FPC**<br>`0.5 mm` 50 脚 + 上下补强 | 单页 6 件高密连接器原理图（`100%` 封装、`83.3%` MPN、`14` `NC`），丝印/结构层显式标注 **`Stiffener TOP` / `Stiffener BOTTOM`** | Y 型双摄软板，**全部 `222` 颗屏蔽地孔（占全板 `75.5%`）与蛇形等长区严格锁入补强刚性头部**，100 mm 双臂柔性弯折区直线平行、零过孔、外缘大圆弧过渡 | `pad_exits = 98.9%` 轴向 / `0.0%` 非标、`min_trace = 0.100 mm`、`0.15/0.35 mm` 孔；125 mm 柔性长距下 **`CSI0_CLK± (126.1036 mm)` 与 `CSI1_D0± (125.5000 mm)` 均达 `0.0000 mm` 偏斜** |

---

## 二、维度 2 专项：6 套真实开源原理图（`.kicad_sch` / `.sch`）架构与工程规范深度审计

> 下表全部由 `build_domain07_atlas_data.py` 直接解析原始 `.kicad_sch` / `.sch` 语法树统计（完整 CSV 见 [measurements/domain07_schematics.csv](./measurements/domain07_schematics.csv)），并结合高清导出 PDF 逐页目检提炼：

| 案例 | 格式 | 有效图页 | 孤儿图页 | 器件数 | 电源符 / `PWR_FLAG` | `NC` 标 | 层级 / 全局 / 局部标签 | 封装 / MPN / 手册填写率 | `DNP` / 工程注释 | 架构定级与最核心经验/踩坑 |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **D7-05 OrangeCrab r0.2.1** | KiCad 5 `.sch` | 7 | **1 (`decopling.sch`)** | 168 | 68 / **0** | 8 | **0 / 298 / 16** | `100%` / `100%` / `3.0%` | 2 / 31 | **反例对照**：顶页无互连导线，全靠 298 个全局标签满天飞；拼写错误遗留孤儿页；文字与符号重叠且电压注释过期（标 `1V5` 实供 `1.35V`） |
| **D7-06 ButterStick r1.0** | KiCad 6 `.kicad_sch` | 16 | 1 (`TestPonts.kicad_sch`) | 258 | 209 / 0 | 20 | **44 / 27 / 482** | `100%` / `100%` / `5.0%` | 10 / 47 | **现代层级总线跃迁**：顶页即系统框图 + 命名总线别名；页内嵌入机器可读等长约束（含 `1.6 mm` 孔长）；多 SKU 缺脚防护注释 + 规范 **`ECN_001.pdf`** |
| **D7-07 Antmicro CM4** | KiCad 7 `.kicad_sch` | **9** | **0** | **501** | 294 / **`17`** | **`76`** | **`66` / `14` / 573** | **`99.8%` / `87.2%` / `87.2%`** | **`36` / `83`** | **工业量产 100 分母本**：零孤儿、按页百段位号（`2xx/3xx/4xx`）、页内系统功耗预算表、`0R 22.4A` 电源调试跳线、PoE 四档二供料表、固件寄存器备忘与电容就近引脚框 |
| **D7-08 RPi LED Flex** | KiCad 5 `.sch` | 1 | 0 | 29 | 11 / 0 | 6 | 0 / 0 / 38 | `100%` / `89.7%` / `20.7%` | 1 / 3 | 紧凑单页清晰，全封装绑定且 `Dwgs.User` 与原理图联动说明补强与 FFC 方向 |
| **D7-09 CPQ Curved FPC** | KiCad 6 `.kicad_sch` | 1 | 0 | 2 | 0 / 0 | 0 | 0 / 0 / 0 | `100%` / `0%` / `0%` | 0 / 1 | 极简点对点排线，应补全连接器 MPN 与层厚/补强说明块进图面 |
| **D7-10 Alvium CSI-2 Flex** | KiCad 5 `.sch` | 1 | 0 | 6 | 0 / 0 | 14 | 0 / 0 / 67 | `100%` / `83.3%` / `0%` | 0 / 3 | 全部未用脚严谨标 `NC`（14 处），双摄差分对命名规范统一（`F1_C1_CSI0_D0_P/N`） |

**从这 6 套真实原理图中提炼出的 6 条大师级原理图工程纪律（写进评审门禁）**：
1. **顶层页即系统架构框图（禁止“无连线空盒子 + 全局标签乱飞”）**：如 `ButterStick r1.0` 与 `Antmicro CM4`，顶层必须按左进右出用**具名层级总线（Bus Alias）**连接所有子页，将全局标签压至最少（CM4 501 颗器件仅用 14 个全局标签，其余全为 66 个严格作用域的层级端口）。
2. **按图页分配百段位号 + 零孤儿文件清理**：仿 `Antmicro CM4`（Sheet 2=`2xx`、Sheet 3=`3xx`、Sheet 4=`4xx`），实板调测听位号即知所在模块页；提交前核查目录下无未引用拼写错误孤儿页（避免 `decopling.sch` / `TestPonts.kicad_sch` 误导团队）。
3. **把“设计契约”直接写进原理图画布**：包括 ① 系统电源预算表（`CM4 Supply` 页）；② 等长/阻抗约束与 Z 轴过孔长（`ButterStick` 顶页 `vialength: 1.6 mm`）；③ 关键去耦“贴近哪几号引脚”提示框（`CM4 NVMe` 页 `"Place close to pins 70,72,74"`）；④ I2C 地址真值表与固件寄存器陷阱（`IOCON.MIRROR = 1`）；⑤ 缺货二供替代料表（`CM4 PoE` 页四档模块）与多容量 BGA 兼容缺脚防护（`Not Available on 25F/45F`）。
4. **量产可调测性与变更追溯（DFT + ECN）**：每路主 DC-DC 出口预留高流 `0 Ω` 隔离跳线（如 `CM4` 的 `R322/R323/R324 = 0R 22.4A`）以便逐轨断电测短路/测电流；所有无源滤波/电源器件同时显式标明**耐压与载流**（`22u 25V`、`22u 100V`、`1.8u/14A`）；换料飞线改板须出具带正反视图与焊点验收标准的 `ECN` 文档（仿 `ButterStick ECN_001.pdf`）。
5. **ERC 零偷懒**：每一个无源派生电源轨均补齐 `PWR_FLAG`（CM4 17 处）、全部未用脚显式打 `NC`（CM4 76 处）、不贴件显式打 `DNP` 属性（CM4 36 处）并同步排除 BOM。

---

## 三、引擎实板反哺升级与微观走线可视化图集

### 3.1 本领域暴露的引擎缺陷与即刻升级（实板反哺闭环）
在审计 **`ButterStick r1.0`（KiCad 6）** 时，初版 `route_auditor.py` 出现 `pad_exits = 0` 且漏掉 `102` 颗过孔、将 `43` 处焊盘内转角误报为自由直角！排查原始 `.kicad_pcb` 语法后定位根因：**KiCad 6–9 锁定对象会在参数前插入 `locked` 关键字**（如 `(pad "1" smd rect locked (at ...))` 与 `(via locked (at ...))`）。
- **即刻修复**：已升级 [scripts/route_auditor.py](../scripts/route_auditor.py) 全面兼容 KiCad 5–9 的 `locked` 焊盘/过孔/走线/圆弧语法，并新增自动化回归单测 `test_kicad_locked_pads_and_vias`（[scripts/test_route_tools.py](../scripts/test_route_tools.py) **`12/12` 全绿通过**）。
- **修复实测反差**：`ButterStick r1.0` 立即准确识别出 **`1,163` 颗过孔（含 `616` 颗 VIPPO 盘中孔）**、`1,117` 处焊盘出线（**`80.5%` 轴向 / `0.0%` 非标**），自由直角误报由 `63 → 20`。同时在批量试改引擎中对 `RoundTracks` 多折线圆角板（`off_axis >= 500`）增加自动保护，防止误将圆角逼近折线当作碎折拉直。

### 3.2 高密 HDI 实板直角局部试改与 `0.10 mm` 净空复核（Before → After）

![领域 7 高密互联 HDI 实板直角局部几何试改与 0.10 mm 净空复核](./figures/domain07_corner_surgery.png)

- **图解**：对 `D7-07 Antmicro CM4 Baseboard`（6 层双 0.4 mm 板对板）执行 `route_surgeon.py --min-clearance-mm 0.10`：全板自由直角由 **`21 → 15`**（自动斜切 `4` 处、消除微碎折 `23` 处、归并共线 `89` 处），并在极窄区域**主动拦截 `3` 处会压破 `0.10 mm` 高密净空的斜切**；图中展示 `USBA_VBUS`（`0.127 mm`）与 `3V3_SSD`（`0.200 mm`）两处斜切前后坐标与异网实测铜边距（`0.7476 → 0.7471 mm`、`0.4470 → 0.4473 mm`），全程锁定同网焊盘铜体不脱盘。

### 3.3 细间距 BGA / VIPPO / 0.4 mm 板对板与高速 MIPI 柔性 FPC 四联微观走线图集

![领域 7 高密 BGA、VIPPO、0.4 mm 板对板与 MIPI 柔性 FPC 微观走线图集](./figures/domain07_routing_atlas.png)

- **左上 `D7-05 OrangeCrab 6L`**：直观呈现 285 球 `0.5 mm` `csfBGA285` 与 96 球 DDR3L 间的 `0.15/0.28 mm` 微孔逃逸与圆角蛇形等长（`RAM_LDQS±` 偏斜 `0.1 µm`），且奇偶字节分别锁死在 `F+In2` 与 `F+B` 不同层对。
- **右上 `D7-06 ButterStick 8L`**：381 球 `caBGA381` 焊盘阵上直接落位 **`616` 颗 VIPPO 盘中孔**，`In1/In6` 双地层保持 **`0.0%`** 信号污染，`CK0±` 达 **`0.0 µm`** 零偏斜，5 Gbps `SYZYGY2` 全 8 条接收线精准对齐 **`27.7600 ± 0.0001 mm`**。
- **左下 `D7-07 Antmicro CM4 6L`**：双 100 脚 **`0.4 mm`** `DF40HC` 连接器出线配合原生 **KiCad 真圆弧 `(arc ...)`** 蛇形调长，`CSI1 D0/D1/D2` 全组实现 **`0.0000 mm`** 对内偏斜且 `In1/In4` 双地层 **`0.0%`** 污染。
- **右下 `D7-10 Antmicro Alvium MIPI CSI-2 软板`**：100 mm 双摄 Y 型聚酰亚胺软板教科书实景——**全部 `222` 颗屏蔽地孔与蛇形调长集中锁入上下补强刚性区**，两条柔性弯折臂内信号直线平行、零过孔，126 mm 长度下 `CSI0_CLK±` 仍保持 **`0.0000 mm`** 等长。

---

## 四、领域 7 提炼的 7 条高密 HDI / BGA / FPC 工程铁律（已固化入 `pcb-design-rules.json` Schema `3.6.0`）

1. **`HDI-BGA-001`（细间距 BGA 选型与逃逸分水岭 + 字节分层隔离）**：
   - `<= 0.5 mm` 间距 BGA 若采用 **VCA 缺球通道封装**（TI `AM62x/AM62Lx`），可优先走 **6 层常规 PTH 通孔（`18/8–18/10 mil`）+ 同网电源/地共享过孔**大幅降本；
   - 若为全阵列无通道 `<= 0.5 mm` BGA（如 `OrangeCrab`、`0.4 mm` SoC/FPGA），则必须上 **VIPPO / POFV 树脂塞孔电镀盖帽**（嘉立创 6 层及以上免费标配！）或 `1-N-1` 激光微孔，严禁在 BGA 焊盘内打裸通孔漏锡；
   - DDR3/DDR4 强制遵循 TI `SPRUIL9` **奇偶字节分层隔离**（同字节全部 DQ/DQS/DM 锁死在同一双地夹心带状线层，过孔残桩一致）与表 2 优先级（**PDN 电源分配排第 7 优先，严禁留到最后**），多层板主参考地层污染 `<= 1.0%`（`ButterStick`/`CM4` 实测 `0.0%`）。
2. **`HDI-WCSP-001`（`0.3–0.5 mm` DSBGA / WCSP 焊盘与表面处理铁律，TI `SNVA009AI`）**：
   - 统一采用 **NSMD 铜定义焊盘**（禁用 SMD），进入焊盘的走线宽 **`<= 2/3` 焊盘直径**，对称 X/Y 扇出防回流旋转；
   - 外层铜厚推荐 **`< 1 oz`（`0.5 oz`）**以维持足够焊球站立高度；表面处理仅限 **OSP 或 ENIG（沉金厚度 `< 0.2 µm` 防金脆），严禁 HASL 喷锡**；
   - 使用激光电抛光钢网 + Type 3（`25–45 µm`）及以上细锡膏；如需点底部填充胶（Underfill），胶角必须爬升至芯片边缘（停在焊球下反而诱发热循环断裂）。
3. **`FPC-BEND-001`（IPC-2223 柔性/刚挠电路弯折、抗撕裂与补强铁律）**：
   - **最小弯折半径**：静态单层 `>= 6×` 板厚、静态双层 `>= 12×`、静态多层 `>= 24×`；动态连续弯折限 1–2 层、`>= 100×` 板厚且强制选用 **压延退火铜（RA Copper，禁用 ED 电解铜）**；
   - **弯折区四大禁令**：① 走线必须 **`90°` 垂直**穿越弯折轴；② 弯折区及过渡边缘 `>= 0.5 mm` 内**严禁放过孔、焊盘、器件与蛇形调长**（仿 `Alvium` 全部蛇形与过孔锁入补强头）；③ 双层软板上下层走线**交错错位布线**防“工字梁（I-Beam）”应力集中折断；④ 高速软板参考地优先用 **`45°` 网格铺铜（Cross-Hatched GND）**兼顾阻抗与柔韧度；
   - **防撕裂与补强台阶**：所有内切折角必须倒大圆角（`R >= 1.5–3.0 mm`）或加抗撕裂阻铜；全部焊盘/过孔加泪滴；**补强板（PI/FR4/不锈钢）边缘严禁与覆盖膜（Coverlay）开口或弯折线齐平**（须错开并越过焊盘 `>= 1.0–1.5 mm`）；ZIF 金手指总厚控制为 **`0.30 ± 0.03 mm`**（如 `Silvervest` `0.11 mm FPC + 0.15 mm PI 补强`）。
4. **细间距连接器与高速差分等长纪律**：`0.4 mm` 级板对板连接器（`DF40HC`）遵循外排表层直出、内排最短过孔入内层，优先原生真圆弧 `(arc ...)` 调长（`CM4` `439` 条真圆弧、`0.0000 mm` 偏斜），高速总线等长须计入 **Z 轴过孔铜柱长度**（如 `ButterStick` `vialength: 1.6 mm`）。
5. **生产级原理图五铁律**：顶页层级总线框图（禁全局标签汤）、按页百段位号、零孤儿文件、`PWR_FLAG` / `NC` / `DNP` 全显式标注、页内固化功耗预算 / 等长约束 / 贴脚去耦提示 / 二供替代料与 `0 Ω` 电源调试跳线。

---

## 五、本领域可机检规则与参考索引

- 新增可机检规则（[rules/pcb-design-rules.json](../rules/pcb-design-rules.json) Schema `3.6.0`，全库增至 **33** 条）：`HDI-BGA-001`、`HDI-WCSP-001`、`FPC-BEND-001`。
- 完整 10 例源文件哈希与出处：[measurements/domain07_sources.csv](./measurements/domain07_sources.csv)。
- 6 套开源原理图结构审计数据：[measurements/domain07_schematics.csv](./measurements/domain07_schematics.csv)。
- 659 条网络实测库与 27 处几何试改库：[measurements/domain07_nets.csv](./measurements/domain07_nets.csv)、[measurements/domain07_turns_and_surgery.csv](./measurements/domain07_turns_and_surgery.csv)。

---

## 六、`v4.1` 深度补齐：真正多层软硬结合板（Rigid-Flex）过渡叠层实测 & BGA 多频段 PDN 去耦

> 针对首轮仅覆盖纯柔性 FPC（单/双层软板 + 补强）、缺少真正多层 **Rigid-Flex（刚挠结合过渡区）** 实板的缺口，本节引入开源神经科学旗舰硬件 **`UCLA Aharoni Lab Miniscope-v4 Rigid-Flex`**（`Miniscope-v4-Rigid-Flex.kicad_pcb`, **1.21 MB**, **真实 6 层刚挠结合板**，完整坐标与哈希见 [`measurements/v41_gap_closure_sources.csv`](./measurements/v41_gap_closure_sources.csv) 与 [`measurements/v41_new_boards_summary.csv`](./measurements/v41_new_boards_summary.csv)）。

### 6.1 实板坐标透视：`UCLA Miniscope-v4` 6 层对称刚挠结合叠层
- **板卡规格**：`30.0 × 57.12 mm`，集成 `NOIP1SP0480A` CMOS 传感器、`BNO055` 9 轴 IMU、`DS90UB913A` FPD-Link III 同轴串行器、`MAX14574` 电润湿镜头驱动与 `ATmega328-MU`，**`1,047` 段走线、`164` 颗 `0.15/0.35 mm` HDI 微孔、`free90` 经 `route_surgeon` 净空试改 `8 → 0`（0 冲突）**。
- **Y 轴分带坐标实证（铁板钉钉证明真实刚挠分层！）**：
  - **柔性桥 #1（`Y = [88.0, 92.0) mm`）与柔性桥 #2（`Y = [104.0, 108.0) mm`）**：实测 **`0` 颗过孔、`0` 段 `F.Cu`、`0` 段 `B.Cu`**——100% 信号线被严格锁死在处于中性弯曲轴（Neutral Axis）中心的 **内层 2L 聚酰亚胺柔性芯（`In2.Cu` 33.8% + `In3.Cu` 31.5% = 占全板 `65.3%`！）**；
  - **刚性岛区（`Y = [92, 104)` & `[108, 132) mm`）**：6 层完整 FR4 刚性叠层（`F.Cu 19.5%` / `In1.Cu 0.0% 纯地 4 铜区` / `In2.Cu` / `In3.Cu` / `In4.Cu 0.4% 电源地 5 铜区` / `B.Cu 14.8%`），全部 `164` 颗 `0.15/0.35 mm` 过孔与 `110` 颗器件均落于刚性岛内；
  - **板内真实工艺注释**：`"Make sure arcs on flex are not covered by mask"`（防刚性阻焊油墨溢入弯折区开裂！）与 `"1mm longer than theoretical length. 0.5mm shorter than previous"`（3D 装配弯折余量实板微调）。

### 6.2 多层 Rigid-Flex 过渡区六大制造与可靠性硬红线（IPC-2223 + Rule `FPC-RIGIDFLEX-001`）
1. **对称居中中性轴叠层（Symmetric Bookbinder/Core Stackup）**：柔性芯层（如 6L 中的 `L3/L4` 或 4L 中的 `L2/L3`）必须对称居于刚性板厚中心，避免热压翘曲并使弯折应变最小化。
2. **比基尼覆盖膜（Bikini Coverlay）**：聚酰亚胺覆盖膜仅覆盖柔性区并伸入刚性区 **`1.0–1.5 mm`**，**严禁铺满整个刚性内层**（避免刚性区压合流胶不均与 Z 轴热膨胀爆孔）。
3. **溢胶净空带（Adhesive Squeeze-Out Keepout）**：刚挠交界线向刚性区内部 **`≥ 1.5–2.0 mm`** 内**严禁放置过孔、SMD 焊盘与器件**（吸收 `0.3–0.8 mm` 胶层溢胶公差与弯曲剪切应力集中）。
4. **过孔与内角止裂（Tear-Stop & Teardrops）**：刚挠过渡边界处所有走线强制加泪滴且垂直穿越交界线，绝不在交界线处突然变窄线宽或设 `45°/90°` 拐点；柔性外轮廓内切角倒 **`R ≥ 1.5 mm`** 并加止裂铜筋。
5. **刚性区阻焊禁入柔区**：柔性区必须使用聚酰亚胺 Coverlay（覆盖膜），**严禁把普通刚性液态感光阻焊（LPI Soldermask）涂刷至弯折柔区**（弯一次即脆裂拉断铜线，正如 `Miniscope-v4` 板面警示！）。
6. **BGA 多频段 PDN 去耦协同**：细间距 BGA 背面/周边按 TI `SPRABJ7` 布置多频段容值组合（`22 µF` 储能 + `100 nF/47 nF/10 nF` 0402/0201 高频阵列），单颗独立盘边孔或 VIPPO 控总回路电感 **`< 1.5 nH`**，杜绝反谐振峰值击穿 `Z_target`（详见 `domain-02` §4.1 及 `pcb_calc.py pdn-ztarget`）。

![v4.1 同步降压、真 6L 刚挠结合板与 6L 多传感器飞控实板图集](./figures/v41_gap_closure_atlas.png)
