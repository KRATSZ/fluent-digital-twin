# 信息边界：哪些数据在文件里，哪些只在运行时（第五十七轮）

50 多轮下来，我把软件的数据层翻了一遍。这份表说明**每一类数据到底在哪**，
以及**哪些是文件层根本拿不到的** —— 免得后来人重复搜索。

## 一、文件层拿得到的（已提取并验证）

| 数据 | 文件 | 我们怎么用 | 验证 |
|---|---|---|---|
| 台面摆位 | `Workspaces\*.xwsp` → `.xcmp`/`.xsit`/`.xcon` | `core/worktable.py` 求值 | 446/446 节点，独立复算偏差 **5.684e-14 mm** |
| 耗材几何 | `Worktable\Meshes\*.xmsh` | `core/xmsh.py` 解码 | 317/317，与独立解码器误差 **0** |
| 手臂几何 | `meta\<Arm>\*.x3d` | `core/x3d.py` | 11 模块；MCA96 51 part/146,043 面 |
| 轴层级与锚点 | 同上（`X_AXIS>Y_AXIS>Z_AXIS>HEAD`） | `core/stage.py` | HEAD 底面中心 `[-9.00, 85.26, -66.10]` |
| 工作台 3D 相机 | `.xscr` 的 `CameraView`（`vPos/vLook/vUp`） | `tools/scene_camera.py` → 浏览器默认视角 | 与面板并排比对，朝向一致 |
| 脚本结构与语句 | `.xscr`（XML，`sd:VxData` v4） | `tools/xscr_info.py`、`tools/make_xscr.py` | 生成物元素序列与厂商脚本**完全一致（134 个元素）** |
| 移液默认参数 | `.xscr` 语句 | 原样保留 | `AirgapSpeed=70`(58)、`AirgapVolume=10µL`(58)、`BlowoutAirgap=0`(73) |
| 移液速度/延时/气隙 | `.xlqc`（59 个液体类别，按器件子类存） | `tools/liquidclass_info.py` → `out/liquidclasses.json` | Fca `MoveSpeed=450/60`、`SearchSpeed=60`；`AspirationDelay=200ms` |
| 液体类别与器件映射 | `.xscr` 的 `LiquidClassName` + `.xlqc` 的 `PipettingDeviceType` | 选臂/选类别 | `Water Free Single` 覆盖 Fca/Mca96/Mca384/AirFca |
| GWL 两条方言 | `Worklists\*.gwl` + 审计目录的厂商生产件 | `core/worklist.py`、`tools/gwl_dialect.py` | 6 份基准逐字段一致 |

## 一点五、`system.config` 的结构（第 61 轮修正）

早先说"`TeMotionDriveConfiguration` 没有轴名"，**这个结论是错的**。轴名在它的子节点里：

```xml
<FunctionConfiguration>
  <FunctionID>1</FunctionID>
  <FunctionName>X</FunctionName>     ← 轴名
  <FunctionEnabled>true</FunctionEnabled>
</FunctionConfiguration>
```

实测 59 个 `FunctionName`：`X / Y / Z / Z1 / Z2 / R / S / G / P / DRIVE / VALVE / BRAKE / I2C / COM 1 /
USB Host Interface / Lower DiTi I/O / Y first tip / Y last tip`。

模块归属在 `ConfigurationDictionary` 的 `Configuration` 元素上（`IdSuffix`）：

| IdSuffix | 类型 |
|---|---|
| `MCA:1` | `McaSetupConfiguration`（64 个叶子：夹爪/退枪头/柱塞位置、`Mca384Tip0XOffset=51.75`） |
| `LIHA:1` | `LihaSetupConfiguration`（110 个叶子） |
| `CGA:1` | `CgaSetupConfiguration`（15 个叶子，含 `HeadToGripperOffset=37`） |
| `INSTRUMENT` | `InstrumentConfiguration`（`XDisplacement=0`、`InstrumentXRange=1932`） |

**模块号 → 设备/轴 的映射**（第 62 轮补齐）：外层 `Configuration@IdSuffix` 是 `MODULE:N/FUNCTION:m`，
内层 `<IdSuffix>` 才是设备标识：

```
MODULE:0/FUNCTION:0   -> LIHA:1/CONFIGURATION:X     TeMotionConfig
MODULE:0/FUNCTION:1   -> LIHA:1/DRIVE:X             TeMotionDrive
MODULE:36/FUNCTION:0  -> MCA:1,384/CONFIGURATION:X  TeMotionConfig
MODULE:36/FUNCTION:1  -> MCA:1,384/DRIVE:X          TeMotionDrive
```

工具：

```powershell
python tools\instrument_config.py --map --device MCA   # 82 条映射，按设备过滤
python tools\instrument_config.py MCA --grep Position
python tools\instrument_config.py LIHA:1/DRIVE:X       # 单轴驱动全字段
```

**但 X 驱动里没有 mm 级原点**：`LIHA:1/DRIVE:X` 的 196 个叶子全是电机/编码器级参数
（`Speed=1.8`、`Acceleration=3.8`、`EncoderOffset=0`、`PolesPairs=50`、`LinesPerRotation=1024`…），
**没有任何"该轴在台面上的 X 起点"**。

## 一点五五、审计日志里的三条硬证据（第 76 轮）

`C:\ProgramData\Tecan\VisionX\AuditTrail\*.csv` 是**真实运行记录**，里面有三条关键事实：

**① 厂商样本 `SOP03_WHT.gwl` 被软件真的加载过**

```
2026-03-26 16:16:09.658 ; Method - siat_wht_sop3 ; Statement: LoadWorklist ;
Source file: C:\FluentData\OutputFiles\SOP03_WHT.gwl, Target file: …AuditTrail\Data\SOP03_WHT_…
```

—— 这正是我们当基准的那份**索引方言**工作单。所以那条方言不是"看起来像"，
而是**软件实际 LoadWorklist 成功执行过的文件**。

**② `Convert CSV to GWL` 的输入输出**——**这条把索引方言的编号含义定死了**

审计归档里同时存着那一对文件（`AuditTrail\Data\`）：

```
CSV :  SourceLabWare,SourceWell,TargetLabware,TargetWell,Volume
       8,A1,10,A1,20
       8,B1,10,B1,25
       …

GWL :  A;8;;;A1;;20;;;;
       D;10;;;A1;;20;;;;
       W;
       A;8;;;B1;;25;;;;
       …
```

**结论**：索引方言里的数字 **就是方法里给耗材编的号（labware id）**，
它在 FluentControl 里与"台面上的耗材次序"一致 —— 所以**不是**"某个神秘的机架索引"。
这也解释了为什么我们按槽位号写出来的 `A;8;;;A1;;100;;;;` 与生产文件 `A;8;;;A1;;20;;;;`
**字段数与列位完全相同**（都是 11 段）。

> 于是"面板耗材编号"这条待办**不必再问人**：编号 = 台面耗材序号，我们已经这么做，且与软件实际加载过的
> 文件逐字段一致。剩下只需一次"我们生成的那份被软件接受"的运行确认。

另一条观察：厂商这份在每个 D 之后插一行 `W;`（每次都洗）。我们默认不插 —— 这是**用法差异，不是格式差异**。

### 我们能复现软件的这段转换（第 78 轮）

新工具 `tools/csv2gwl.py` 吃同一份 CSV，产出与软件**逐行相同**：

```
CSV   : vendor_SOP03_source.csv（8 行数据）
GWL   : _csv2gwl.gwl（24 行）
比对  : 一致（参考 24 行 / 我们 24 行）
```

于是"CSV 工作单"成为除自然语言之外的**第二条输入路径**，而且这条路径有软件产出的逐行基准。

### 一个未决风险：生产文件末尾有 512 位签名，我们不产出

| 文件 | 来源 | 末尾签名 |
|---|---|---|
| `vendor_SOP03_loaded.gwl` | **软件自己**（Convert CSV to GWL） | **512 位十六进制** |
| 我们生成的所有 `.gwl` | 我方 | 无 |

512 hex = 256 字节 = **RSA-2048 签名的长度**。试过若干常见哈希（sha256/sha512/sha3_512/blake2b ×
4 种换行组合）**都不匹配**，所以它不是简单摘要，很可能是带私钥的签名。

**这意味着什么**：如果软件在加载时强制校验签名，我们这种"自己写的"文件会被拒。
目前已知：第 14 轮对照实验里，我们的坏文件在第 2 行就报语法错、我们的正常文件不报错 ——
但那只能证明**语法**被接受，不能证明签名被接受。

#### 追查结果：**解析器不校验它**（第 79 轮，代码级证据）

| 查了什么 | 结果 |
|---|---|
| 谁引用了 `SignatureVerificationService.dll` | 只有 `Tecan.CommonComponents.dll`、`System.Security.Cryptography.Xml.dll`（**XML** 签名，用于证书/审计）和它自己 |
| `Tecan.Core.Worklist.Parser.dll` 是否引用签名服务 | **不引用**；全文件只有 `signature` 一词，且是 .NET 反射报错文字 |
| 解析器里有没有 hash/checksum/crc/verify 逻辑 | **没有** |
| `Worklist.dll`、`Pipetting.Worklist.Engine.dll` | 同样没有哈希相关标识符 |
| 谁实现 `Convert CSV to GWL` | `Scripting.Worklist.dll`，界面文案含 **"Generate a worklist file that can be loaded and executed"**；该 DLL 只有 `GetHashCode`/`HashSet` |

结论：**GWL 的加载路径不校验末尾那 512 位**。风险从"可能被拒"下调为"解析器不查"，
但仍以一次真实加载为准。

补充：**CSV 原文末尾也有同样的 512 位行**（`64C2EB1A…`），GWL 里是另一串（`F0396FD9…`）——
说明它来自**上游数据（LIMS/InportFiles）**，是源侧完整性标记，转换时并不原样复制。

**③ 还存在一种"CSV → GWL"的语句**

```
2026-03-26 16:16:09.439 ; Method - siat_wht_sop3 ; Statement: Convert CSV to GWL ;
Source file: C:\FluentData\InportFiles\SOP03_WHT.csv, Target file: …SOP03_WHT_…
```

—— 71 个脚本里没见过这个语句类型：**工作单可以由方法自己在运行时从 CSV 生成**。
这给"怎么把工作单送进软件"提供了第二种姿势（我们走的是 LoadWorklist 直接指向 .gwl）。

**③ 坏文件被拒时的完整报错**

```
2026-10-31 14:24:20.217 ; Method - NewScript-9 ;
Message: Parsing failed in line 2: Invalid syntax for 'A' GWL statement:
         Invalid well position 'A1'. [GWL file: '…\Worklists\…']
```

—— 与我们第 14 轮那次对照实验完全吻合（当时只看到界面报错，现在有了带时间戳的落盘记录）。

**日志里没有坐标**：`Journaling\*.txt` 是方法/撤销日志（`StartTime`/`VariableId`/`CarrierID`/`TipsToUpdate`），
`DumpFiles`、`PathFinderDumps`、`Output` 都是空的。所以**日志不是找三臂 X 的第九条路**
（不过 `TipsToUpdate`+`CarrierID` 说明软件同样用"某载体当前挂了哪些吸头"这个模型，与我们 `TipState` 一致）。

## 一点六、还有哪些配置目录（第 63 轮补充）

| 目录 | 内容 | 有用吗 |
|---|---|---|
| `InstrumentConfigurations\*.config`（6 个） | 各机型整机配置：`1080_liqFCA_MCA_RGA.config`（= 当前 `system.config`，379116 字节）、`480_*`、`*_FluentID`、`*_airFCA*` | ✅ 说明机型变体；当前这台就是 `1080_liqFCA_MCA_RGA` |
| `DataBase\SystemSpecific\DriverConfiguration\*.xdrv`（2 个） | `RGA 1`（夹爪：`GripDetection=1`、`Force=20`、`Speed=100`、`RegripStation=Regrip_Pos`）、`SampleTracking` | 🟡 有夹爪参数，无坐标 |
| `DataBase\SystemSpecific\Configuration\*` | 运行时会话/配置标记（启动时被写） | 🟡 不是模型数据 |
| `InstrumentInformation\` | 只有 `system.config` + `SerialNumber.txt` | ✅ 无校准文件 |

## 一点七、贴图（`.xtx`）是什么、不是什么（第八十一轮）

`DataBase\SystemSpecific\Worktable\Textures\*.xtx` 共 **68 个**，每个是 XML
（`WorktableTexture`），带 `<ObjectName>`（如 `200ul SIATBoxs_Front`）和一段
`<Bitmap>` —— 实际是 **base64 的 JPEG**（标签叫 Bitmap，内容不是 BMP）。

全部解码后可以看清它们**是什么**：

| 观察 | 说明 |
|---|---|
| 尺寸 | 178x69 到 695x496 不等 |
| 内容 | **蓝图式线稿**：浅色底 + 黑色轮廓，画出吸头盒正面的排孔 |
| 命名 | `*_Front` / `_Back` / `_Left` / `_Right`（四条正交视图） |

所以它们是**工作面 2D 示意图**（编辑器里画耗材图形用的），**不是 3D 表面材质**。

配一个关键事实（第九十一轮修正措辞）：**本机这批网格里没有 UV 数组**
（每个 mesh 节点是 2 个 Single 数组 + 1 个 Int32 = 顶点/法线/三角索引），所以贴图贴不上。
但**格式本身是支持 UV 的** —— `MESH3D_MEMBERS` 里就有 `textureCoords`。

### 颜色已经提取出来了（第九十二轮）

`tools/mesh_colors.py` 把每个部件的材质颜色解了出来 —— **317/317 个网格、6552 个部件、132 种颜色**。

解析路径（实测有效）：

```
Mesh3D.material  ->  MemberReference(rt=9, ref=<oid>)  ->  Material3D
Material3D.members = ambient, diffuse, specular, emissive, shininess,
                     textureFile, transparent, transparentColor
Color 记录的原始字节里，ARGB 是尾部 12 字节的第一个 int32
     例：A6A6A6FF = RGB(166,166,166)
```

统计结果：

| 项 | 数值 |
|---|---|
| 网格 / 部件 | 317 / **6552** |
| 唯一颜色 | 132 |
| 最常见 | `#808080`(1298)、`#E5E5E5`(503)、`#707070`(451)、`#E1E1E1`(440) |
| 近灰/黑白占比 | **85.3%** |
| 最鲜艳的几种 | `#FFCC00`、`#FF0000`、`#00FFFF`、`#00FF00`、`#0000FF`（多为标记/强调件） |

**所以第 81 轮"颜色只能近似"这个结论是错的**：颜色一直在数据里，只是解码器没取。

### 【更正】第 93 轮那次接线其实是**死代码**（第一百轮发现）

`scene_from_tree` 里我写的是：

```python
scene['nodes'].append({
    **({'color': _col} if _col else {}),   # 材质色
    ...
    'color': pick_color(node),             # ← 后写的键**覆盖**了上面
})
```

Python 字典字面量里**后写的键胜出**，所以材质色从来没进过场景。
验证：场景颜色集合与材料色板**交集为 0**。

修好之后（`--color-mode material`）**结果反而更差**：很多网格的"出现最多的不透明色"
是纯黑，板子整块变黑。原因是我们按"每 guid 取众数"聚合，把阴影/内腔的黑色当成了主色。

**所以现在的选择**：

| 模式 | 效果 |
|---|---|
| `group`（**默认**） | 按功能组标定的调色板，与面板亮度分布对齐，看着最接近软件 |
| `material` | 软件 `Material3D` 的真实颜色，但众数聚合会把黑色选出来，观感更差 |

结论：**"数据驱动"不等于"更好"** —— 材质色是对的，但聚合方式还没做对。

### 两种上色方式对比（第一百零一轮）

排除近黑（`max(r,g,b) < 40` 视为阴影/内腔）后再取众数，`material` 模式改善了一些，
但仍明显偏暗：载架整片发黑，只有零星青色点缀；而 `group` 调色板是浅灰 + 黄枪头盒 + 绿槽，
**更接近软件面板**。

判断依据（`out/_color_compare.png`）：

| 模式 | 观感 |
|---|---|
| `group`（默认） | 浅灰结构 / 黄枪头盒 / 绿槽 —— 与面板一致 |
| `material`（近黑已排除） | 载架发黑、色调偏暗，明显不如 group |

原因：软件渲染还叠了光照与选中态，而我们是**按整份网格取一个色**，
部件级的层次（亮灰 0.9 / 深色 0.2 / 蓝灰 0.57）在被聚合时丢掉了。
要让 material 模式可用，得**按部件着色**（几何要保留部件区间），这是一块独立工作。

所以默认仍是 `group`；`--color-mode material` 保留作为数据通路与后续工作的基础。

### 已接进渲染（第九十三轮，见上方更正）

`scene_from_tree.py` 现在读 `out/mesh_colors.json`，给每个 guid 取**出现最多的不透明色**当主色，
写进场景节点的 `color` 字段；渲染器（`render.py` 早就有 `n.get('color')`）和查看器
（`viewer.html` 的 `hexToMat`，现已同时支持 `"#rrggbb"` 与 `[r,g,b]`）都用上了。

实测 `scene_col.json`：**1975/1975 节点带颜色**（100%），分布：

```
rgb(0.46,0.50,0.57) ×1476    结构/框架
rgb(0.55,0.57,0.60) ×403
rgb(0.90,0.82,0.62) ×16      米色耗材
rgb(0.93,0.88,0.58) ×9       黄色枪头盒
```

出图能看到黄枪头盒、绿色槽、白板、灰机身 —— **颜色来自软件自己的 `Material3D`**，不是猜的。

### 与软件面板的对照（第九十四轮）

把软件面板截图里的 3D 视图裁出来对比：软件那边**整体是灰的**，只有两个物件是**橄榄绿**和**薄荷绿**。

去我们的 131 色调色板里查：

| 面板里看到的 | 调色板里有吗 |
|---|---|
| 橄榄绿 (≈90,110,30) | ❌ 没有 |
| 薄荷绿 (≈130,255,220) | ✅ 有，`#66FFCC`（102,255,204），另见 `#9BFFFF`、`#00FF00`、`#00FFFF` |

**结论**：软件那两处绿/青属于**高亮（选中/标记）色**，它们和基础色**存在同一张材质表里**。
而我们现在按"每个 guid 取出现最多的不透明色"着色，所以灰色占了主导（85%），
那些饱和度色被平均掉了。

要还原高亮，需要**按部件着色**而不是按整份网格取主色 —— 目前导出的几何是按网格合并的，
得先在导出里保留部件区间。列为待做。

### 颜色确实在数据里（第九十一轮）

`MESH3D_MEMBERS = ('children','addendums',**'color'**,**'material'**,'vertices','textureCoords',
'normals','triangles',…)`，实际解码时 `class_names` 也出现了：

```
["ArrayList", "Color", "Material3D", "Mesh3D", "Mesh3DCollection", "MeshArchiveGraph"]
```

也就是说**每个部件的颜色是有据可查的**，只是我们的解码器目前只取几何、把 `Color`/`Material3D` 丢掉了。
把颜色接进场景 JSON 需要遍历 NRBF 记录（`Color` 对象与 `Mesh3D` 节点的对应关系），
属于**独立的一小块工作**，尚未做。

**结论**：3D 外观的颜色在文件层只能近似（软件那套是按类别的平涂），
不影响几何、摆位、运动这些真正的"一模一样"。

工具：`python tools/texture_palette.py [--json out/tex.json] [--dump out/textures]`

## 二、文件层拿**不到**的（运行时才知道）

| 数据 | 为什么 | 证据 |
|---|---|---|
| **插入深度 `submergeDepth`** | `.xlqc` 里只有 `<Submerge>submergeDepth</Submerge>`，是个**符号变量**；71 个脚本里**没有一处定义它** | 本轮扫描：4 个类别文件都是同名符号，脚本 0 处定义 |
| **"哪个 MoveSpeed 对应哪个相位"** | `.xlqc` 只给了 450/60/10 三个数，没有语义绑定 | 第 55/56 轮；硬套 10 mm/s 算出 1200 帧/段 |
| **吸液速度的实际取值** | 是 `if(volume<5,30,round(…))` 这种**按体积的公式**，且不同器件不同式子；器件在实际运行时才定 | 第 55 轮 |
| **横移/升降的额定速度** | `system.config` 里 20 个 `MaxSpeed` 全在 `<ReducedMovementData>`（安全/示教降速模式：200mm/s、加速度 300、力系数 0.2），不是常规行程速度；95 个 `SpeedRange` 只有上下限（0.1–1000 / 0.1–780） | 第 59/60 轮。**第 84 轮更新**：轴名在 `TeMotionDriveConfiguration` 的**子元素** `<IdSuffix>LIHA:1/DRIVE:X</IdSuffix>` 里，映射已可证；仍只能取 `ReducedMovementData`（保守下限），常规行程速度文件里没有 |
| **命名位置（`Regrip_Pos` 之类）的坐标** | `DriverConfiguration\*.xdrv` 里只写名字（`<RegripStation>Regrip_Pos</RegripStation>`）；`Regrip` 在 ProgramData 下**只出现在 DLL 里**，数据文件里没有定义表 | 第 63 轮 |
| **三臂各自的 X 安装位** | 轴名有了（`FunctionName`），但**没有任何字段是"该轴在龙门上的安装 X"**：MCA 的 27 个 Position 全是机头机构；`INSTRUMENT.XDisplacement=0`；整机 x3d 只有 2 个 `Transform`；`LiHaOnVx.dll` 的 `AxisOffset` 是 **`zOffsetProvider`（Z 方向）** | 第 12/16/41/61/**80** 轮（**九条路**都试过） |
| **面板 UI 缩放/视野** | 脚本只存相机位置，不存 zoom/fov | 第 52 轮：面板比同相机渲染更放大 |
| **台面耗材编号（机架索引）** | 工作台目录无 Rack 定义；索引是运行时枚举 | 第 46 轮；`tools/rack_map.py` 只能给候选 |
| **运行期解析结果** | GWL 只在 Run 时解析 | `probe/FINDINGS_gui_automation.md` |
| **DI 组合根** | `World.Initialize()` / `Worklist.Read()` 都要主进程内的 Ninject 图 | 第 31 轮：桩能过构造，`Read` 里要 `IResolutionRoot` |

## 三、结论：什么能对齐，什么对齐不了

**能对齐（已做）**：几何、摆位、朝向、相机位置、脚本结构、GWL 格式、液体类别参数。

**对齐不了（文件层无解）**：

1. 面板的**缩放**（只有位置没有视野）→ 只能定性比朝向
2. **三臂 X 落位**（无任何文件来源）→ 现在是 0/900/1500 占位，图上已标注
3. **插入深度与相位速度**（符号变量，运行时求值）→ 我们的 `dip=15mm` 与固定帧数是近似

这三项要么等一次人工基准（1、2），要么只能保持近似并标注（3）。

## 四、给后续接手者的话

- **不要再去搜索"文件里有没有 X"**：这张表就是穷举结果，六条找 X0 的路、三条反推相机的路都留了记录
- 想推进 1、2，只需要一个来自软件界面的事实（一帧画面 / 一次点击）
- 想推进 3，只能跑起来看真机/仿真的实际运动，然后反推
- **每次改动都要有断言兜底**：这个项目已抓到 5 个"看着正常但没干活"的 bug
  （取枪头悬空、路径穿模、`--dist` 空转、孔位换 A1、IR 形状不兼容），全部靠新增断言才暴露
