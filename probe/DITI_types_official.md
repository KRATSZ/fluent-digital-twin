# 官方 DiTi 类型清单（从 FluentControl GUI 的 Get Tips 下拉框读出）

内部标识格式：`TOOLTYPE:LiHa.TecanDiTi/TOOLNAME:<名称>`
来源：`NewScript-9` 的 `Load Worklist` → Additional commands → Get Tips → DiTi Types 下拉框

## FCA（8 通道固定枪头）

| 名称 |
|---|
| FCA, 10ul |
| FCA, 10ul Filtered |
| FCA, 10ul Filtered Nested |
| FCA, 10ul Filtered SBS |
| FCA, 10ul Nested |
| FCA, 10ul SBS |
| FCA 1000µl |
| FCA, 1000ul |
| FCA, 1000ul Clear |
| FCA, 1000ul Filtered |
| FCA, 1000ul Filtered Clear |
| FCA, 1000ul Filtered SBS |
| FCA, 1000ul Filtered Wide Bore |
| FCA, 1000ul Filtered Wide Bore SBS |
| FCA, 1000ul SBS |
| FCA,200µl |
| FCA, 200ul |
| FCA, 200ul Box_SIAT |
| FCA, 200ul Clear |
| FCA, 200ul Filtered |
| FCA, 200ul Filtered Clear |
| FCA, 200ul Filtered SBS |
| FCA, 200ul SBS |
| FCA, 200µl |
| FCA, 350ul Nested |
| FCA,50µl |
| FCA, 50ul |
| FCA, 50ul Box_SIAT |
| FCA, 50ul Clear |
| FCA, 50ul Filtered |
| FCA, 50ul Filtered Clear |
| FCA, 50ul Filtered SBS |
| FCA, 50ul SBS |
| FCA, 5000ul Filtered SBS |
| FCA, 5000ul SBS |
| FCA, 50ul Filtered Short |
| FCA, Transfer Tool |
| Dynamic DiTi |

## 与我们耗材目录的对照

`core/labware.py` 的 `CATALOG` 里目前用了两个枪头盒类型：

| 我们的名字 | 官方是否存在 | 结论 |
|---|---|---|
| `FCA, 1000ul` | ✅ 存在（第 8 项） | 名字完全一致 |
| `FCA, 200ul Filtered` | ✅ 存在（第 21 项） | 名字完全一致 |

**结论：我们的枪头类型命名和软件内部名对得上。**

## 注意

- 名称大小写和空格是敏感的：`FCA 1000µl`（空格+µ）和 `FCA, 1000ul`（逗号+u）**是两个不同条目**
- 选完 DiTi 类型后，软件会拿它去工作台上找对应盒子，找不到就报：
  `Get DiTis: ''TOOLNAME:FCA, 10ul SBS'' not found on the workspace.`
  —— 这说明 **DiTi 类型必须和台面上真实摆放的枪头盒匹配**
