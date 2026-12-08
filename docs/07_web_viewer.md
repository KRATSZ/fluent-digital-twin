# 浏览器 3D 查看器（P5 骨架）

**目的**：把「用自然语言描述实验 → 浏览器里看到和软件一模一样的 3D」这条链的**后半段先打通**：
场景已经是软件数据，现在要在真浏览器里跑 WebGL，而不是只看我生成的 PNG。

---

## 一、怎么跑

```powershell
cd D:\RE\fluentai-ot
python tools\serve_web.py
# 浏览器会自动打开：
# http://127.0.0.1:8791/web/viewer.html?scene=../out/scene_deck_arm.json
```

- 换场景：`...?scene=../out/scene_deck.json`（只要台面）/ `../out/scene_gv.json`（另一份真实工作区）
- 换时间轴：`...&timeline=../out/timeline.json`（还没生成，见 §四）
- 纯静态，无框架、无 npm；`web/vendor/` 里是 three.js（r150+ module 版）+ OrbitControls

## 二、当前实测（本机，2026-10-31）

| 项 | 值 |
|---|---|
| 场景 | `out/scene_deck_arm.json` = 工作区 `1080_RGA_MCA96Gripper_FCA` 的台面 + MCA96 手臂 |
| 节点 / 三角面 | **147 / 234,969**（浏览器 HUD 实时显示） |
| 数据来源 | 网格：`assets/meshes/*.bin`（`.xmsh` 解码，317/317 与独立解码器误差 0）；摆位：`out/wt_full.json`（`.xwsp/.xcmp/.xsit/.xcon` 累乘，独立复算偏差 5.7e-14 mm）；手臂：`meta\Mca96\Mca96.x3d`（DEF/USE 全展开，51 part / 146,043 面） |
| 坐标 | 毫米，**Z 向上**（相机 `up=(0,0,1)`，这一点踩过：three.js 默认 Y-up，不设就整台机器躺着） |
| 验证 | 无头 Edge 截图 `out/web_shot_final.png`（`--headless=new --enable-unsafe-swiftshader`），HUD 计数与 Python 侧一致；`HTTP 200`：viewer.html 8,491B / scene 53KB / 一个 mesh 479KB / three.module.js 1.27MB |

## 三、看图时**隐藏**了三个节点（坐标一个没改）

场景 JSON 里 `meta.hidden_for_view` 明写：

| 节点 | 原因 |
|---|---|
| `Front Wall 1080[001]` | 960×21×510 的实心前挡板，正对相机挡住整个台面 |
| `Production Cart 1080[001]` | 运输车，位于台面下方 z −193…−991 mm |
| `Plexiglas Pane[001]` | **数据异常**：占据 x 2055…2478 mm，而机架右边界是 2131 mm —— 它探出机器 347 mm |

Plexiglas 这条要你确认（见 §五）。隐藏只发生在**看图**这一层：`out/wt_full.json` 里它仍在原位。

## 四、时间轴接口已经留好（等 P3/P4）

查看器读 `timeline.json`（URL 用 `&timeline=`），期望结构：

```json
{ "fps": 24,
  "frames": [ {"ax": 0.0, "y": 0.0, "z": 0.0, "op": "aspirate", "label": "Plate[001] A1"} ],
  "events": [ {"frame": 12, "op": "aspirate", "labware": "Plate[001]", "wells": ["A1"]} ] }
```

`ax/y/z` 是手臂相对静姿态的刚性偏移（毫米）。**这一层现在还是空的**，因为缺手臂沿 X 的落位 `X0`（见 `docs/05_roadmap_full_machine.md` §6.3）——
其它两个自由度已经能算：Y（深度）来自孔位坐标，Z（高度）来自台面 + 液面深度模型。

## 五、需要你确认的两件事

1. **Plexiglas Pane 摆在右墙外侧**（x 2055…2478 mm，超出机架 2131）：是数据里就放错了，还是那本来就是一扇外挂的挡板？
2. **手臂 X 落位 X0**：跑一条 `Get DiTis` 的仿真截一帧，或直接说“手臂停在哪个槽位上方”。

这两条一给，P3（手臂装配）和 P4（时间轴）就能一起收尾。

## 六、复现命令

```powershell
# 1) 场景（台面 + 手臂）
python tools\scene_from_tree.py out\wt_full.json out\scene_deck.json --hide "Front Wall,Production Cart,Plexiglas"
python tools\x3d_quick.py "...\meta\Mca96\Mca96.x3d" --out out\sc_arm_yup.json --axis yup

# 2) 起服务 + 截图验证（无头 Edge）
python tools\serve_web.py 8791 --no-open
& "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" --headless=new --disable-gpu `
  --enable-unsafe-swiftshader --window-size=1600,950 --virtual-time-budget=15000 `
  --screenshot="D:\RE\fluentai-ot\out\web_shot_final.png" `
  "http://127.0.0.1:8791/web/viewer.html?scene=../out/scene_deck_arm.json"
```
