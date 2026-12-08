# -*- coding: utf-8 -*-
"""本机绝对路径的**唯一出处**。

这个仓库原本把 FluentControl 的安装位置、网格库、元件库、贴图目录、Edge 安装
路径等写成字面量散落在 30 多个文件里 —— 别人 clone 下来必然全线报错。现在全部
收敛到这里：**每个路径 = 一个环境变量 + 一个与原行为完全一致的默认值**。

环境变量一览
------------

======================== ==================================================== ==========================================================
环境变量                  管什么                                                 默认值（与本仓库此前写死的一致）
======================== ==================================================== ==========================================================
``FLUENT_META``           FluentControl 的 ``meta``（x3d 手臂/整机模型）            ``C:\\Program Files (x86)\\Common Files\\Tecan\\Core\\Recent\\Data\\meta``
``FLUENT_CID_META``       老版 ``CID`` 的 ``meta``（同上，另一处安装路径）           ``C:\\ProgramData\\Tecan\\CID\\Core\\Recent\\Data\\meta``
``FLUENT_MESH_DB``        ``Worktable\\Meshes``（.xmsh 原厂网格）                ``<FLUENT_WORKTABLE>\\Meshes``
``FLUENT_WORKTABLE``      ``...\\SystemSpecific\\Worktable``（整棵工作台数据）      ``<FLUENT_VX_DB>\\SystemSpecific\\Worktable``
``FLUENT_COMPONENTS``     ``Worktable\\Components``（.xcmp 耗材定义）             ``<FLUENT_WORKTABLE>\\Components``
``FLUENT_WORKSPACES``     ``Worktable\\Workspaces``（.xwsp 台面摆位）             ``<FLUENT_WORKTABLE>\\Workspaces``
``FLUENT_TEXTURES``       ``Worktable\\Textures``（.xtx 贴图）                   ``<FLUENT_WORKTABLE>\\Textures``
``FLUENT_LIQUIDCLASSES``  ``SystemSpecific\\LiquidClasses``（.xlqc 液体类别）      ``<FLUENT_VX_DB>\\SystemSpecific\\LiquidClasses``
``FLUENT_VX_DB``          ``...\\VisionX\\DataBase``（上面几项的公共父目录）        ``<FLUENT_VX>\\DataBase``
``FLUENT_VX``             ``C:\\ProgramData\\Tecan\\VisionX``                       ``C:\\ProgramData\\Tecan\\VisionX``
``FLUENT_INSTRUMENT_CONFIG`` ``InstrumentConfiguration\\system.config``           ``<FLUENT_VX>\\InstrumentInformation\\InstrumentConfiguration\\system.config``
``FLUENT_AUDITTRAIL``     ``VisionX\\AuditTrail\\Data``（审计归档里的真实工作单）     ``<FLUENT_VX>\\AuditTrail\\Data``
``MSEDGE_PATH``           Playwright / 无头截图用的 ``msedge.exe``                ``MSEDGE_PATH`` → 注册表 → 常见安装位
``MESH_CLEAN_DIR``        开发期临时 OBJ 目录（**没有默认值**，通常不用设）         无 —— 只在显式设置的搜索路径里参与兜底
======================== ==================================================== ==========================================================

``<X>`` 表示"取上一行那个函数的解析结果"，所以只设 ``FLUENT_WORKTABLE`` 一处，
``meshes_db()/components_db()/workspaces_db()/textures_db()`` 会一起跟着走。

仓库内的路径（``repo_root()`` / ``assets_dir()``）按 ``__file__`` 推算，**不写盘符**。

设计约定
--------
* 所有解析函数都接受 ``must_exist=True``（默认）。目录/文件不存在时抛
  :class:`PathConfigError`，消息是**可直接照做的中文提示**（指明该设哪个环境变量）。
* ``PathConfigError`` 继承 ``SystemExit``：未捕获时 Python 只打印这一行消息到
  stderr 并以退出码 1 结束，**不会出现 FileNotFoundError 那样的堆栈**；需要自己
  处理的调用方可以 ``except paths.PathConfigError``。
* 确实允许"这台机器没有"的调用方传 ``must_exist=False``，拿到路径自己判断
  （例如 ``check_deps`` 这类体检工具、以及 ``mesh_clean3`` 这种纯兜底搜索路径）。

命令行
------
::

    python core/paths.py            # 打印整张解析表（变量 / 取值 / 是否存在 / 来源）
"""

from __future__ import annotations

import os
import sys
from typing import List, Optional, Tuple


class PathConfigError(SystemExit):
    """路径没配好。

    故意继承 ``SystemExit``：未捕获时解释器只把消息打到 stderr、退出码 1，
    **不打印 traceback**。要让调用方自己兜住，``except paths.PathConfigError``。
    """


# --------------------------------------------------------------------------- #
# 默认值（就是本仓库此前各处写死的字面量，改这里等于改默认行为）
# --------------------------------------------------------------------------- #

#: ``C:\Program Files (x86)\Common Files\Tecan\Core\Recent\Data\meta``
DEFAULT_META = r"C:\Program Files (x86)\Common Files\Tecan\Core\Recent\Data\meta"
#: 老版 ``CID`` 安装的 meta 目录（``tools/arm_materials.py``、``tools/x3d2bin.py`` 用）
DEFAULT_CID_META = r"C:\ProgramData\Tecan\CID\Core\Recent\Data\meta"
#: ``C:\ProgramData\Tecan\VisionX``
DEFAULT_VX = r"C:\ProgramData\Tecan\VisionX"

_EDGE_NAME = "msedge.exe"


# --------------------------------------------------------------------------- #
# 内部工具
# --------------------------------------------------------------------------- #
def _env(name: str) -> Optional[str]:
    """读环境变量；空串/纯空白当作没设。"""
    v = os.environ.get(name)
    if v is None:
        return None
    v = v.strip().strip('"')
    return v or None


def _norm(p: str) -> str:
    """展开 ``~`` 与 ``%VAR%``，但**不做 realpath**（保持与用户输入同形）。"""
    return os.path.expandvars(os.path.expanduser(p))


def _origin(env: str, default: str) -> str:
    if _env(env):
        return "环境变量 %s" % env
    return "默认值（未设置 %s）" % env


def _fail(what: str, path: str, env: str, default: str, sample: str,
          is_file: bool = False, hint: str = "") -> "PathConfigError":
    """拼一条"照着做就行"的中文错误。

    ``what`` 是主语名词短语（"原厂网格库（Worktable\\Meshes）"），``hint`` 是
    括号里的补充说明（"Tecan 安装目录下的 ...\\Meshes"），可以为空。
    """
    tail = "（%s）" % hint if hint else ""
    return PathConfigError("\n".join([
        "%s不存在：%s" % (what, path),
        "请设置环境变量 %s 指向它%s，例如：" % (env, tail),
        "    %s=%s" % (env, sample),
        "（当前取值来自%s；不设这个变量时用的默认值是 %s）"
        % (_origin(env, default), default),
    ]))


def _resolve(what: str, env: str, default: str, sample: str,
             must_exist: bool, is_file: bool = False,
             hint: str = "") -> str:
    raw = _env(env)
    path = _norm(raw if raw else default)
    if must_exist:
        ok = os.path.isfile(path) if is_file else os.path.isdir(path)
        if not ok:
            raise _fail(what, path, env, default, sample or default, is_file, hint)
    return path


# --------------------------------------------------------------------------- #
# 仓库自身（按 __file__ 推算，不写盘符）
# --------------------------------------------------------------------------- #
def repo_root() -> str:
    """仓库根目录（``servers/fluent-mcp/core/paths.py`` 往上四级）。

    本函数不检查存在性：它由 ``__file__`` 算出，必然存在。
    """
    here = os.path.dirname(os.path.abspath(__file__))     # .../servers/fluent-mcp/core
    return os.path.dirname(os.path.dirname(os.path.dirname(here)))


def assets_dir(must_exist: bool = True) -> str:
    """仓库内 ``assets/``（原厂数据落点，不随仓库分发）。

    **不可配置**：按 ``__file__`` 推算，clone 到哪就在哪。
    """
    path = os.path.join(repo_root(), "assets")
    if must_exist and not os.path.isdir(path):
        raise PathConfigError("\n".join([
            "仓库内资源目录 assets/ 不存在：%s" % path,
            "它不随仓库分发（含 Tecan 原厂数据）。请在**已授权安装 FluentControl 的**",
            "机器上运行提取脚本生成，例如：",
            "    python tools/extract_assets.py",
            "（只跑自然语言 / .gwl 相关功能不需要它。）",
        ]))
    return path


def meshes_assets_dir(must_exist: bool = True) -> str:
    """``assets/meshes``（解码后的 .bin/.json/.obj）。不可配置，按 ``__file__`` 推算。"""
    path = os.path.join(assets_dir(must_exist=False), "meshes")
    if must_exist and not os.path.isdir(path):
        raise PathConfigError("\n".join([
            "仓库内网格目录 assets/meshes 不存在：%s" % path,
            "先跑提取/解码：",
            "    python tools/extract_assets.py",
            "（或 python tools/run_all.py --meshes）",
        ]))
    return path


# --------------------------------------------------------------------------- #
# Tecan 安装数据
# --------------------------------------------------------------------------- #
def meta_dir(must_exist: bool = True) -> str:
    """FluentControl 的 ``meta``：``meta/<Module>/<Module>.x3d``（手臂/整机模型）。

    环境变量 ``FLUENT_META``。
    """
    return _resolve(
        "FluentControl 元数据目录（meta/*.x3d）", "FLUENT_META", DEFAULT_META,
        r"C:\Program Files (x86)\Common Files\Tecan\Core\Recent\Data\meta",
        must_exist,
        hint=r"FluentControl 安装目录下的 ...\Common Files\Tecan\Core\Recent\Data\meta，"
             r"里面应有 Mca96 / Liha / Cga / Instrument 等子目录")


def cid_meta_dir(must_exist: bool = True) -> str:
    """老版 ``CID`` 安装的 ``meta`` 目录（内容与 :func:`meta_dir` 同级）。

    环境变量 ``FLUENT_CID_META``。
    """
    return _resolve(
        "Tecan CID 元数据目录（meta/*.x3d）", "FLUENT_CID_META", DEFAULT_CID_META,
        r"C:\ProgramData\Tecan\CID\Core\Recent\Data\meta", must_exist,
        hint=r"老版安装的 ...\Tecan\CID\Core\Recent\Data\meta")


def vx_root(must_exist: bool = True) -> str:
    """``...\\Tecan\\VisionX``（FluentControl 的数据总目录）。

    环境变量 ``FLUENT_VX``。
    """
    return _resolve("FluentControl 数据目录（VisionX）", "FLUENT_VX", DEFAULT_VX,
                    r"C:\ProgramData\Tecan\VisionX", must_exist,
                    hint=r"FluentControl 安装后写入 ProgramData 的数据目录，"
                         r"通常就是 C:\ProgramData\Tecan\VisionX")


def vx_db(must_exist: bool = True) -> str:
    """``VisionX\\DataBase``。

    环境变量 ``FLUENT_VX_DB``。
    """
    return _resolve("VisionX 数据仓库（DataBase）", "FLUENT_VX_DB",
                    os.path.join(vx_root(must_exist=False), "DataBase"),
                    r"C:\ProgramData\Tecan\VisionX\DataBase", must_exist,
                    hint="VisionX 下的 DataBase 子目录")


def worktable_root(must_exist: bool = True) -> str:
    """``...\\DataBase\\SystemSpecific\\Worktable``（Workspaces/Components/Sites/...）。

    环境变量 ``FLUENT_WORKTABLE``。
    """
    return _resolve(
        "工作台数据目录（Worktable）", "FLUENT_WORKTABLE",
        os.path.join(vx_db(must_exist=False), "SystemSpecific", "Worktable"),
        r"C:\ProgramData\Tecan\VisionX\DataBase\SystemSpecific\Worktable",
        must_exist,
        hint="DataBase\\SystemSpecific\\Worktable，"
             "里面应有 Workspaces / Components / Meshes 等子目录")


def meshes_db(must_exist: bool = True) -> str:
    """原厂网格库 ``Worktable\\Meshes``（317 个 ``.xmsh``）。

    环境变量 ``FLUENT_MESH_DB``；不设则跟随 :func:`worktable_root`。
    """
    return _resolve(
        "原厂网格库（Worktable\\Meshes）", "FLUENT_MESH_DB",
        os.path.join(worktable_root(must_exist=False), "Meshes"),
        r"C:\ProgramData\Tecan\VisionX\DataBase\SystemSpecific\Worktable\Meshes",
        must_exist,
        hint="Worktable 下的 Meshes 目录，装好的机器上应有 300 多个 .xmsh")


def components_db(must_exist: bool = True) -> str:
    """耗材/载体模板 ``Worktable\\Components``（``.xcmp``）。

    环境变量 ``FLUENT_COMPONENTS``；不设则跟随 :func:`worktable_root`。
    """
    return _resolve(
        "耗材定义目录（Worktable\\Components）", "FLUENT_COMPONENTS",
        os.path.join(worktable_root(must_exist=False), "Components"),
        r"C:\ProgramData\Tecan\VisionX\DataBase\SystemSpecific\Worktable\Components",
        must_exist,
        hint="Worktable 下的 Components 目录，即 .xcmp 模板库")


def workspaces_db(must_exist: bool = True) -> str:
    """台面摆位 ``Worktable\\Workspaces``（``.xwsp``）。

    环境变量 ``FLUENT_WORKSPACES``；不设则跟随 :func:`worktable_root`。
    """
    return _resolve(
        "台面摆位目录（Worktable\\Workspaces）", "FLUENT_WORKSPACES",
        os.path.join(worktable_root(must_exist=False), "Workspaces"),
        r"C:\ProgramData\Tecan\VisionX\DataBase\SystemSpecific\Worktable\Workspaces",
        must_exist,
        hint="Worktable 下的 Workspaces 目录，即 .xwsp 台面摆位")


def textures_db(must_exist: bool = True) -> str:
    """贴图 ``Worktable\\Textures``（``.xtx``）。

    环境变量 ``FLUENT_TEXTURES``；不设则跟随 :func:`worktable_root`。
    """
    return _resolve(
        "贴图目录（Worktable\\Textures）", "FLUENT_TEXTURES",
        os.path.join(worktable_root(must_exist=False), "Textures"),
        r"C:\ProgramData\Tecan\VisionX\DataBase\SystemSpecific\Worktable\Textures",
        must_exist,
        hint="Worktable 下的 Textures 目录，即 .xtx 贴图")


def liquidclasses_db(must_exist: bool = True) -> str:
    """液体类别 ``...\\DataBase\\SystemSpecific\\LiquidClasses``（``.xlqc``，移液速度公式）。

    环境变量 ``FLUENT_LIQUIDCLASSES``。
    """
    return _resolve(
        "液体类别目录（LiquidClasses）", "FLUENT_LIQUIDCLASSES",
        os.path.join(vx_db(must_exist=False), "SystemSpecific", "LiquidClasses"),
        r"C:\ProgramData\Tecan\VisionX\DataBase\SystemSpecific\LiquidClasses",
        must_exist,
        hint="DataBase\\SystemSpecific\\LiquidClasses，即 .xlqc 液体类别")


def instrument_config(must_exist: bool = True) -> str:
    """``InstrumentInformation\\InstrumentConfiguration\\system.config``（模块/轴/速度）。

    环境变量 ``FLUENT_INSTRUMENT_CONFIG``。**这是一个文件**，不是目录。
    """
    return _resolve(
        "仪器配置文件（system.config）", "FLUENT_INSTRUMENT_CONFIG",
        os.path.join(vx_root(must_exist=False), "InstrumentInformation",
                     "InstrumentConfiguration", "system.config"),
        r"C:\ProgramData\Tecan\VisionX\InstrumentInformation"
        r"\InstrumentConfiguration\system.config",
        must_exist, is_file=True,
        hint="VisionX\\InstrumentInformation\\InstrumentConfiguration\\system.config")


def audittrail_dir(must_exist: bool = True) -> str:
    """审计归档 ``VisionX\\AuditTrail\\Data``（厂商真实工作单的落点）。

    环境变量 ``FLUENT_AUDITTRAIL``。
    """
    return _resolve(
        "审计归档目录（AuditTrail\\Data）", "FLUENT_AUDITTRAIL",
        os.path.join(vx_root(must_exist=False), "AuditTrail", "Data"),
        r"C:\ProgramData\Tecan\VisionX\AuditTrail\Data", must_exist,
        hint="VisionX\\AuditTrail\\Data，软件真正跑过的工作单都在这里")


# --------------------------------------------------------------------------- #
# 浏览器
# --------------------------------------------------------------------------- #
def _edge_candidates() -> List[str]:
    """按优先级列出可能存在的 ``msedge.exe``。"""
    cands: List[str] = []

    # 1) 注册表 App Paths（最权威：跟着系统里真正装的版本走）
    try:
        import winreg                                   # type: ignore[import]

        for hive, sub in (
            (winreg.HKEY_LOCAL_MACHINE,
             r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\%s" % _EDGE_NAME),
            (winreg.HKEY_LOCAL_MACHINE,
             r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\%s"
             % _EDGE_NAME),
            (winreg.HKEY_CURRENT_USER,
             r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\%s" % _EDGE_NAME),
        ):
            try:
                with winreg.OpenKey(hive, sub) as key:
                    val = winreg.QueryValueEx(key, None)[0]
                if val:
                    cands.append(_norm(str(val)))
            except OSError:
                pass
    except Exception:                                   # 非 Windows / 无 winreg
        pass

    # 2) 常见安装位
    for base in (os.environ.get("ProgramFiles(x86)"),
                 os.environ.get("ProgramFiles"),
                 os.environ.get("LOCALAPPDATA"),
                 r"C:\Program Files (x86)",
                 r"C:\Program Files"):
        if base:
            cands.append(os.path.join(_norm(base), "Microsoft", "Edge",
                                      "Application", _EDGE_NAME))
    return cands


def edge_path(must_exist: bool = True) -> str:
    """``msedge.exe`` 的绝对路径（Playwright 的 `channel='msedge'` 与无头截图用）。

    顺序：环境变量 ``MSEDGE_PATH`` → 注册表 ``App Paths\\msedge.exe`` →
    常见安装位。都找不到时抛 :class:`PathConfigError`。

    ``must_exist=False`` 时找不到返回 ``""``（调用方据此"跳过浏览器相关门禁"）。
    """
    raw = _env("MSEDGE_PATH")
    if raw:
        p = _norm(raw)
        if os.path.isfile(p):
            return p
        if must_exist:
            raise PathConfigError("\n".join([
                "MSEDGE_PATH 指向的 msedge.exe 不存在：%s" % p,
                "请把它改成你机器上真实的 Microsoft Edge 可执行文件，例如：",
                r"    MSEDGE_PATH=C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                "（也可以清空这个变量，让它走注册表自动探测）",
            ]))
        # 调用方选择"找不到就跳过"：仍然把这件事说清楚，别让显式设置的错值被静默吞掉
        sys.stderr.write("警告：MSEDGE_PATH 指向的文件不存在，已忽略：%s\n" % p)
        return ""

    for p in _edge_candidates():
        if os.path.isfile(p):
            return p

    if not must_exist:
        return ""
    raise PathConfigError("\n".join([
        "找不到 Microsoft Edge（msedge.exe）。浏览器端门禁需要一个 Edge/Chromium。",
        "请设置环境变量 MSEDGE_PATH 指向你的 msedge.exe，例如：",
        r"    MSEDGE_PATH=C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        "（注册表 App Paths 与 Program Files / LOCALAPPDATA 下都没探测到）",
    ]))


# --------------------------------------------------------------------------- #
# 开发期临时目录（**没有默认值**）
# --------------------------------------------------------------------------- #
def mesh_clean_dir(must_exist: bool = False) -> Optional[str]:
    """开发期把原厂网格解成 OBJ 的临时目录。

    **不是可配置项**：那里只有一次性脚本的中间产物，普通用户永远不会设这个变量。
    环境变量 ``MESH_CLEAN_DIR``。

    ``must_exist=False``（默认）时：没设 / 目录不存在 → 返回 ``None``，调用方跳过即可。
    ``must_exist=True`` 时：没设或不存在 → 抛 :class:`PathConfigError`（一次性脚本用）。
    """
    raw = _env("MESH_CLEAN_DIR")
    path = _norm(raw) if raw else None
    exists = bool(path) and os.path.isdir(path)
    if exists:
        return path
    if not must_exist:
        return None
    if not raw:
        raise PathConfigError("\n".join([
            "没有设置环境变量 MESH_CLEAN_DIR。",
            "这是**开发期临时目录**（把原厂 .xmsh 解成 .obj 的中间产物），",
            "不是运行仓库所必需的 —— assets/meshes 里已经有全部 .obj/.bin。",
            "只有确实要从原始 OBJ 重建时才需要：",
            r"    MESH_CLEAN_DIR=D:\some\scratch\mesh_clean",
        ]))
    raise PathConfigError("\n".join([
        "MESH_CLEAN_DIR 指向的目录不存在：%s" % path,
        "请改成一个真实存在的 OBJ 目录，或直接不设这个变量",
        "（assets/meshes 里已经有全部 .obj/.bin，通常不需要它）。",
    ]))


# --------------------------------------------------------------------------- #
# 自检 / 排查
# --------------------------------------------------------------------------- #
#: 自检表：(函数名, 环境变量, 是文件吗, 是否必需)
_TABLE: Tuple[Tuple[str, str, bool, bool], ...] = (
    ("repo_root", "", False, True),
    ("assets_dir", "(仓库内)", False, True),
    ("meshes_assets_dir", "(仓库内)", False, True),
    ("meta_dir", "FLUENT_META", False, True),
    ("cid_meta_dir", "FLUENT_CID_META", False, True),
    ("vx_root", "FLUENT_VX", False, True),
    ("vx_db", "FLUENT_VX_DB", False, True),
    ("worktable_root", "FLUENT_WORKTABLE", False, True),
    ("meshes_db", "FLUENT_MESH_DB", False, True),
    ("components_db", "FLUENT_COMPONENTS", False, True),
    ("workspaces_db", "FLUENT_WORKSPACES", False, True),
    ("textures_db", "FLUENT_TEXTURES", False, True),
    ("liquidclasses_db", "FLUENT_LIQUIDCLASSES", False, True),
    ("instrument_config", "FLUENT_INSTRUMENT_CONFIG", True, True),
    ("audittrail_dir", "FLUENT_AUDITTRAIL", False, True),
    ("edge_path", "MSEDGE_PATH", True, False),
    ("mesh_clean_dir", "MESH_CLEAN_DIR", False, False),
)


def describe() -> List[Tuple[str, str, str, str, str]]:
    """-> [(函数, 环境变量, 路径, '有'/'缺', 来源)]，给排查与 CLI 用。"""
    rows = []
    g = globals()
    for fn, env, is_file, _req in _TABLE:
        try:
            val = g[fn]()
        except PathConfigError:
            val = None
        except Exception as exc:                        # 防御：不要让自检自己炸
            val = "<解析失败：%s>" % exc
        if not val:
            rows.append((fn, env, "—", "缺", "未设置/未找到"))
            continue
        ok = os.path.isfile(val) if is_file else os.path.isdir(val)
        rows.append((fn, env, val, "有" if ok else "缺",
                     _origin(env, val) if env else "按 __file__ 推算"))
    return rows


def main() -> int:
    rows = describe()
    w0 = max(len(r[0]) for r in rows) + 1
    w1 = max(len(r[1]) for r in rows)
    print("%-*s %-*s %-4s %s" % (w0, "函数", w1, "环境变量", "状态", "路径"))
    print("-" * 100)
    miss = 0
    for fn, env, path, ok, origin in rows:
        if ok != "有":
            miss += 1
        print("%-*s %-*s %-4s %s" % (w0, fn, w1, env or "(仓库内)", ok, path))
    print("-" * 100)
    print("缺失/未设置 %d 项（缺失只影响依赖原厂数据的功能；"
          "仓库内路径与 assets/ 必须存在）" % miss)
    print("改哪个：设对应环境变量即可，例如  set FLUENT_META=D:\\...\\Core\\Recent\\Data\\meta")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
