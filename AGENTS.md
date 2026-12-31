---
description: >-
  Workspace-level engineering rules for the graduation project, enforcing
  schematic, PCB layout/routing, DFM, and verification discipline.
---

# 工作区工程规范（AGENTS.md）

## 1. 硬件原理图与 PCB 设计硬性约束

在进行任何原理图绘制、电路评审、器件选型、PCB 布局布线、叠层/阻抗规划或打样投板检查时，**必须遵守** [.agents/rules/schematic-pcb-design.md](.agents/rules/schematic-pcb-design.md)，并按需激活并遵循 `schematic-pcb-design` 技能（[.agents/skills/schematic-pcb-design/SKILL.md](.agents/skills/schematic-pcb-design/SKILL.md)）。

核心铁律（不可违背）：
1. **规则先于布局（Rule-First）**：未确认板厂工艺能力与 IPC 可靠性等级并配置 EDA 规则前，禁止直接开始布线。
2. **数据手册优先与逐脚极限核验（Datasheet-First & Per-Pin AbsMax）**：任何芯片引脚定义、供电范围、**控制脚绝对最大耐压（如 `TPS54302` `EN ≤ 7 V` 严禁单电阻直拉 `12V`，`STM32 PC13 ≤ 3 mA`）**、**所选料号晶振实测负载电容 $C_L$（严禁凭习惯配 `18pF/22pF`）**、去耦要求、封装尺寸均以**所选 MPN 原厂 Datasheet** 并经 `pcb_calc.py` 核算为准，禁止凭记忆猜测或照抄旧版习惯电路。
3. **语义引脚绑定与极性三重核对（No Blind Coordinate Wiring）**：脚本或手工原理图连线必须按符号真实引脚名（`A`/`K`、`+`/`-`、`B`/`E`/`C`、`EN`/`FB`）绑定，严禁盲用几何上下左右（`top/bot`）或猜测 `1/2` 脚；每个极性/非对称器件必须完成「符号引脚名 ↔ 原厂手册脚号 ↔ PCB 封装阴极/1 脚丝印」三方一致核验（严防 `C2286` 等库脚号反标陷阱）。
4. **单源真相与原理图-PCB 零漂移（Single Source of Truth）**：严禁直接修改 PCB 焊盘网络（如 `eda.pcb_PrimitivePad.modify(..., {net:...})`）来掩盖原理图断网/分网 Bug；一切网络修复必须回到原理图修改、正向更新 PCB 并通过 `sch_auditor.py --pcb-board` 零差异核验。
5. **关键回流不可破坏**：高速信号、时钟线、差分对下方必须有完整连续参考平面，严禁跨平面分割；两层板优先保留底层完整 GND 平面。
6. **先电容后引脚**：芯片电源走线必须先经过就近去耦电容焊盘，再进入芯片电源引脚；去耦电容接地过孔紧靠焊盘就近打孔。
7. **零报错、内层禁铜、Phase 1 3D 余量与逐框目视门禁**：原理图导出网表前必须 ERC 零错误、`sch_auditor.py`（含 `EN` 耐压/晶振 $C_L$/SPDT 开关防短路/仪表放大器 `REF` 与 `C0G` 物理守卫）退出码 `0` 且**逐模块框放大目视排查文字碰撞/端口悬空**；Phase 1 布局锁定前必须完成 **3D 金属罩余量核验（`>= 2.0 mm`）**与二端无源 `0°/180°` 解缠；Phase 2 内层覆铜必须为所有穿透平面的 `NC` 通孔焊盘加 `NO_POURS` 禁铜区；PCB 导出 Gerber/BOM/CPL 前必须重新灌铜（Refill Zones）、通过 DRC 零错误、`route_auditor.py` + `dfa_auditor.py` 退出码 `0`、核对网表一致性（Parity Check）并独立目视核验顶/底双面与 3D 视图。
8. **实板反哺迭代**：每完成一轮画板审图、DFM 审核或实物调试后，须按 [.agents/skills/schematic-pcb-design/references/iteration-log.md](.agents/skills/schematic-pcb-design/references/iteration-log.md) 复盘暴露出的真实问题，并将有效经验反向更新到规则、评审清单与校核脚本中。

## 2. 本项目硬件边界提醒

参考 [graduation_project/docs/实物预览设计.md](graduation_project/docs/实物预览设计.md) 与后续硬件方案：
- 涉及 STM32 主控、HC-SR04 超声波探头、OLED、红绿指示灯、电源模块与 RS485 接口时，须严格核对 5V/3.3V 电平匹配（如 HC-SR04 Echo 信号分压或耐压检查）、电源余量与接口 ESD 防护。
- 不得将三维展示用示意线束直接当作可投板电路原理图或加工图使用。
