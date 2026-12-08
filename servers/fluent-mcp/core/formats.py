"""格式嗅探与统一解析。

我们手上有两种完全不同的「.gwl」：

1. **工作列表格式**（真正能进软件的那种）
       A;RackLabel;...;Position;...;Volume;LiquidClass;;TipMask;
       D;...
       W;
   依据：FluentControl 3.7 手册 p.386-388
   样本：Tecan 审计归档 AuditTrail/Data/*.gwl（环境变量 FLUENT_AUDITTRAIL）

2. **脚本 XML 格式**（FluentControl 内部脚本序列化的导出）
       B;<ScriptGroup><Objects><Object Type="Tecan.Core.Scripting...">
   样本：某份“扩展名是 .gwl 但内容不是工作列表”的文件（实测于开发机，不在本仓库内）

两者都能喂给预览，但只有第 1 种是「导进软件能跑」的工作列表。
"""

from __future__ import annotations

import os
import re
from typing import Dict, List, Optional, Tuple

FORMAT_WORKLIST = "worklist"
FORMAT_SCRIPT_XML = "script_xml"
FORMAT_UNKNOWN = "unknown"

_SIG_WL = re.compile(r"^\s*([ADWCFBS]);", re.M)
_SIG_XML = re.compile(r"<ScriptGroup>|<Objects>|Tecan\.Core\.Scripting")


def sniff(path: str) -> str:
    """判断文件是哪种格式。"""
    if not os.path.exists(path):
        return FORMAT_UNKNOWN
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            head = fh.read(4096)
    except Exception:
        return FORMAT_UNKNOWN
    if _SIG_XML.search(head):
        return FORMAT_SCRIPT_XML
    if _SIG_WL.search(head):
        return FORMAT_WORKLIST
    # 再看整体前几行
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh):
                if i > 5:
                    break
                s = line.strip()
                if not s:
                    continue
                if s[0] in "ADWCFBS" and (len(s) == 1 or s[1] == ";"):
                    return FORMAT_WORKLIST
                if "<" in s:
                    return FORMAT_SCRIPT_XML
    except Exception:
        pass
    return FORMAT_UNKNOWN


def describe(path: str) -> str:
    fmt = sniff(path)
    names = {FORMAT_WORKLIST: "工作列表 (GWL)", FORMAT_SCRIPT_XML: "脚本 XML",
             FORMAT_UNKNOWN: "未知"}
    size = os.path.getsize(path) if os.path.exists(path) else 0
    return f"{os.path.basename(path)}  格式={names[fmt]}  大小={size} 字节"


