# 嘉立创 EDA 专业版（EasyEDA Pro V4.1.x）工程级安全原语与标准化工作流手册

> 本手册由 `SmartParking_6Slot_4L (V1→V3)` 与 `AD8231_3CH_2StageFilter (V1→V3)` 三轮完整 4 层板实战沉淀而成，将此前散落在临时脚本中的 API 陷阱、几何约束与验收流程固化为标准可复用范式，避免每次新板重踩同类坑。

---

## 一、EasyEDA Pro V4.1.x 实测 API 陷阱与安全签名速查表

| 场景 | 踩坑 / 静默失效写法（禁止） | 实测通过的安全写法（推荐） |
| :--- | :--- | :--- |
| **创建丝印文本** | 简略参数调用 `pcb_PrimitiveString.create(layer, x, y, txt)` 会静默忽略或乱字号 | 13 参完整签名：`eda.pcb_PrimitiveString.create(3, x_mil, y_mil, txt, 'default', h_mil, 6, 5, rot, false, 0, false, false)` |
| **整理器件自带位号（RefDes）** | 隐藏原位号再手工画假丝印字符串（易与真实器件坐标脱节） | 直接遍历 `await eda.pcb_PrimitiveAttribute.getAll()`，过滤 `key === "Designator"`，用 `setState_X/Y/Rotation/FontSize/LineWidth/AlignMode` + `await a.done()` 全部摆正至 `0°/90°` |
| **创建外层/内层铜皮（Pour）** | 向 `pcb_MathPolygon.createPolygon` 传入 `['x0, y0, "L", ...']` 点列会抛 `Cannot read properties of undefined (reading 'primitiveId')` 导致 `0` 块铜皮 | 矩形/圆角功率铜岛必须用 `eda.pcb_MathPolygon.createPolygon(['R', x0_mil, y1_mil, w_mil, h_mil, 0, rCorner_mil])` 再传给 `eda.pcb_PrimitivePour.create(...)`，随后执行 `rebuildAllCopperRegions()` |
| **原理图 Pin-Swap 修改网络端口** | 对已有 `Netport-BI` 调用 `c.setState_Net(newNet)` 会静默失效，不更新网表 | 必须先删除旧 `NetPort`，再调用 `eda.sch_PrimitiveComponent.createNetPort("BI", newNet, x, y, rot, false)` 重建，接着执行 `eda.sch_Drc.check(true, false, true)` 与 `eda.pcb_Document.importChanges(undefined, true)` 正向同步 PCB |
| **正向同步后定位 PCB 器件** | 复用同步前缓存的 `primitiveId`（`importChanges()` 会刷新 ID 并在 V4.1.148 触发 `reading 'isAsync'` 异常） | 每次操作前动态调用 `await eda.pcb_PrimitiveComponent.getAll()` 并按 `getState_Designator()` 建映射索引 |
| **同步后 PCB `Name` 字段消失** | `.epru` 解析只读 `attrs["Name"]`（`importChanges()` 会清空部分器件的 PCB `Name`，导致 TVS/稳压器在离线审计中隐身！） | 所有 `.epru` 解析器必须顺序回退读取 `Name → Value → Manufacturer Part → json.loads(attrs["DeviceName"])["name"]` |
| **原理图 ERC 与 Phase 4 同步提示** | 误调不存在的 `eda.sch_Drc.checkDetailed()`；或改板后未跑 `importChanges()` 导致 Phase 4 DRC 残余 `Import Changes` 告警 | 原理图 ERC 调 `await eda.sch_Drc.check(true, false, true)`；Phase 4 终检 DRC 前必先执行 `await eda.pcb_Document.importChanges(undefined, true)` 并确认 0 差分 |
| **2D 截图黑屏防呆** | 打开 PCB 标签后直接调 `getCurrentRenderedAreaImage()`（V4.1.148 偶发全黑 PNG） | 截 2D 图前先显式调用 `await eda.pcb_Layer.setLayerVisible([1, 2, 3, 15, 16])` + `selectLayer(1)` + `zoomToBoardOutline()` + `setTimeout(1100)`，并用 `render-layer` 独立出顶/底层校验图 |
| **Mark 点（Fiducial）阻焊净空** | 按 1.0 mm 铜点半径算间距（`FID2` 1.8 mm 阻焊开窗直接擦碰邻近排针焊盘触发 DRC） | 离线布局与布线检查中一律按 **`1.8–2.0 mm` 阻焊开窗外径（`r >= 0.90 mm`）+ `0.15 mm` 净距** 避让 Mark 点 |
| **原理图移件/改属性** | `SCH_SourcePrimitiveComponent.update()` 移件可能清空封装绑定 | 优先在建图阶段精确定位并绑定 LCSC `Device` UUID；改完后必跑 `sch_auditor.py` 核验 `FP=100%` |
| **读取官方严格 DRC** | 仅看 `eda.pcb_Drc.check()` 数组长度（按二级分类聚合，会把 25 错报成 2 错） | 必读 `const d = await eda.pcb_Drc.checkDetailed(true, false, true);` 并强制门禁 `d.state === "passed" && d.totalCount === 0` |
| **内层 `NC` 通孔防覆铜淹没** | 直接 `rebuildAllCopperRegions()`（嘉立创对 `net=""` 镀铜通孔不切反焊盘！） | 铺铜前用 `pcb_PrimitiveRegion.create(layerId, poly, [7], name, 6, false)` 在 `L2 (15)` / `L3 (16)` 加设 `NO_POURS`（`PROHIBIT COPPER`）禁铜区（边距 `>= 0.5 mm`），可用 `scripts/lceda_workflow_helper.py plan-nc-keepouts` 自动生成 |
| **隐藏顶层截底层 2D 图** | 仅依赖 `pcb_Layer.setLayerInvisible([1,3,15,16])` 截底图（V4.1.140 会静默失效导致底图与顶图字节完全相同） | 使用 `scripts/lceda_workflow_helper.py render-layer <board.epro2> --layer bottom --out 2D_Bottom_L4.png` 从 `.epru` 独立渲染并自动断言 `sha256(bottom) != sha256(top)` |
| **严禁直接改 PCB 焊盘网名** | `eda.pcb_PrimitivePad.modify(..., {net: ...})` 掩盖原理图断网/分网 | 绝对红线（`SCH-PARITY-001`）：一切改网必须回原理图修完、正向 `importChanges` 并通过 `sch_auditor.py --pcb-board` 0 差异核验 |
| **原理图语义引脚连线** | 用 `top/bot/left/right` 或猜测 `"1"/"2"` 脚连极性器件（踩中 `C2286` `Pin1=A/Pin2=K` 反转陷阱） | 连线前按符号真实 `Pin Name`（`A`/`K`、`+`/`-`、`EN`/`FB`/`REF`）字典索引坐标，并对每个极性件执行「符号引脚名 ↔ 手册脚号 ↔ 封装阴极丝印/CPL 旋转角」三方核对 |

---

## 二、Phase 0–4 防返工标准化执行清单（固化两次实板经验）

### Phase 0：规格冻结与电路物理核算
1. 所有高危引脚跑 `pcb_calc.py pin-absmax`（如 `TPS54302 EN <= 7V`）、晶振跑 `crystal-cl`（查实所选 MPN $C_L$）、线性稳压器跑 **`ldo-thermal`**（防 `78M05`/`AMS1117` 高压差过热）、精密仪表放大器跑 `ref-cmrr`（`REF < 1 Ω`）。
2. 3 脚 SPDT 电源开关（如 `SS-12D10L5`）空掷脚明确标 `NC`（严禁拉地），输入口串联防反接二极管或 P-MOSFET。

### Phase 1：布局 + 前置 3D 金属罩余量 + 二端阻容解缠（严禁拖到 Phase 3/4！）
1. 多通道精密模拟采用 **Room Copy 精确坐标克隆** + 数字排针集中同侧（禁插在模拟通道之间）。
2. **布线前强制导出 Phase 1 3D 预览**：逐一核对金属罩通孔件（拨动开关 `SS-12D10L5`、DC 电源座、端子排、电解电容）真实 3D 外壳距相邻 SMD `>= 2.0 mm`。
3. **布线前完成二端对称无源器件 `0°/180°` 飞线解缠**，随后一次性整理全部 `Designator` 朝向为 `0°/90°` 且零碰撞。

### Phase 2：地平面、过孔栅栏与 `NC` 通孔 `NO_POURS` 禁铜
1. 4 层模拟/混合板首选 `S-G-G-S`（`JLC04161H-3313`），**外层默认零盲目地铜铺设**，内层双完整 `GND` 平面回退板边 `0.50 mm`。
2. 铺铜前运行 `python scripts/lceda_workflow_helper.py plan-nc-keepouts <board.epro2>`，为所有穿透内层平面的 `NC` 镀铜通孔生成 `NO_POURS` 禁铜区。

### Phase 3：主干分层布线 + 强制 `route_surgeon.py` 去碎线微折闭环
1. 宽电源/基准星形干线锁死在 `L4`，精密模拟反馈锁死在 `L1`；`L18 <= 1.0 mm` 伴随回流地孔在信号出线桩定型后再放，并校验与所有焊盘（**含 `NC` 焊盘**）净空。
2. **网格/脚本布线完成后必须执行 `route_surgeon.py --min-clearance-mm 0.18`** 消除 off-grid `0.03–0.24 mm` 狗腿微折、归并共线并简化多段阶梯（同时遵守 `RT-11B` 斜线 `<= 2.9 mm` 与 `0` 急性折返），把 `< 0.5 mm` 碎线率压至 `< 25%`（目标 `< 20%`）、`short_jogs` 压至 `< 3%` 后再回写 EDA 复跑严格 DRC。

### Phase 4：一键全门禁验收与独立底面渲染
```bash
# 0. 上传 EDA 跑正式 DRC 前先 0.2s 离线预检铜距/非45°/异网SMD穿体（RT-FANOUT-001）
python .agents/skills/schematic-pcb-design/scripts/lceda_workflow_helper.py preflight <project.epro2|board.json>

# 1. 一键运行原理图物理 + 正向布局/外框/Mark + 走线美学/铜皮岛/品类守卫 + 量产 DFA 全栈商业门禁
python .agents/skills/schematic-pcb-design/scripts/lceda_workflow_helper.py audit-all <project.epro2> [--pcb-board board.json] --strict-commercial

# 2. 独立生成真实底层 (L4) 铜箔检验图（与顶层图自动做 SHA-256 差异校验）
python .agents/skills/schematic-pcb-design/scripts/lceda_workflow_helper.py render-layer <project.epro2> --layer bottom --out docs/2D_Bottom_L4.png --compare-top docs/2D_Top.png
```
再叠跑嘉立创官方 `checkDetailed().totalCount == 0`、`route_score.py` 与 `gerber_gate.py` 全部 `EXIT=0` 方可投板。
