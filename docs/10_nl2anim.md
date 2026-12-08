# 一条命令：一句话 → .gwl → 浏览器里的动画

**这是用户两个需求的合流点**：语言→执行过程（`core/nl.py`）+ 执行过程→动画（`core/stage.py`），
用一条命令串起来，并且每一步都能对账。

```powershell
python tools\nl2anim.py "从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道，每次换枪头"

python tools\serve_web.py
# http://127.0.0.1:8791/web/viewer.html?scene=../out/scene_nl.json&timeline=../out/timeline_nl.json
```

## 五步输出（真实跑的一次）

```
1) 语言   从 QC_96 Well Flat 取 100 µL 到 QC_96 Well Flat_2 的 A1:H1，8 通道，每次换枪头
   ops=1  volume=100.0 µL  channels=8  wells=A1:H1  change_tips=True
2) 绑定 + 展开
   labware=4  tip_box='QC_MCA96 1000ul SBS'  waste='QC_FCA Thru Deck Waste Chute'
   steps=4   validate: ok=True errors=0 warnings=2
3) 写 .gwl 并回读
   out\nl_anim.gwl  18 行
   round-trip: {'aspirate': 8, 'dispense': 8, 'drop_tips': 1}
   GWL 里取枪头是隐含的（首个 A 记录的 tipmask=255），所以回读没有 get_tips 记录
   round-trip 语义: OK (aspirate 8/8, dispense 8/8)
4) 轨迹
   anchor=[-9.0, 85.26, -66.1]（HEAD 7 个 part）
   frames=272 events=16 越界=0
5) 场景
   nodes=147 meshes=79 -> out\scene_nl.json
```

浏览器里第 84 帧（`out/nl_anim_f84.png`）状态栏显示 `#84 · aspirate QC_96 Well Flat E1` ——
事件名一路从句子传到画面上。

## 这一轮补的两处（都是真 bug / 真误解）

1. **枪头盒选错了**：`is_tip()` 允许名字含 `diti`，于是选中了 `FCA DiTi Nest[005]`（那是载架巢，不是枪头盒）。
   加了排除表（`nest/segment/runner/plate/hotel/trough/chute/stack/waste/adapter`）后回到 `QC_MCA96 1000ul SBS`。
2. **"回读步数不一致"是我的判据错**：`.gwl` 是**逐孔记录**，8 孔就是 8 条 `A`；
   而且 Tecan 的 GWL **不写取枪头记录**——取枪头由首个 `A` 记录的 `tipmask` 隐含（实测 `255`）。
   所以正确的对账口径是"aspirate 记录数 == 孔数、dispense 记录数 == 孔数、drop 1 条"，
   现在这条判据打印 **OK (8/8, 8/8)**。

## 两条 warning 的真实含义（不是错误）

| warning | 含义 |
|---|---|
| `undeclared_source` | 协议 `meta.initial_volume_ul` 里没写源板初始液量 → 无法检查"会不会吸空"。给自然语言加一句"源板每孔 1500 µL"就能消掉 |
| `unused_labware` | 台面上摆了废液槽但本协议没用它（枪头是丢回枪头盒，`expand.py` 的 `TipState.drop()` 行为） |

## 与"和软件一模一样"的关系

| 已经一致 | 还差 |
|---|---|
| 台面/耗材摆位（`.xwsp/.xcmp/.xsit/.xcon`，独立复算 5.7e-14 mm） | 手臂静姿态落位 X0（只影响静姿态，不影响轨迹） |
| 几何（317 个 xmsh、11 个 x3d 模块，与独立解码器误差 0） | 手臂二级运动（立柱沿 X + 吸头架沿 Z） |
| 轨迹（目标点由真实孔位算出，0 越界） | 液面高度（现在是常数 `--dip 15`） |
| 事件（句子 → IR → GWL → 帧事件，名字可追溯） | 取枪头在动画里还没画出来（GWL 里是隐含的） |

## 复现

```powershell
cd D:\RE\fluentai-ot
python tools\nl2anim.py "<一句话>" [--deck out\wt_full.json] [--clearance 60] [--dip 15]
python tools\serve_web.py
```
