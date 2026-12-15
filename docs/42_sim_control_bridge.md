# 42 · 一句中文操作 FluentControl（桥接层）

> 这是**需要本机安装 FluentControl** 的一层执行桥接。它把仓库的自然语言 → 工作单能力，接到
> FluentControl 里已经建好的“Load Worklist + Execute Worklist”载体方法上，执行并回读审计。
> 台面几何、DLL、方法模板、工作区文件都不随仓库分发；用户在自己的 FluentControl 里准备。

## 当前验证状态

- 已在一台 Windows 开发机的 **FluentControl 3.7.12 仿真模式**里验证：
  同一 CLI 连续执行了 10 µL、25 µL、100 µL 的槽→深孔板转移，以及 50 µL 的反向转移；
  每次都到达 `RunModeRunFinished` 并回到 `EditMode`，审计里出现 `LoadWorklist`。
- 还验证了：仿真软件未启动时自动拉起、非法自然语言被拒、`--mode real` 在界面仍是
  Simulated 时被挡在 mode 门禁，未点击 Run。
- **真机尚未验收。** 当前开发环境没有连接物理仪器。真机接入步骤见
  [43_real_instrument_onboarding.md](43_real_instrument_onboarding.md)。

## 它做什么

```text
中文指令
  → 现有 NL 工作单生成器（受控句式）
  → 工作单 RackType 归一化到目标工作台的真实型号名
  → 从载体方法的脚本里自动发现 WorklistPath / 工作区并做一致性检查
  → FluentControl API + UI 驱动：准备、处理恢复点提示、运行、监控
  → 回读 AuditTrail，回到 EditMode，留下本次证据
```

入口：

```powershell
python tools\fluent_run.py "从 YOUR_SOURCE[001] 取 25 µL 到 YOUR_DEST[001] 的 A1，1 通道" --profile my_fluent
```

`--dry-run` 只生成并校验工作单；`--json` 向 stdout 输出一个结果 JSON；`--mode real` 切换真机；
`--list-profiles` 列出可用台面 profile。完整参数见 `python tools\fluent_run.py --help`。

## 首次配置

`tools/fluent_bridge/profiles.local.json` 是每台机器自己的配置（已在 `.gitignore` 里）。
先从示例复制：

```powershell
copy tools\fluent_bridge\profiles.example.json tools\fluent_bridge\profiles.local.json
```

然后填写：

```json
{
  "default": "my_fluent",
  "profiles": {
    "my_fluent": {
      "description": "my FluentControl host",
      "deck": "out/my_worktable.json",
      "method": "MY_CARRIER_METHOD",
      "mode": "sim",
      "smoke_tests": [
        {
          "name": "water_10ul",
          "text": "从 MY_SOURCE[001] 取 10 µL 到 MY_DEST[001] 的 A1，1 通道",
          "volume_ul": 10.0,
          "source": "MY_SOURCE[001]",
          "dest": "MY_DEST[001]"
        }
      ]
    }
  }
}
```

- `deck`：用本仓库的台面解析工具从**同一个工作区**导出的 JSON，且要带 `meta.workspace_name`。
- `method`：FluentControl 里已经存在的载体方法名。脚本里必须有
  `Load Worklist` 和 `Execute Worklist`，并使用数字孔位方言
  （`UseLegacyGwlFileFormat=True`）；否则 `--dry-run` 之前就会报错。
- `smoke_tests`：可选的仿真自检配方，供 `tools/test_fluent_bridge_live.py` 使用。
- 载体方法怎么建见 [03_template_method_setup.md](03_template_method_setup.md)；
  真机配置细节见 [43_real_instrument_onboarding.md](43_real_instrument_onboarding.md)。

当前没有配置时，`python tools\fluent_run.py --list-profiles` 会提示复制示例文件；
离线自检会跳过需要本机数据的部分并正常退出。

## 运行与证据

```powershell
# 仿真：软件未打开时会自动拉起，结束后回到 EditMode
python tools\fluent_run.py "..." --profile my_fluent --mode sim

# 只预览工作单，不动软件
python tools\fluent_run.py "..." --profile my_fluent --dry-run

# 真机：要求 FluentControl 已启动、已连接仪器、已切到 real 模式
python tools\fluent_run.py "..." --profile my_fluent --mode real
```

每次运行在 `out/fluent_bridge/<时间戳>/` 留下 `request.json`、`result.json`、`evidence.json`、
工作单预览和启动/驱动日志。`evidence.json` 里的 `states`、`audit_new_lines` 用来确认：
运行是否到 `RunModeRunFinished`、是否回到 `EditMode`、审计是否真的执行了 `LoadWorklist`。

`--mode real` 不会自动启动软件。界面仍是 `Simulated` 时，驱动会在 `stage=mode` 失败并留下证据，
不点击 Run。**真机第一次运行前请按 43 号文档确认物理台面、液体和枪头。**

## 自检

```powershell
python tools\test_fluent_bridge.py        # 离线；需要先用 profiles.local.json 配置
python tools\test_fluent_bridge_live.py   # 仿真 live；按 profile 里的 smoke_tests 顺序跑
```

两者在没有本机配置时会打印 SKIP 并以 0 退出。live 测试只使用 `--mode sim`；只有在前面的仿真
smoke test 全部通过后，才追加一次 `--mode real` 保护测试，确认 Simulated 界面下不会误跑。

## 已知边界

- 只在 FluentControl 3.7.12 的默认英文界面/默认安装路径上验证过。其他版本、语言包或安装位置
  可能需要调整 `tools/fluent_bridge/*.ps1` 里的窗口元素名和安装路径。
- 当前已验证的载体是单通道（`SelectedTips` 只选一个通道）。多通道、MCA96、夹爪搬运等
  需要新建对应载体方法并重新做仿真和真机验证。
- 驱动会处理恢复点对话框的 `Keep Previous`；这会保留其他方法已有的恢复点。
- 真机模式下的速度、液面、浸入深度、废液位和枪头型号需要按实际仪器配置确认；
  仿真里的 `Insufficient liquid available to maintain submerge depth` 警告不代表真机也能执行。
