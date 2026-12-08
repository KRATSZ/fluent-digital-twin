# 浏览器端回归：给白的页面加断言（第三十三轮）

## 一、为什么需要

`web/viewer.html` 是用户最终看到的东西，却一直**没有任何自动化测试**：

- 第 13 轮改多臂分组后，页面白屏（节点数显示 `—`），靠我截图才看出来
- 第 22 轮改加载器（并发池）时同样只能靠肉眼确认

截图能证明"那一刻看起来对"，但不能证明"每次都对"。这轮把它变成可断言的数字。

## 二、做法：`?selftest=1` 钩子 + 无头 Edge 读 DOM

查看器在 `main()` 末尾（时间轴也加载完之后）把状态写成一段 JSON，塞进隐藏的 `<pre id="selftest">`：

```json
{"ok": true, "nodes": 1975, "tris": 247063, "meshes": 1907, "meshErrors": 0,
 "arms": ["mca96","liha","cga"], "armsSplit": ["mca96","cga"], "fingers": 1,
 "frames": 68, "events": 3, "moves": 0, "animated": "liha",
 "box": [[...],[...]]}
```

`tools/test_viewer.py` 起本地服务 → `msedge --headless --dump-dom` → 从 DOM 里正则抠出这段 JSON → 断言。

**不需要 Selenium**，也不需要浏览器自动化框架：`--dump-dom` 已经把渲染后的 DOM 打出来了。

## 三、断言内容（3 个场景）

| 场景 | 断言 |
|---|---|
| 台面 + 三臂 + 时间轴 | `ok`、`meshErrors==0`、`nodes>0`、`tris>0`、`arms==3`、`frames>0`、包围盒非空 |
| 纯台面（无时间轴） | 同上，但 `arms==0`、`frames==0` |
| 带 `focus=cga:head` | 与第一条相同（确认相机聚焦分支不破坏加载） |

实测：

```
case             verdict detail
三臂场景          PASS   nodes=1975 tris=247063 arms=3 split=['mca96','cga'] frames=68 moves=0
纯台面场景        PASS   nodes=96 tris=88946 arms=0 split=[] frames=0 moves=0
带 focus 参数     PASS   nodes=1975 tris=247063 arms=3 split=['mca96','cga'] frames=68 moves=0
```

顺带确认了一个之前的推断：**`armsSplit` 只有 `mca96` 和 `cga`** —— LiHa 的 1476 个 part
全在 `X_AXIS` 一层，所以它没有"立柱/吸头架"分层，这与 `docs/15` 的记录一致。

## 四、它确实能抓到故障（验证过）

把场景 URL 改成不存在的文件：

```
scene=../out/__nope__.json  -> selftest 无（应判 FAIL）
scene=../out/scene_nl.json  -> selftest 有
```

页面加载失败时 `main()` 抛异常、钩子不执行 → 测试拿不到摘要 → 判 FAIL。**这正是白屏那一类故障。**

## 五、它抓不到什么（要说清）

| 抓不到 | 原因 |
|---|---|
| 观感是否"和软件一样" | 只断言场景图，不断言像素 |
| 颜色/光照是否正确 | 同上（`tools/color_parity.py` 管色调，但它也不是判据，见 `docs/16`） |
| 交互是否顺手（拖拽/缩放手感） | 无头环境不模拟鼠标 |
| 动画是否"看着顺" | 只断言帧数/事件数，不断言缓动曲线 |

所以它是**防退化**的网，不是"验收一模一样"的尺子。

## 六、接入

已并入 `tools/run_all.py`（第 22 项），耗时约 13.6s：

```
浏览器端（无头 Edge 断言）   OK   13.6s
总计 22/22 通过（66s）
```

单独跑：

```powershell
python tools\test_viewer.py
```
