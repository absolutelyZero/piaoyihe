#!/usr/bin/env python3
"""Check packaged artifact size gates (low-risk packaging change)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

MIB = 1024 * 1024


def entry_bytes(path: Path) -> int:
    """Size in bytes without following symlinks (avoids double counting)."""
    try:
        if path.is_symlink():
            return path.lstat().st_size
        if path.is_file():
            return path.stat().st_size
        if path.is_dir():
            total = 0
            for child in os.scandir(path):
                total += entry_bytes(Path(child.path))
            return total
    except OSError:
        return 0
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description='校验打包产物体积门禁')
    parser.add_argument('--onedir', help='onedir 目录，如 dist/票易合')
    parser.add_argument('--max-onedir-mib', type=float, default=330.0)
    parser.add_argument('--app', help='可选：.app 路径，仅记录体积不参与门禁')
    parser.add_argument('--zip', dest='zip_path', help='可选：zip 分发包路径')
    parser.add_argument('--max-zip-mib', type=float, default=155.0)
    parser.add_argument('--report', help='可选：写入 JSON 报告路径')
    args = parser.parse_args(argv)

    failures: List[str] = []
    report: Dict[str, Any] = {
        'onedir': None,
        'app': None,
        'zip': None,
        'thresholds': {
            'max_onedir_mib': args.max_onedir_mib,
            'max_zip_mib': args.max_zip_mib,
        },
        'ok': False,
        'failures': failures,
    }

    if args.onedir:
        p = Path(args.onedir)
        if not p.is_dir():
            failures.append(f'onedir 目录不存在: {p}')
        else:
            size = entry_bytes(p)
            mib = size / MIB
            report['onedir'] = {'path': str(p), 'bytes': size, 'mib': round(mib, 2)}
            print(f'onedir: {mib:.2f} MiB (limit {args.max_onedir_mib:.2f} MiB)')
            if mib > args.max_onedir_mib:
                failures.append(
                    f'onedir 体积超限: {mib:.2f} MiB > {args.max_onedir_mib:.2f} MiB'
                )
    else:
        failures.append('必须提供 --onedir 以执行 onedir 门禁')

    if args.app:
        p = Path(args.app)
        if not p.exists():
            failures.append(f'.app 不存在: {p}')
        else:
            size = entry_bytes(p)
            report['app'] = {'path': str(p), 'bytes': size, 'mib': round(size / MIB, 2)}
            print(f'app: {size / MIB:.2f} MiB')

    if args.zip_path:
        p = Path(args.zip_path)
        if not p.is_file():
            failures.append(f'zip 不存在: {p}')
        else:
            size = p.stat().st_size
            mib = size / MIB
            report['zip'] = {'path': str(p), 'bytes': size, 'mib': round(mib, 2)}
            print(f'zip: {mib:.2f} MiB (limit {args.max_zip_mib:.2f} MiB)')
            if mib > args.max_zip_mib:
                failures.append(
                    f'zip 体积超限: {mib:.2f} MiB > {args.max_zip_mib:.2f} MiB'
                )

    report['ok'] = not failures
    if args.report:
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')

    if failures:
        for msg in failures:
            print(f'ERROR: {msg}', file=sys.stderr)
        return 1
    print('size gate ok')
    return 0


if __name__ == '__main__':
    sys.exit(main())
