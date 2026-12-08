# 快速上手

## 环境要求

- Windows（项目依赖 FluentControl 的几何资产，提取只需一次）
- Python 3.9+，需要 `numpy`、`lxml`
- 浏览器（Chrome / Edge 都行，要支持 WebGL）

---

## 一、装

```powershell
cd D:\RE\fluentai-ot
.\install.ps1 -CheckOnly      # 先检查，不启动
.\install.ps1                 # 装依赖 + 起服务
```

`-CheckOnly` 会检查 Python、依赖、网格资产、跑一遍自测。全 OK 再正式启动。

其它开关：

| 开关 | 作用 |
|---|---|
| `-SkipDeps` | 不检查/安装依赖（离线环境） |
| `-NoBrowser` | 不自动开浏览器 |
| `-Port 9000` | 换端口 |

---

## 二、看

```powershell
cd servers\fluent-mcp
python demo.py --serve
```

会走完 spec → IR → 校验 → 场景 → 浏览器打开。

或者只要服务：

```powershell
python server.py
```

浏览器打开 `http://127.0.0.1:8787/`。

### 界面怎么用

| 操作 | 效果 |
|---|---|
| 左键拖 | 转视角 |
| 滚轮 | 缩放 |
| 右键拖 | 平移 |
| 空格 | 播放 / 暂停 |
| ← → | 上一帧 / 下一帧 |
| 点耗材 | 看标签、类型、孔数、单孔上限，并高亮你点的那个孔 |
| 点事件列表 | 跳到那一帧 |
| 拖底部滑条 | 逐帧查看 |

液面会跟着体积变：吸液变矮，排液变高。

---

## 三、写自己的协议

### 方式 A：改 spec 文件

抄一份内置例子当模板：

```powershell
python demo.py --list
```

然后写 `my.json`：

```json
{
  "name": "my protocol",
  "labware": [
    {"label": "Tips", "type": "FCA, 1000ul", "slot": 1},
    {"label": "Src",  "type": "96 Deep Well 2ml", "slot": 2},
    {"label": "Dst",  "type": "96 Well Flat", "slot": 3}
  ],
  "tip_box": "Tips",
  "initial_volume_ul": {"Src": 1500},
  "operations": [
    {"op": "transfer", "from": "Src", "to": "Dst",
     "wells": "A1:H1", "volume_ul": 100, "channels": 8}
  ]
}
```

```powershell
python demo.py --spec my.json
```

### 方式 B：接 AI 客户端

在 Claude Code / Cursor / Codex 的 MCP 配置里加：

```json
{
  "mcpServers": {
    "labscriptai-fluent": {
      "command": "python",
      "args": ["D:\\RE\\fluentai-ot\\servers\\fluent-mcp\\mcp_server.py"]
    }
  }
}
```

把 `skills/fluent-protocol/SKILL.md` 放进客户端的 skills 目录。

之后直接说人话：

> 帮我做一个 4 级梯度稀释，从 Stock 到 Assay，8 通道，每步 100 微升

---

## 四、导出进软件

```powershell
python demo.py --spec my.json     # 会顺手导出 .gwl 到 out/
```

`.gwl` **不能单独执行**。软件里需要：

1. 建脚本，放 `Load Worklist` 命令指向它
2. 放 `Execute Worklist` 命令
3. 配好 DiTi 类型
4. 仿真模式跑

完整步骤（含每一步的默认值和报错对照）见
[03_template_method_setup.md](03_template_method_setup.md)。

> ⚠️ 生成的 `.gwl` 字段格式已与 FluentControl 官方序列化器对齐，
> 但**尚未在软件里实际导入运行验证过**。第一次用请先跑仿真。

---

## 五、常见问题

**页面全黑 / 没有 3D**
浏览器没拿到 WebGL 上下文。换 Chrome，或确认没禁用硬件加速。

**`网格 x/y` 加载异常**
网格文件缺失。跑 `python tools/export_arm_split.py` 重新生成机械臂，
或检查 `assets/meshes_bin/` 是否完整。

**校验报 `undeclared_source`**
`initial_volume_ul` 里没声明源板液量。这是警告不是错误，
但不声明就查不出「会不会吸空」。

**校验报 `overflow`**
目标孔放不下。96 孔平底板单孔上限 300 µl，深孔板 1800 µl。

**机械臂挡住视线**
加 `?hidecol=1` 隐藏立柱，或用 `?col=1` / 默认半透明。

**动画太快/太慢**
底部有速度选择器（0.25× ~ 2×）。

---

## 六、跑测试

```powershell
cd D:\RE\fluentai-ot
python tools\ci.py
```

跑完所有单元测试、MCP 自测、内置例子、产物生成、文档完整性检查。
退出码 0 = 全过。

单项测试：

```powershell
cd servers\fluent-mcp
python tests\test_core.py           # IR + 硬校验
python tests\test_worklist.py       # GWL 读写
python tests\test_expand.py         # 高阶操作展开
python tests\test_shared_source.py  # 共用源孔
python mcp_server.py --selftest     # MCP 全链路
```
