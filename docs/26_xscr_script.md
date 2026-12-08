# `.xscr`（脚本）格式：相机、语句、工作区引用都在这（第四十九轮）

## 一、发现了什么

`DataBase\**\*.xscr` 是软件自己的**脚本**（一整个 Method），**XML 明文**，不是二进制：

```xml
<sd:VxData ... dataStoreVersion="4">
  <Payload>
    <ObjectName>NewScript-9</ObjectName>
    <Reference><Guid>4094aecb-…</Guid><TypeId>WorktableWorkspace</TypeId>
               <ObjectName>20260129_GUVwxl-Copy 1</ObjectName></Reference>
    <Reference><Guid>…</Guid><TypeId>LiquidClass</TypeId><ObjectName>Water Free Single</ObjectName></Reference>
    <FileReference><File>C:\ProgramData\Tecan\VisionX\Worklists\bad_test.gwl</File></FileReference>
    <PayloadData><Script version="2.0">
      <Properties>
        <VxWorkspaceData>
          <BaseWorkspaceName>4094aecb-2036-4666-980d-f795c90044c5</BaseWorkspaceName>
          <CameraView>&lt;WorktableCameraPosition&gt;
              &lt;vPos&gt;989.5, 303.25, 2745.48&lt;/vPos&gt;
              &lt;vLook&gt;0, 0, -1&lt;/vLook&gt;&lt;vUp&gt;0, 1, 0&lt;/vUp&gt;
          </CameraView>
        </VxWorkspaceData>
      </Properties>
      <Commands><ScriptGroup><Objects>
        <Object Type="Tecan.Core.Worklist.Data.LoadWorklistStatementDataV4"> … </Object>
      </Objects></ScriptGroup></Commands>
    </Script></PayloadData>
```

## 二、四件立即可用的东西

### 1）**工作台 3D 视图的相机就在这里**

```xml
<vPos>989.5, 303.25, 2745.482282836112</vPos>
<vLook>0,0,-1</vLook>   <vUp>0,1,0</vUp>
```

- 单位是 **mm**，与我们的场景**同一个坐标系**（x≈989.5 正好是台面宽度 1979 的一半，y≈303.25 是深度 606.5 的一半）
- 这解释了我前面三轮为什么用图像反推都失败：**相机不是猜出来的，是存下来的**
- 71 个脚本各自存了不同的相机（用户各自调过），所以"面板相机"没有全局默认值，
  **每个脚本/每次保存都不一样**。参考面板截图对应脚本的相机是上面那个（正上方俯视）

用这个相机渲染我们的场景：

```powershell
python tools\render.py out\scene_gv.json out\top.png --eye 989.5,303.25,2745.48 `
       --target 989.5,303.25,0 --up 0,1,0 --no-fit --w 900 --h 420
```

### 2）**`GWL file uses Well Index Numbers` 是勾选状态**

参考截图里的 Load Worklist 参数面板明确显示这个复选框**已勾选** —— 印证了我们默认输出"孔序号"是对的（`docs/09`）。

同一面板还有一条重要设置：**`If Labware not found on Worktable` = `Skip entries without warning`**
—— 意思是工作单里引用了台面上没有的耗材时，软件**默认跳过且不提示**。
这解释了一种风险：名字写错时不会报错，只会有条目被静默跳过。

### 3）脚本语句结构完整可读

`LoadWorklistStatementDataV4` 的参数都在：

```xml
<HandleMissingLabwareOption><HandleMissingLabwareOptionEnum>SkipWithoutWarning</…></…>
<SkipInitialWash>False</SkipInitialWash>
<SelectedTips><Object Type="System.Int32"><int>0</int></Object> … <int>7</int></SelectedTips>
<WashParametersList>…<WasteVolume>3</WasteVolume><CleanerVolume>4</CleanerVolume>…</WashParametersList>
<GetDiTiParameters><AirgapSpeed>70</AirgapSpeed>…</GetDiTiParameters>
```

这意味着 **`.xscr` 可以按模板生成** —— 从"一句话"一路到"能在软件里跑起来的脚本"是可行的。

### 4）脚本与工作区是绑定的

每个脚本记着它跑在哪个工作区（GUID + 名字）。71 个脚本分布在 25 个工作区上：

| 工作区 | 脚本数 |
|---|---|
| Base Worktable | 13 |
| 0807 ZRR-EXP For 780 backup | 10 |
| NewWorktable-1 | 6 |
| Worktable_wanght | 6 |
| 20260129_GUVwxl / 20250728GUV | 各 5 |

## 三、工具

```powershell
python tools\xscr_info.py                    # 全部脚本按工作区汇总
python tools\xscr_info.py <file.xscr>        # 单条详情（工作区/液体类别/gwl/相机/语句）
python tools\xscr_info.py --cameras          # 只列相机
```

参考脚本已存为夹具：`tests/fixtures/refs/vendor_script_loadworklist.xscr`。

## 三点五、现在可以**生成** `.xscr` 了（第五十轮）

`tools/make_xscr.py` —— 基于厂商参考脚本做**最小替换**（只改脚本名 / 工作区 GUID 与名字 / 引用的 .gwl），
其余几十个我们不完全理解的字段原样保留：

```powershell
python tools\make_xscr.py out\demo.gwl --name "LabscriptAI Demo" `
       --workspace "20260129_GUVwxl-Copy 1" --guid 4094aecb-2036-4666-980d-f795c90044c5 `
       --out out\demo.xscr
python tools\make_xscr.py --list-workspaces        # 看有哪些工作区可绑
```

也可以一条命令出全套（含脚本）：

```powershell
python tools\one_shot.py "…" --xscr
# gwl  : full.gwl（1 条动作记录）
# xscr : full.xscr（工作区 20260129_GUVwxl-Copy 1）
# 动画 : 116 帧 / 4 事件
```

**校验判据**（`tools/test_xscr.py`，不依赖在软件里打开）：

| 项 | 结果 |
|---|---|
| XML 可解析 | PASS |
| **元素序列与厂商参考脚本完全一致（134 个元素）** | PASS |
| 脚本名 / 工作区 GUID / 引用 .gwl 替换生效 | PASS |
| `LoadWorklistStatementDataV4` 语句保留 | PASS |
| `SelectedTips` 仍是 0..7（8 通道） | PASS |
| 相机块保留 | PASS |

"元素序列一致"这一条是关键：它证明我们**只改了值、没动结构**，而结构里那些不认识的字段
（`WorkspaceDeltas` / `VariableDeclarations` / 各语句必填项）全部原样保留。

## 三点六、两种脚本风格，以及"缺耗材"该怎么设（第五十一轮）

把 71 个脚本的 **3519 条语句对象**统计了一遍，软件里的脚本只有两种写法：

| 风格 | 代表语句 | 脚本数 |
|---|---|---|
| **加载工作单** | `LoadWorklistStatementDataV4` | 少量脚本 |
| **直接设备命令** | `Mca384GetTips/Aspirate/Dispense/DropTips`、`LihaAspirate/Dispense`、`AddLabwareDataV1`、`SetLocationStatement`、`LoopGroup`、`SetVariableStatement` | 多数脚本（最多的一个 412 条对象） |

**没有单独的 "Execute/Run" 语句** —— 说明 `LoadWorklist` 在执行时**既加载也运行**
（这也解释了"GWL 只在 Run 时解析"）。所以我们生成"单条 LoadWorklist 语句"的脚本就是**可运行形态**，
不需要再补语句。

### `HandleMissingLabwareOption` 有两个取值

| 取值 | 出现次数 | 行为 |
|---|---|---|
| `SkipWithoutWarning` | 21 | 工作单里引用了台面上没有的耗材 → **静默跳过**，继续跑 |
| `StopWithError` | 4 | 同上情况 → **报错停止** |

**我们默认用 `StopWithError`**：名字对不上就停下，而不是少做几步还当成功。
需要旧行为时 `--missing-labware skip`。

## 三点七、用软件自己的相机出图 + 朝向确认（第五十二轮）

`tools/make_views.py --xscr-camera <file.xscr>` 会额外渲一格"软件相机"视角：

```powershell
python tools\make_views.py --tag cam --xscr-camera tests\fixtures\refs\vendor_script_loadworklist.xscr
```

读 `CameraView` 的 `vPos/vLook/vUp`，用 `--no-fit` 直接摆相机（`target = vPos + vLook×1000`），
不受自动取景干扰。输出 `out/cam_sheet.png`，第 5 格就是软件视角。

### 朝向：**不镜像**（定性确认）

把"用软件相机渲的我们"和"软件面板截图"并排看：

- 两者都是**载体在左/中、右侧是空区**
- 面板明显更放大（只看到台面的一部分），所以**不能做像素级比对**
- 结论：**X 向右、无镜像**。此前"是否左右镜像"的疑问到此定性关闭

（仍不能定量，因为面板的取景是"脚本相机 + UI 缩放"，而 UI 缩放没有存进文件。）

## 三点八、浏览器默认就用软件视角（第五十三轮）

`tools/scene_camera.py` 把脚本里的相机写进场景 JSON 的 `meta.camera`：

```powershell
python tools\scene_camera.py out/scene_nl.json --from-xscr <file.xscr>
python tools\scene_camera.py out/scene_nl.json --clear        # 去掉，回到自动取景
```

查看器读到 `meta.camera` 就**直接摆相机**（不再自动取景）：

```js
camera.position.set(pos[0], pos[1], pos[2]);
camera.up.set(up[0], up[1], up[2]);
controls.target.set(target[0], target[1], target[2]);   // target = pos + look×1000
```

`one_shot.py --xscr` 现在一条龙做完：

```
gwl  : camdemo.gwl（1 条动作记录）
xscr : camdemo.xscr（工作区 20260129_GUVwxl-Copy 1）
场景 : scene_camdemo.json
视角 : 已套用脚本里的工作台相机（vPos/vLook/vUp）
```

于是**打开浏览器看到的就是软件里那个机位**（实测见 `out/viewer_swcam.png`：俯视台面、载体居中）。

## 三点九、软件自己的移液默认参数（第五十四轮）

把 71 个脚本里所有含"速度/气隙/延时/体积"的标签统计了一遍，得到一组**稳定的默认值**：

| 参数 | 取值 | 出现次数 |
|---|---|---|
| `AirgapSpeed` | **70** | 58（全部是 70） |
| `AirgapVolume` | **10** µL | 58（全部是 10） |
| `BlowoutAirgap` | 0 | 73（全部是 0） |
| `CleanerVolume` / `WashCleanerVolume` | 4 | 27 |
| `LiquidClassSelectionMode` | `SingleByName` | 63 |

另外：**脚本里没有"吸液速度"这类参数** —— 速度来自**液体类别**（`LiquidClassName` 常见
`Water Free Single` / `Water Mix_zrr` / `Water Free Single_wxlWATER`），不是命令里写死的。

这解释了一件早先的判断：我们的 `.gwl` 不写速度是**对的**，速度本就属于液体类别。

生成的 `.xscr` 会**原样保留**这些默认参数，`test_xscr` 里加了断言：

```
默认参数 AirgapSpeed       PASS  AirgapSpeed=70
默认参数 AirgapVolume      PASS  AirgapVolume=10
默认参数 CleanerVolume     PASS  CleanerVolume=4
```

（`BlowoutAirgap` 只出现在别的脚本里，这份模板没有，断言里标 SKIP 而不是假装通过。）

## 三点十、速度藏在液体类别里（第五十五轮）

第 54 轮发现"脚本里没有吸液速度参数"，这轮把它找出来了：**在 `.xlqc`（液体类别定义）里**。

`DataBase\SystemSpecific\LiquidClasses\*.xlqc` 共 **59 个液体类别**，每个都是 XML，
按**移液器件子类**（Fca / Mca96 / Mca384 / AirFca）各存一套参数。

`Water Free Single`（我们默认用的那个）实测：

| 器件 | MoveSpeed | SearchSpeed | 其他 |
|---|---|---|---|
| **Fca** | 450 / 60 / `retractSpeed` | 60 | `SniffBackVolume=0` |
| **Mca384** | 10 / 150 / `retractSpeed` | — | `Delay=200` |
| Mca96 | （只标注了器件类型，未覆盖参数） | — | — |

`MoveSpeed` 给出的是**真实移动速度（mm/s）**：450 = 快速横移，60 = 搜索，10 = 慢速接近。

吸液速度是**按体积的公式**（不同器件不同式子），例如：

```
if(volume<5, 30, round((5/(1+403*exp(-1.2*volume)))+10, 2))
if(volume<=10, 10, round((50/(1+554000000*exp(-0.4*volume)))+100, 2))
```

还有 `AspirationDelay=200` ms、`DelayAfterAspiration` 0/200/300/1000 ms、
前气隙 5/10/15 µL、后气隙 0/1/1.5 µL。

工具：

```powershell
python tools\liquidclass_info.py                         # 59 个类别列表
python tools\liquidclass_info.py "Water Free Single"      # 按器件分组看参数
python tools\liquidclass_info.py --json out/liquidclasses.json
```

**这解释了一件早就该解释的事**：我们的 `.gwl` 不写速度是对的 —— 速度属于液体类别，
工作单只引用类别的名字。同理，动画里"多久走完一段"本应由这些速度决定，而不是我拍帧数。

## 三点十一、帧数能不能按真实速度算？（第五十六轮）

试了，**默认不启用**，原因要说清。

液体类别给了三个 `MoveSpeed`：**450 / 60 / 10**（mm/s）。但它们只有名字和数量，
**没有"哪个用于抬升、哪个用于横移"的绑定**。直接套 10 mm/s 去升降 500 mm，
算出来 1200 帧/段（被截到 60），整段动画从 116 帧涨到 527 帧 —— 明显不合理。

所以：

| 模式 | 帧数 | 状态 |
|---|---|---|
| 默认（固定帧数：抬 6 / 移 8 / 降 6 / 接近 4） | 116 | ✅ 默认 |
| `--speed-profile`（横移 450、垂直 150、接近 60 mm/s） | 316 | 🟡 可选，相位映射未验证 |

`--speed-profile` 里的 150 mm/s 是我**在 450 和 60 之间选的一个值**，不是从文件读到的 ——
所以它默认关闭，并在文档里标成"未验证的相位映射"。宁可慢一格，不假装精确。

```powershell
python tools\protocol2anim.py out/ir.json --speed-profile
```

两条几何检查在两种模式下都通过（`check_animation` 1392 帧 / 48 事件全 PASS，`check_collisions` 穿越 0）。

## 三点十二、吸/排时长按公式算（第五十八轮）

上一轮说"相位映射未验证"，但**吸/排这一步是能算的** —— 液体类别里给了按体积的速度公式，
按器件区分：

| 器件 | 公式 | @100 µL |
|---|---|---|
| Fca | `round(145/(1+24.533·e^(-0.04·volume))+5, 2)` | **105.05 µL/s** |
| Mca96 | `round(118/(1+58.4·e^(-0.0678·volume))+2, 2)` | **112.66 µL/s** |
| Mca384 / AirFca | 同 Fca / 略高 | 105.05 / 105.96 |

于是吸 100 µL 需要 **100/105 ≈ 0.95 秒 ≈ 23 帧**（24 fps），再加 `AspirationDelay=200ms`（5 帧）。

以前我们只停 **3 帧**（0.125 秒）—— 比真实快约 7 倍。

`core/stage.py` 现在按这个算（默认开启，可用 `real_pipetting=False` 关掉）：

```
100µL Fca -> 23 帧;   20µL -> 28 帧     # 体积小反而更慢：公式里低体积速度更低
```

实测帧数变化：

| 协议 | 改前 | 改后 |
|---|---|---|
| 单列转移（100 µL） | 116 | **166** |
| 梯度稀释 | 108 | **278** |
| 整板（48 事件） | 1392 | **2112** |

几何与路径检查全部仍通过（`check_animation` 2112 帧/48 事件 PASS，`check_collisions` 穿越 0）。

**这是第一个"由文件数据直接决定动画节奏"的地方**（此前所有帧数都是我给的常数）。

## 三点十三、取/丢枪头的下探速度也是真的（第五十九轮）

`system.config` 的 `LihaChannelConfiguration` → `ConstantTorque` 里：

```xml
<SpeedDropDiTis>250</SpeedDropDiTis>
<SpeedGetDiTis>125</SpeedGetDiTis>
<ForcePerTip>0.068</ForcePerTip>
```

—— 取枪头 **125 mm/s**、丢枪头 **250 mm/s**（丢比取快一倍，符合直觉：丢不需要精度）。

接进动画后，取枪头的下探不再是我拍的 4 帧，而是按距离/速度算：

```
get_tips 事件帧 34（全程 186 帧）
下探过程 z: 149.7 → 142.0 → 134.3 → 127.1 → 120.7 → 115.6 → 112.2 → 111.0（盒顶-2mm）
                             每帧约 7mm ≈ 125mm/s @24fps ✓
```

### 顺带：`MaxSpeed` 没能映射到轴 —— **第 84 轮已推翻**

`system.config` 里有 20 个 `MaxSpeed`（90 / 156 / 180 / 200 mm/s）和 `MaxAcceleration`，
它们所在的块里没有轴名 —— 但**轴名在子元素里**：
`<Configuration IdSuffix="MODULE:0/FUNCTION:1">` 下的
`<TeMotionDriveConfiguration><IdSuffix>LIHA:1/DRIVE:X</IdSuffix>`。
29 条 `TeMotionDriveConfiguration` **全部**带这个子元素，所以轴映射是**可证的**，
当年的结论是只看了 `Configuration` 的 `IdSuffix` 属性。

第 84 轮据此把 `core/stage.py` 的横移/升降换成了真机梯形速度曲线
（`MOTION_DRIVE` 表 + `trap_samples()`；证据 `out/_scratch/tecan_motion_axes.txt`）。
**仍然要知道的**：用的是 `<ReducedMovementData>` 里的值（降速/示教模式上限），
不是常规行程速度；硬件包络在 `<ChargeDefinitions><SpeedRange Max>`（见 docs/27）。

## 三点十四、工作区必须跟台面走（第六十五轮 · 真 bug）

生成 `.xscr` 时，**工作区不能写死**。第 50 轮我用的是参考脚本里的
`20260129_GUVwxl-Copy 1`，而我们的工作单引用的是 `1080_RGA_MCA96Gripper_FCA` 台面上的耗材
（`QC_96 Well Flat` 等）。

**后果**：拿这个脚本去跑，软件在当前工作区里找不到那些耗材 ——
`SkipWithoutWarning` 会**把整段实验静默跳过**，`StopWithError` 会直接报错停下。

现在默认从装配树推导：

```
工作区 : 取自 wt_full.json -> 1080_RGA_MCA96Gripper_FCA (5508f783)
```

`test_xscr` 也加了断言：脚本里的工作区 GUID 与名字**必须等于装配树记的那个**。

## 三点十五、三件产物的一致性检查（第六十六轮）

第 65 轮那个"脚本绑错工作区"的 bug 说明：**每个产物单独看都对，凑在一起却跑不起来**。
所以加了一个专门的检查器 `tools/check_artifacts.py`：

```powershell
python tools\check_artifacts.py out/demo.gwl out/demo.xscr --deck out/wt_full.json
python tools\check_artifacts.py --auto            # 自动挑最新的一对
```

三项断言：

| # | 检查 | 失败意味着 |
|---|---|---|
| 1 | 工作单里每个耗材名都在装配树里 | 软件会跳过这些条目 |
| 2 | 脚本绑定的工作区 GUID == 装配树的 | 换了台面但脚本没跟着换 |
| 3 | 脚本引用的 .gwl == 你手上这个 | 脚本指向旧文件 |

实测（含故障注入）：

```
正常： 1) 耗材都在台面上 PASS   2) 工作区与台面一致 PASS   3) 脚本引用的 gwl PASS

故意把脚本里的 GUID 改成别的台面：
       2) 工作区与台面一致 FAIL  脚本=4094aecb 台面=5508f783
```

`one_shot --xscr` 现在会在最后打印一行 `一致性: 通过`；`test_tool_clis` 也把
`check_artifacts --auto` 纳入冒烟。

## 三点十六、IR ↔ GWL 语义往返（第六十七轮）

一致性检查再加一项：**把工作单写出去、再读回来，语义必须和原 IR 对得上**。

```
4) IR<->GWL 语义往返           PASS
```

判据：每个吸/排步骤都要按顺序对应一条 `A/D` 记录，且体积一致（`--ir` 给协议 IR 才做）。

故障注入验证：

| 注入 | 结果 |
|---|---|
| 删掉一条记录 | `FAIL  步骤 2 条 vs 记录 1 条` |
| 把 100 µL 改成 999 | `FAIL  aspirate 体积 999 vs 100.0` |

这条能防住"写文件时静默丢步骤/改体积"这一类问题——以前只有 `test_nl` 数条数，
不比对内容。

## 三点十七、96 通道的正确载体是脚本，不是工作单（第八十六轮）

### 证据一：工作单体系不认识 96 头

`Pipetting.Worklist.Engine / Shared / Worklist / Parser` 四个程序集里，
`Mca96` / `Mca384` **各 0 次出现**（唯一的 "96" 是 GUID 片段），而 `TipMask` 规格只到 128（8 通道）。

**结论**：`.gwl` 是给 FCA（8 通道）用的；96 通道动作**不能**用工作单表达。
第 84 轮说的"表达不完整"应改成更准确的说法：**GWL 没有这种表达能力**。

### 证据二：厂商脚本里有完整的 MCA384 直连命令

23 个脚本含 MCA 直连命令（最多 127 处）。语句类型：

```
Mca384GetTipsScriptCommandDataV1        取枪头
Mca384AspirateScriptCommandDataV2       吸液
Mca384DispenseScriptCommandDataV2       排液
Mca384MixScriptCommandDataV2            混匀（工作单也表达不了）
Mca384DropTipsScriptCommandDataV1       丢枪头
Mca384GetHeadAdapter / DropHeadAdapter  换头适配器
```

一条 `Mca384Aspirate` 的字段：`Volume` / `LiquidClassNameBySelection` / `OffsetX,Y` /
`LabwareName` / `DeviceAlias`。

### 关键：96 通道靠"起始吸头 + 适配器网格"

```xml
<WellOffset>0</WellOffset>
<PositionFirstTip><Point><X>0</X><Y>0</Y></Point></PositionFirstTip>
<AdapterPlate><AdapterData>
  <Name>96 MCA96 Tips</Name> <Type>DiTiAdapter</Type>
  <XCount>12</XCount> <YCount>8</YCount>
  <XSpacing>9</XSpacing> <YSpacing>9</YSpacing>
  <UsableTips><UsableTips>All</UsableTips></UsableTips>
</AdapterData></AdapterPlate>
```

**不用逐孔列出**，只给"第一个吸头在 12x8 网格的位置" + 哪些吸头可用。

### 架构结论

| 协议特征 | 载体 | 现状 |
|---|---|---|
| <=8 通道 | `.gwl`（LoadWorklist） | 已通，与软件产物逐行一致 |
| >8 通道 / 混匀 / 换头 | `.xscr` 的 `Mca384*` 语句 | 待实现（字段已摸清） |

## 三点十八、默认就用软件机位（第九十五轮）

以前只有 `one_shot --xscr` 才会把 `.xscr` 里的相机写进场景；普通动画是**自动取景**（我猜的角度）。

现在 `nl2anim.build_scene()` 默认读
`tests/fixtures/refs/vendor_script_loadworklist.xscr` 的 `CameraView`：

```json
"meta": {"camera": {"pos": [989.5, 303.25, 2745.48],
                    "target": [989.5, 303.25, 1745.48],
                    "up": [0, 1, 0],
                    "source": "vendor_script_loadworklist.xscr"}}
```

不过这块 `.xscr` 时可以传 `software_camera=False`。

效果：**打开浏览器看到的就是软件里那个俯视机位**，配上第 93 轮接进来的材质色
（黄枪头盒 / 绿槽 / 白板 / 灰机身），与软件面板的观感一致。

## 三点十九、手臂颜色也用真值（第九十六轮）

`nl2anim` 里原来有一行**写死**的颜色：

```python
n['color'] = [0.46, 0.50, 0.57] if key == animate else [0.55, 0.57, 0.60]
```

它把手臂各部件自己的材质色盖掉了。而 `Mca96.x3d` 里本来就有：

```
0.9 0.9 0.9                  （亮灰，44/51 个部件）
0.2 0.2 0.2                  （深色，6 个）
0.571765 0.617648 0.674118   （蓝灰，1 个）
```

改成**保留真色**，只把非活动臂整体乘 0.72 压暗一档（既真实，又能看出哪条臂在动）。

实测 `scene_armcol.json`：1879 个手臂节点，liha 有 `0.90/0.69/0.39/0.21` 四档，
cga 有 `0.65/0.50` —— 层次比原来两档灰色丰富。

## 三点二十、设备脚本的层级断言（第九十九轮）

生成的语句必须挂在 `Commands/ScriptGroup/Objects` 下——挂错层级软件不认，但 XML 仍然"合法"，
这类错误很难靠肉眼发现。自检里加了第 9 项：

```
语句层级正确                 PASS  Objects < ScriptGroup < Commands
```

现在的 9 项自检：

```
XML 可解析 / 语句数 / 序列与 IR 一致 / 已移除 LoadWorklist / 顺序：先取枪头 /
块数闭合完整 / 结构与原型一致 / 语句层级正确 / AvailableID 有来源
```

## 四、还没做的（下一步）

- **生成 `.xscr`**：结构已经清楚，缺的是把参数写成模板并验证能被软件打开。
  风险点：`Commands` 里各语句的必填项、以及脚本与工作区 GUID 的绑定关系。
- 相机：只对"参考截图那个脚本"确认过；要完全一致还需确认软件用的是脚本里存的相机
  而不是它自己的运行时视角（可以用同一脚本再截一次屏对比）。

## 五、为什么这条比前三条路都强

前三条（轮廓 IoU、亮度直方图、四角检测）都在**从像素反推参数**，注定不稳；
`.xscr` 是**直接读软件自己的数据**，属于同一类证据链（和 `.xwsp` 读摆位、`.xmsh` 读网格一样）。
