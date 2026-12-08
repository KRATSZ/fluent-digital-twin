# 第三方资产声明（NOTICE）

本目录 tests/fixtures/vendor_refs/ 下的文件来自开源项目：

| 项 | 值 |
|---|---|
| 项目 | leylabmpi/pyTecanFluent |
| 地址 | https://github.com/leylabmpi/pyTecanFluent |
| 许可 | MIT |
| 固定 commit | 2760b798b1e1666334835dc20600d6d395e1da6f（2024-04-18T15:13:02Z） |
| 提交信息 | added info message about the size of the parsed table |
| 拉取方式 | python tools/fetch_vendor_refs.py（幂等，可复跑） |
| 逐文件 sha256 | 见同目录 MANIFEST.json |

## 用途

1. database/*.json：上游的台面目标位（target_position.json）、耗材
   （labware.json）、液体类别（liquid_class.json）、吸头（tip_type.json）表。
   本项目的映射层以 target_position.json 的巢位名为锚点接本机台面名。
2. samples/*.gwl：上游测试用工作单，属 legacy 方言（10 字段、行尾双分号、
   孔位纯数字、耗材类型留空），与本项目默认的 11 字段方言不同；
   basic_96well_win.gwl 是 CRLF 换行。它们是 tools/test_gwl_vendor_dialect.py
   的逐字段回归夹具。
3. source/Dilute.py、source/Pool.py：只作语义参考（梯度稀释 / pooling 的
   孔位偏移与不等体积规则），不参与运行；本项目按自己的 IR 重写，
   见 templates/nl_library.json 的 pool_well_offset / dilute_series_offset。
4. LICENSE.txt：上游 MIT 许可原文。

## MIT 许可要点

上游版权归原作者所有。允许使用、复制、修改、合并、发布、再许可与销售，
条件是保留版权声明与许可声明。上游软件按「现状」提供，不含任何担保。
原文见同目录 LICENSE.txt。

本项目为 MIT 兼容使用：仅取数据表、测试样本与语义思路，未整体复制上游代码；
若后续复制其代码片段，须在本项目 LICENSE 中保留上游版权行。
