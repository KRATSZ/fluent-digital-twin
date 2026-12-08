# -*- coding: utf-8 -*-
"""读 `system.config`（仪器配置）：按模块列出配置与参数。

**修正了一个早先的错误结论**：第 12 轮说"`TeMotionDriveConfiguration` 没有轴名"——
其实轴名在它的子节点里：

    <FunctionConfiguration>
        <FunctionID>1</FunctionID>
        <FunctionName>X</FunctionName>      ← 轴名在这
        <FunctionEnabled>true</FunctionEnabled>
    </FunctionConfiguration>

实测可用轴名：`X / Y / Z / Z1 / Z2 / R / S / G / P / DRIVE / VALVE / BRAKE / I2C …`

模块归属则在 `ConfigurationDictionary` 的 `Configuration` 元素上：

    <Configuration Type="…McaSetupConfiguration" IdSuffix="MCA:1" Simulated="False">
    <Configuration Type="…LihaSetupConfiguration" IdSuffix="LIHA:1" …>
    <Configuration Type="…CgaSetupConfiguration" IdSuffix="CGA:1" …>
    <Configuration Type="…InstrumentConfiguration" IdSuffix="INSTRUMENT" …>

用法:
    python tools/instrument_config.py                    # 列出所有模块
    python tools/instrument_config.py MCA                # 看 MCA 的字段
    python tools/instrument_config.py INSTRUMENT --grep X
"""
from __future__ import annotations

import argparse
import os
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'servers', 'fluent-mcp'))
from core import paths  # noqa: E402

#: 环境变量 FLUENT_INSTRUMENT_CONFIG（默认 ...\VisionX\InstrumentInformation\...\system.config）
CFG = paths.instrument_config()


def tag(e):
    return e.tag.split('}')[-1]


def modules(root):
    out = []
    for cfg in root.iter():
        if tag(cfg) != 'Configuration':
            continue
        ids = cfg.get('IdSuffix', '')
        typ = cfg.get('Type', '').split('.')[-1]
        out.append((ids, typ, cfg))
    return out


def leaves(cfg):
    return [(tag(e), (e.text or '').strip())
            for e in cfg.iter() if len(list(e)) == 0 and (e.text or '').strip()]


def mapping(root):
    """外层 Module:N/FUNCTION:m -> 内层 设备:编号/类别:轴 的映射。"""
    rows = []
    for cfg in root.iter():
        if tag(cfg) != 'Configuration':
            continue
        outer = cfg.get('IdSuffix', '')
        inner = None
        for e in cfg.iter():
            if tag(e) == 'IdSuffix' and e is not cfg and (e.text or '').strip():
                inner = e.text.strip()
                break
        if inner and ':' in inner:
            rows.append((outer, inner, cfg.get('Type', '').split('.')[-1]))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('module', nargs='?', default='')
    ap.add_argument('--grep', default='')
    ap.add_argument('--map', action='store_true', help='列出 模块号 -> 设备/轴 的映射')
    ap.add_argument('--device', default='', help='只看某个设备（MCA/LIHA/CGA）的映射')
    a = ap.parse_args()
    if not os.path.exists(CFG):
        print('没有 %s' % CFG)
        return 2
    root = ET.parse(CFG).getroot()
    mods = modules(root)
    if a.map:
        rows = mapping(root)
        print('模块映射 %d 条：' % len(rows))
        for outer, inner, typ in rows:
            if a.device and not inner.upper().startswith(a.device.upper()):
                continue
            print('  %-22s -> %-28s %s' % (outer[:22], inner[:28], typ.replace('Configuration', '')))
        return 0

    if not a.module:
        print('共 %d 个模块配置：' % len(mods))
        for ids, typ, _ in mods:
            print('  %-28s %-46s' % (ids, typ))
        return 0

    hit = [(ids, typ, c) for ids, typ, c in mods
           if ids.upper().startswith(a.module.upper()) or a.module.upper() in typ.upper()]
    if not hit:
        print('没匹配到模块 %r' % a.module)
        return 2
    for ids, typ, cfg in hit[:3]:
        ls = leaves(cfg)
        print('=== %s（%s）叶子 %d 个' % (ids, typ, len(ls)))
        for k, v in ls:
            if a.grep and a.grep.lower() not in k.lower():
                continue
            print('   %-36s %s' % (k, v[:40]))
    return 0


if __name__ == '__main__':
    sys.exit(main())
