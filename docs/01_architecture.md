# 架构

## 一句话

自然语言 → **协议 IR** → 硬校验 → **3D 预览** + **`.gwl` 工作列表**。

中间那层 IR 是信任边界：人能看懂、能改，改完重新校验。

---

## 数据流

```
用户描述（自然语言）
   │  AI 客户端读 skills/fluent-protocol/SKILL.md
   ▼
高阶 spec（JSON）               ← AI 写的，结构简单
   │  core/expand.py 展开
   ▼
协议 IR（JSON）                 ← 人能改，格式稳定
   │  core/validate.py 硬校验
   ├──────────────┐
   ▼              ▼
场景 JSON       工作列表 .gwl
（Three.js）    （Tecan 格式）
   │              │
   ▼              ▼
浏览器 3D 预览   FluentControl 里 Load Worklist
```

---

## 三个中间产物

### 1. 高阶 spec

AI 面向的东西。只描述「做什么」，不描述「怎么动」。

```json
{
  "name": "serial dilution",
  "labware": [{"label": "Src", "type": "96 Deep Well 2ml", "slot": 2}, ...],
  "tip_box": "Tips",
  "waste": "Waste",
  "initial_volume_ul": {"Src": 1500},
  "operations": [
    {"op": "dilution_series", "chain": ["Src","A","B"], 
     "wells": "A1:H1", "volume_ul": 100, "channels": 8}
  ]
}
```

支持三种高阶操作：`transfer` / `dilution_series` / `dispense_series`。
展开器负责拆成底层原语（`get_tips` / `aspirate` / `dispense` / `drop_tips`）
并处理枪头复用记账。

### 2. 协议 IR

系统的中枢。所有模块都吃它。

```json
{
  "schema_version": 1,
  "name": "...",
  "labware": [{"label":"Src","type":"96 Deep Well 2ml","slot":2,"rotation":0}],
  "steps": [{"op":"aspirate","labware":"Src","wells":"A1:H1",
             "volume_ul":100,"channels":8,"tip_indexes":[0,1,2,3,4,5,6,7]}],
  "meta": {"initial_volume_ul": {"Src": 1500}}
}
```

**可编辑性**：纯 JSON，无二进制字段，人可以直接改完再校验。

### 3a. 场景 JSON

给 `viewer/` 用。包含：

| 字段 | 内容 |
|---|---|
| `objects` | 台面耗材实例（位置、旋转、孔位几何参数） |
| `meshes` / `meshes_lod` | 网格清单（二进制文件的元数据） |
| `arm.parts` | 分层机械臂装配信息 + 吸头锚点 |
| `timeline` | 逐帧的 `x` / `y` / `h` + 事件列表 |
| `initial_volume` | 起始液量（算液面用） |

### 3b. 工作列表 `.gwl`

Tecan 格式，纯文本。字段定义见 `probe/FINDINGS_worklist_format.md`。

---

## 模块职责

```
servers/fluent-mcp/
├── server.py            本地 HTTP 服务（预览界面 + REST API）
├── mcp_server.py        MCP 服务（stdio JSON-RPC，4 个工具）
├── demo.py              端到端演示
└── core/
    ├── labware.py       耗材目录 + 孔位数学（A1 ↔ 1..N）
    ├── ir.py            协议 IR 数据类 + 序列化
    ├── expand.py        高阶 spec → 底层原语（含枪头记账）
    ├── validate.py      硬校验闸门
    ├── worklist.py      .gwl 读写（手册 p.386-388 规范）
    ├── scriptxml.py     脚本 XML 解析（另一种 .gwl）
    ├── formats.py       格式嗅探 + 统一加载
    ├── meshbin.py       OBJ → 二进制 + 顶点聚类降面
    └── scene.py         IR → 场景 JSON（含轨迹插值）
```

**依赖方向**：`core/*` 互不依赖 web 层。`server.py` / `mcp_server.py` / `demo.py`
都只是 `core/*` 的调用方。

---

## 硬校验（信任边界）

`core/validate.py` 是唯一的守门人。`fluent_preview` 和 `fluent_emit_gwl`
在校验失败时**默认拒绝执行**。

检查项：

| 错误码 | 检查什么 |
|---|---|
| `well_not_exist` | 孔位是否在该板的行列范围内 |
| `over_capacity` | 单次体积是否超孔容 |
| `overflow` | 排液后是否溢出 |
| `insufficient_liquid` | 源孔液量是否够（含多通道共用源孔） |
| `no_tips` | 吸液前有没有装枪头 |
| `dispense_gt_carried` | 排的是否多于枪头里有的 |
| `tipbox_overuse` | 枪头盒够不够用 |
| `labware_not_on_deck` | 引用的耗材是否在台面上 |

液体守恒是逐孔跟踪的：吸减排加，起始量来自 `meta.initial_volume_ul`。

**多通道共用源孔**是个容易漏的点：8 通道吸 1 个储液槽孔，
实际抽取量 = 体积 × 通道数（不是 × 孔数）。

---

## 几何与运动学来源

**全部来自 FluentControl 软件本体，没有一样是手绘的。**

| 资产 | 来源 | 提取方式 |
|---|---|---|
| 台面耗材网格 | `C:\ProgramData\Tecan\VisionX\...\Meshes\*.xmsh` | Base64 → BinaryFormatter → Deflate → Mesh3D 树 |
| 机械臂网格 | `...\Core\Recent\Data\meta\Mca96\Mca96.x3d` | X3D 解析，按 `X_AXIS`/`Y_AXIS`/`Z_AXIS` 分层 |
| 吸头锚点 | 同上 `HEAD` 节点 | 包围盒底面中心 |
| 孔位规则 | ANSI/SLAS 标准板 + 手册 Position 定义 | 列优先，A1=1 |
| GWL 格式 | 手册 p.386-388 + `Tecan.Core.Worklist.Parser` 记录类 | `ToString()` 实测对照 |

---

## 坐标约定

| 层 | 单位 | 朝向 |
|---|---|---|
| Tecan `.xmsh` | 毫米 | Z-up |
| Tecan X3D | 米 | Y-up |
| 项目内部（IR / 场景） | 毫米 | Y-up |
| Three.js | 米 | Y-up |

统一在 `meshbin.convert_mesh` 里做单位归一（最大边长 < 5 判定为米，×1000）。
X3D 到预览坐标的旋转是 `(x,y,z) → (z,y,-x)`。

---

## 已知缺口

| 缺口 | 影响 | 记录 |
|---|---|---|
| 模型坐标 → 台面坐标的变换矩阵 | 台面摆位是示意性的 | `probe/FINDINGS_arm_axes.md` |
| `World.Initialize()` 需要 DriverManager | 拿不到真实摆位 | `probe/FINDINGS_stage2.md` |
| `.gwl` 未实际导入验证 | 格式对齐了但没跑过 | `probe/FINDINGS_gwl_import.md` |
| 无碰撞检测 | 预览可能穿模 | — |
