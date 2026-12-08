# MCP / HTTP 服务的场景工具已接回新管线（第二十七轮）

## 一、问题：产品入口还在用旧播放器

`servers/fluent-mcp/` 下的三个入口（`mcp_server.py`、`server.py`、`demo.py`）都调用
`core/scene.py` 的 `build()`，而那是**早期的动画实现**：

- 只有一条臂、整体平移（`TRAVEL_H` 常数、没有"立柱不动只升降"的两级运动）
- 目标点只取 `wells[0]`（多孔一步只画第一个孔）
- 没有液面，没有 `moves`（搬板）
- 素材路径指向 `assets/meshes_bin`、`assets/meshes_lod` —— **这两个目录已按用户要求删除**
  （所以这条路在真机上其实是坏的）

也就是说：直接调用 MCP 工具得到的动画，比 `tools/nl2anim.py` 那条验证过的链要差，甚至跑不起来。

## 二、修法：加一个 IR 入口，MCP 直接导过去

新增 `tools/protocol2anim.py`：**吃协议 JSON**（不是一句话），内部就是那条已验证的链

```
IR(JSON) → core/nl.bind → core/stage.build → 时间轴 + tools/scene_from_tree → 场景
```

`mcp_server.tool_preview()` 现在把协议写成临时 IR、调这个脚本，并返回：

```json
{"ok": true, "frames": 51, "events": 3, "moves": 0, "arm": "liha",
 "scene_path": "…\\out\\scene_mcp.json", "timeline_path": "…\\out\\timeline_mcp.json",
 "viewer_url": "http://127.0.0.1:8791/web/viewer.html?scene=../out/scene_mcp.json&timeline=../out/timeline_mcp.json"}
```

实测（`tools/test_mcp_preview.py`）：

```
ok        : True
frames    : 51  events: 3  arm: liha
timeline  : frames=51 events=3 moves=0 (keys ok=True)
scene     : nodes=1975 meshes=1907
verdict   : PASS
```

浏览器里打开同一个 URL，HUD 显示 `时间轴: 51 帧 @ 24 fps · 3 个事件`（`out/mcp_scene.png`）。

## 三、顺带

- `protocol2anim.py` 的三臂 X 默认取 `0 / 900 / 1500`，只是**为了让三条臂不重叠**；
  真实落位仍是未定标项（`docs/15`），命令行可覆盖。
- `core/scene.py` 保留（`server.py`/`demo.py` 还在用），但它的动画不再是唯一来源；
  下一步应该把这两个入口也切到 `protocol2anim`，然后把 `core/scene.py` 里的动画部分退役。

## 四、回归

```
python tools\run_all.py           19/19 通过
  └ 新增：MCP 场景工具（新管线）
python tools\test_mcp_preview.py  PASS（ok / 帧数 / 两个产物文件 / timeline 三个键）
```

判据里特意检查 `moves` 键是否存在 —— 旧格式没有这个键，能直接区分新旧管线。
