#!/usr/bin/env python3
"""应用配置文件路径解析（源码态与 PyInstaller 冻结态统一）。

源码态：读写 ``code/config.json``，与既有行为一致。
冻结态：读写用户可写目录下的 ``config.json``，首次运行时从随包分发的
``_MEIPASS/code/config.json`` 复制默认配置（保留 OCR 等默认开关），
避免读写 ``.app`` 包内只读/已签名资源导致 OCR 开关读不到或破坏签名。
"""

from __future__ import annotations

import os
import shutil
import sys

APP_NAME = '票易合'
ENV_CONFIG_PATH = 'INVOICE_TOOL_CONFIG_PATH'


def _source_root() -> str:
    # code/core/app_paths.py -> code
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def bundled_config_path() -> str:
    """随包/源码分发的默认配置文件路径。"""
    candidates = []
    meipass = getattr(sys, '_MEIPASS', None)
    if meipass:
        candidates.append(os.path.join(meipass, 'code', 'config.json'))
        candidates.append(os.path.join(meipass, 'config.json'))
    candidates.append(os.path.join(_source_root(), 'config.json'))
    for path in candidates:
        if os.path.isfile(path):
            return path
    return candidates[0]


def user_config_dir() -> str:
    """冻结态用户配置目录（跨平台可写位置）。"""
    if sys.platform == 'darwin':
        base = os.path.expanduser('~/Library/Application Support')
    elif os.name == 'nt':
        base = os.environ.get('APPDATA') or os.path.expanduser('~')
    else:
        base = os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config')
    return os.path.join(base, APP_NAME)


def config_path() -> str:
    """返回当前运行环境应读写的 config.json 路径。"""
    override = os.environ.get(ENV_CONFIG_PATH)
    if override:
        return override

    if not getattr(sys, 'frozen', False):
        return os.path.join(_source_root(), 'config.json')

    target = os.path.join(user_config_dir(), 'config.json')
    if os.path.exists(target):
        return target

    seed = bundled_config_path()
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if os.path.isfile(seed):
            shutil.copyfile(seed, target)
        return target
    except OSError:
        # 用户目录不可写时退回随包配置（只读降级，至少保留 OCR 等默认开关）。
        return seed


__all__ = [
    'APP_NAME',
    'ENV_CONFIG_PATH',
    'bundled_config_path',
    'user_config_dir',
    'config_path',
]
