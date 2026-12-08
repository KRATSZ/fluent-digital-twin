# 入口统一：server / demo 也走新管线，旧动画退役（第二十八轮）

## 一、上一轮遗留

`mcp_server.py` 已改，但 `server.py`（HTTP 服务）和 `demo.py` 仍在调 `core/scene.build` ——
那条路依赖**已删除**的 `assets/meshes_bin` / `assets/meshes_lod`，真机上跑不起来。

## 二、这轮做的

### 1. 抽出唯一入口 `core/pipeline.py`

```
IR -> core/stage.bind -> core/stage.build -> 时间轴 + tools/scene_from_tree -> 场景 JSON
```

```python
from core import pipeline
tl, scene_path = pipeline.run(protocol, out_dir, tree=None, tag="anim", **kw)
```

`kw` 透传 `arm / x0 / liha_x / cga_x / clearance / dip`。
**为什么值得单独做一个模块**：之前三个入口各写一遍，结果只有 `tools/nl2anim.py` 那条在更新，
另外两条悄悄烂掉、没人发现。现在只有一个实现。

### 2. `server.py` 换成调用它

```python
STATE["scene"], STATE["scene_path"] = _run_pipeline(protocol)   # 时间轴 + 场景文件路径
```

`STATE` 新增 `scene_path` 键；`refresh()` 额外把时间轴写成 `timeline.json`。

### 3. `demo.py` 换成调用它

失败时打印原因并返回 1，不再静默产出空场景。

### 4. `core/scene.py` 标记退役

文件头加了明确的退役说明（**保留文件只为兼容旧导入语句，不要再往里加逻辑**），
并顺手改掉一句**已经过期且有害**的话：

> 原文：「关于台面布局：**当前是示意性的规则网格**」
> 改成：「[修订] 这段描述对应最初那版示意网格，已被推翻。真实摆位从 `.xwsp/.xcmp/.xsit/.xcon`
> 算出，渲染走 `tools/scene_from_tree.py`；本模块的示意网格不再是任何产物的来源。」

这句话正是当初被判「真几何 + 假台面 = 看着就是假的」的根源，留着会让后来人以为台面还是编的。

## 三、回归

`tools/test_mcp_preview.py` 里增加了 HTTP 服务这一段：

```
ok        : True
frames    : 51  events: 3  arm: liha
timeline  : frames=51 events=3 moves=0 (keys ok=True)
scene     : nodes=1975 meshes=1907
server    : ok=True frames=51 scene=scene_srv.json
verdict   : PASS
```

```
python tools\run_all.py   19/19 通过
```

判据仍是「有没有 `moves` 键」——旧格式没有，能立刻区分新旧管线。

## 四、还剩

`server.py` 的 HTTP 路由里仍把 `/scene` 当作"场景"返回，现在返回的是**时间轴**。
浏览器端要用：

```
http://127.0.0.1:PORT/web/viewer.html?scene=../out/scene_srv.json&timeline=../out/timeline_srv.json
```

要不要新增 `/scene3d` 路由、让 `/scene` 继续返回时间轴（语义已变但兼容）——这一步留到真正使用
这个 HTTP 服务的场景再定，避免现在猜需求。
