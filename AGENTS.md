---
description: >-
  Workspace-level hardware engineering rules enforcing schematic capture,
  PCB layout/routing, DFM, and verification discipline.
---

# 硬件工程规范入口（AGENTS.md）

在进行任何原理图绘制、电路评审、器件选型、PCB 布局布线、叠层/阻抗规划或打样投板检查时，**必须遵守** [.agents/rules/schematic-pcb-design.md](.agents/rules/schematic-pcb-design.md)，并按需激活并遵循 `schematic-pcb-design` 技能（[.agents/skills/schematic-pcb-design/SKILL.md](.agents/skills/schematic-pcb-design/SKILL.md)）。

核心铁律（不可违背）：
1. **规则先于布局（Rule-First）**：未确认板厂工艺能力与 IPC 可靠性等级并配置 EDA 规则前，禁止直接开始布线。
2. **数据手册优先（Datasheet-First）**：任何芯片引脚定义、供电范围、去耦要求、封装尺寸均以原厂 Datasheet 为准，禁止凭记忆猜测或混用引脚编号。
3. **关键回流不可破坏**：高速信号、时钟线、差分对下方必须有完整连续参考平面，严禁跨平面分割；两层板优先保留底层完整 GND 平面。
4. **先电容后引脚**：芯片电源走线必须先经过就近去耦电容焊盘，再进入芯片电源引脚；去耦电容接地过孔紧靠焊盘就近打孔。
5. **零报错门禁**：原理图导出网表前必须 ERC 零错误；PCB 导出 Gerber/BOM/CPL 前必须重新灌铜（Refill Zones）、通过 DRC 零错误且核对网表一致性（Parity Check）。
6. **实板反哺迭代**：每完成一轮画板审图、DFM 审核或实物调试后，须按 [.agents/skills/schematic-pcb-design/references/iteration-log.md](.agents/skills/schematic-pcb-design/references/iteration-log.md) 复盘暴露出的真实问题，并将有效经验反向更新到规则、评审清单与校核脚本中。
