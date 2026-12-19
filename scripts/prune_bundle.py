#!/usr/bin/env python3
"""Low-risk macOS bundle pruning for PyInstaller artifacts.

This script only touches build output. It never modifies application source or
runtime configuration. All rules are explicit allow-lists/deny-lists so the
pruning can be audited, dry-run, disabled, and rolled back.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

QT_REQUIRED_FRAMEWORKS = [
    'QtCore',
    'QtGui',
    'QtWidgets',
    'QtNetwork',
    'QtPrintSupport',
    'QtSvg',
    # QtGui 在 macOS 上直接链接 @rpath/QtDBus，删除会导致 GUI 启动失败。
    'QtDBus',
]

QT_REMOVE_FRAMEWORKS = [
    'QtQuick',
    'QtQml',
    'QtQmlModels',
    'QtQmlMeta',
    'QtQmlWorkerScript',
    'QtPdf',
    'QtOpenGL',
    'QtVirtualKeyboard',
    'QtVirtualKeyboardQml',
]

QT_REQUIRED_PLUGINS = [
    'platforms/libqcocoa.dylib',
    'styles/libqmacstyle.dylib',
    'imageformats/libqjpeg.dylib',
    'imageformats/libqsvg.dylib',
]

# Keep only image formats actually used by the app (PNG is built into QtGui).
QT_KEEP_IMAGE_PLUGINS = {
    'libqjpeg.dylib',
    'libqsvg.dylib',
    'libqpng.dylib',
}

# Keep Chinese Qt translations so standard dialogs (print/open/save) stay localized.
QT_KEEP_TRANSLATIONS = {
    'qtbase_zh_CN.qm',
    'qt_zh_CN.qm',
}

MUPDF_TOP = 'libmupdf.dylib'
MUPDF_REAL = Path('pymupdf') / 'libmupdf.dylib'


def _truthy_env(name: str) -> bool:
    return os.environ.get(name, '').strip().lower() in {'1', 'true', 'yes', 'on'}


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


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except (OSError, ValueError):
        return False


def resolve_target(target: Path) -> Tuple[Path, str]:
    """Return (bundle base dir, kind)."""
    if target.name.endswith('.app'):
        return target / 'Contents' / 'Frameworks', 'app'
    if (target / '_internal').is_dir():
        return target / '_internal', 'onedir'
    raise ValueError(
        f'无法识别打包产物目录: {target}（应为 onedir 目录或 .app）'
    )


def _qt_removal_plan(base: Path) -> Tuple[List[Path], List[str]]:
    qt = base / 'PySide6' / 'Qt'
    targets: List[Path] = []
    notes: List[str] = []

    for name in QT_REMOVE_FRAMEWORKS:
        fw = qt / 'lib' / f'{name}.framework'
        if fw.exists() or fw.is_symlink():
            targets.append(fw)
            notes.append(f'framework:{name}')
        top = base / name
        if top.is_symlink() or top.exists():
            # Only top-level Qt framework links/bundles, never unrelated dirs.
            if top.is_symlink() or top.name == name:
                targets.append(top)
                notes.append(f'top-level:{name}')
        binding = base / 'PySide6' / f'{name}.abi3.so'
        if binding.exists() or binding.is_symlink():
            targets.append(binding)
            notes.append(f'binding:{name}')

    # Qt translations: keep Chinese only. In a .app PyInstaller may keep a
    # separate real copy under Contents/Resources/PySide6/Qt/translations in
    # addition to Contents/Frameworks/...; prune both locations.
    translation_dirs = [qt / 'translations']
    if base.name == 'Frameworks' and base.parent.name == 'Contents':
        translation_dirs.append(
            base.parent / 'Resources' / 'PySide6' / 'Qt' / 'translations'
        )
    for trans_dir in translation_dirs:
        if trans_dir.is_dir():
            for child in sorted(trans_dir.iterdir(), key=lambda p: p.name):
                if child.name in QT_KEEP_TRANSLATIONS:
                    continue
                targets.append(child)
                notes.append(f'translation:{child.name}')

    image_plugins = qt / 'plugins' / 'imageformats'
    if image_plugins.is_dir():
        for child in sorted(image_plugins.iterdir(), key=lambda p: p.name):
            if child.name in QT_KEEP_IMAGE_PLUGINS:
                continue
            targets.append(child)
            notes.append(f'imageformat:{child.name}')

    # Deduplicate while preserving order.
    seen = set()
    unique: List[Path] = []
    unique_notes: List[str] = []
    for p, note in zip(targets, notes):
        key = str(p)
        if key in seen:
            continue
        seen.add(key)
        unique.append(p)
        unique_notes.append(note)
    return unique, unique_notes


def _qt_linkage_errors(base: Path) -> List[str]:
    """Verify retained Qt frameworks/plugins resolve all @rpath/Qt* deps."""
    qt = base / 'PySide6' / 'Qt'
    errors: List[str] = []
    binaries: List[Path] = []
    for name in QT_REQUIRED_FRAMEWORKS:
        fw = qt / 'lib' / f'{name}.framework'
        for cand in (fw / 'Versions' / 'A' / name, fw / name):
            if cand.is_file():
                binaries.append(cand)
                break
    for rel in QT_REQUIRED_PLUGINS:
        p = qt / 'plugins' / rel
        if p.is_file():
            binaries.append(p)
    for binary in binaries:
        try:
            proc = subprocess.run(
                ['otool', '-L', str(binary)],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError):
            return errors  # otool unavailable: skip linkage validation
        if proc.returncode != 0:
            continue
        self_names = {binary.name, binary.parent.name}
        for line in proc.stdout.splitlines():
            match = re.search(r'@rpath/(Qt[A-Za-z0-9_]+)', line)
            if not match:
                continue
            dep = match.group(1)
            if dep in self_names:
                continue
            framework = qt / 'lib' / f'{dep}.framework'
            if not framework.exists():
                errors.append(
                    f'{binary.name} 依赖的 Qt 框架不存在: {dep} ({framework})'
                )
    return errors


def _validate_required(base: Path) -> List[str]:
    errors: List[str] = []
    qt = base / 'PySide6' / 'Qt'
    for name in QT_REQUIRED_FRAMEWORKS:
        p = qt / 'lib' / f'{name}.framework'
        if not p.exists():
            errors.append(f'缺少必需 Qt 框架: {p}')
    for rel in QT_REQUIRED_PLUGINS:
        p = qt / 'plugins' / rel
        if not p.exists():
            errors.append(f'缺少必需 Qt 插件: {p}')
    for name in QT_KEEP_TRANSLATIONS:
        p = qt / 'translations' / name
        if not p.is_file():
            errors.append(f'缺少必需 Qt 中文翻译: {p}')
    real = base / MUPDF_REAL
    if not real.is_file():
        errors.append(f'缺少必需 MuPDF 实体库: {real}')
    top = base / MUPDF_TOP
    if top.is_symlink() and not top.exists():
        errors.append(f'MuPDF 入口为断链: {top}')
    elif not top.exists():
        errors.append(f'缺少必需 MuPDF 入口: {top}')
    errors.extend(_qt_linkage_errors(base))
    return errors


def _mupdf_plan(base: Path) -> Dict[str, Any]:
    top = base / MUPDF_TOP
    real = base / MUPDF_REAL
    info: Dict[str, Any] = {
        'top': str(top),
        'real': str(real),
        'status': 'unknown',
        'action': 'none',
        'savings_bytes': 0,
    }
    if not real.is_file():
        info['status'] = 'missing-real'
        return info
    if top.is_symlink():
        if not top.exists():
            info['status'] = 'broken-symlink'
            return info
        try:
            same = top.resolve() == real.resolve()
        except OSError:
            same = False
        info['status'] = 'symlink' if same else 'symlink-other'
        return info
    if top.is_file():
        try:
            same_bytes = (
                top.stat().st_size == real.stat().st_size
                and top.read_bytes() == real.read_bytes()
            )
        except OSError:
            same_bytes = False
        if same_bytes:
            info['status'] = 'duplicate'
            info['action'] = 'dedup-symlink'
            info['savings_bytes'] = top.stat().st_size
        else:
            info['status'] = 'different-files'
        return info
    info['status'] = 'missing-top'
    return info


def _strip_candidates(base: Path) -> List[Path]:
    candidates: List[Path] = []
    for dirpath, _dirnames, filenames in os.walk(base):
        for filename in filenames:
            if filename in {'票易合', '票易合.exe'}:
                continue
            if not (filename.endswith('.so') or filename.endswith('.dylib')):
                continue
            p = Path(dirpath) / filename
            if p.is_symlink():
                continue
            if p.is_file():
                candidates.append(p)
    return sorted(candidates)


def _estimate_strip_savings(candidates: Iterable[Path]) -> Tuple[int, List[Dict[str, Any]]]:
    total = 0
    details: List[Dict[str, Any]] = []
    tmpdir = tempfile.mkdtemp(prefix='prune-strip-estimate-')
    try:
        for index, path in enumerate(candidates):
            out = Path(tmpdir) / f'{index}.out'
            try:
                proc = subprocess.run(
                    ['strip', '-x', '-o', str(out), str(path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=60,
                )
                if proc.returncode == 0 and out.is_file():
                    saved = max(0, path.stat().st_size - out.stat().st_size)
                    total += saved
                    if saved:
                        details.append({
                            'path': str(path),
                            'saved_bytes': saved,
                        })
            except (OSError, subprocess.SubprocessError):
                pass
            finally:
                try:
                    out.unlink()
                except OSError:
                    pass
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    details.sort(key=lambda x: x['saved_bytes'], reverse=True)
    return total, details


def _run_strip(candidates: Iterable[Path]) -> Tuple[int, List[Dict[str, str]]]:
    saved_total = 0
    failures: List[Dict[str, str]] = []
    for path in candidates:
        before = path.stat().st_size
        try:
            proc = subprocess.run(
                ['strip', '-x', str(path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                timeout=60,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            failures.append({'path': str(path), 'error': str(exc)})
            continue
        if proc.returncode != 0:
            failures.append({'path': str(path), 'error': proc.stderr.strip()[:300]})
            continue
        saved_total += max(0, before - path.stat().st_size)
    return saved_total, failures


def _dedup_mupdf(base: Path) -> None:
    top = base / MUPDF_TOP
    real = base / MUPDF_REAL
    if top.is_symlink():
        return
    if top.is_file() and real.is_file():
        top.unlink()
    if not top.exists():
        os.symlink(str(MUPDF_REAL), str(top))


def _cleanup_dangling_symlinks(root: Path) -> List[str]:
    """Remove dangling symlinks created by pruning (e.g. .app Resources aliases)."""
    removed: List[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        for name in list(dirnames) + list(filenames):
            p = Path(dirpath) / name
            if p.is_symlink() and not p.exists():
                try:
                    p.unlink()
                    removed.append(str(p))
                except OSError:
                    pass
                if name in dirnames:
                    try:
                        dirnames.remove(name)
                    except ValueError:
                        pass
    return removed


def _resign_app(app: Path) -> Dict[str, Any]:
    result: Dict[str, Any] = {'attempted': True, 'signed': False, 'verified': False}
    if not shutil.which('codesign'):
        result['error'] = 'codesign 不可用'
        return result
    sign = subprocess.run(
        ['codesign', '--force', '--deep', '--sign', '-', str(app)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    result['sign_output'] = sign.stdout.strip()
    if sign.returncode != 0:
        result['error'] = f'codesign 签名失败 (exit {sign.returncode})'
        return result
    verify = subprocess.run(
        ['codesign', '--verify', '--deep', '--strict', '--verbose=2', str(app)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    result['verify_output'] = verify.stdout.strip()
    result['verified'] = verify.returncode == 0
    result['signed'] = verify.returncode == 0
    if verify.returncode != 0:
        result['error'] = f'codesign 校验失败 (exit {verify.returncode})'
    return result


def process_target(
    target: Path,
    *,
    platform: str,
    dry_run: bool,
    no_prune: bool,
) -> Dict[str, Any]:
    base, kind = resolve_target(target)
    before = entry_bytes(target)
    report: Dict[str, Any] = {
        'target': str(target),
        'kind': kind,
        'base': str(base),
        'before_bytes': before,
        'dry_run': dry_run,
        'disabled': no_prune,
        'errors': [],
        'validation': {},
        'qt': {},
        'mupdf': {},
        'strip': {},
        'codesign': {},
    }

    validation_errors = _validate_required(base)
    report['validation'] = {
        'ok': not validation_errors,
        'errors': validation_errors,
    }
    if validation_errors:
        report['errors'].extend(validation_errors)
        report['after_bytes'] = before
        report['savings_bytes'] = 0
        return report

    qt_targets, qt_notes = _qt_removal_plan(base)
    qt_bytes = sum(entry_bytes(p) for p in qt_targets)
    report['qt'] = {
        'remove': [str(p) for p in qt_targets],
        'remove_labels': qt_notes,
        'removed_count': len(qt_targets),
        'estimated_savings_bytes': qt_bytes,
        'kept_frameworks': QT_REQUIRED_FRAMEWORKS,
        'kept_image_plugins': sorted(QT_KEEP_IMAGE_PLUGINS),
    }

    mupdf = _mupdf_plan(base)
    report['mupdf'] = mupdf

    candidates = _strip_candidates(base)
    report['strip'] = {
        'candidate_count': len(candidates),
        'candidate_bytes': sum(entry_bytes(p) for p in candidates),
    }

    if no_prune:
        report['after_bytes'] = before
        report['savings_bytes'] = 0
        report['strip']['status'] = 'disabled'
        return report

    if dry_run:
        strip_savings, strip_details = _estimate_strip_savings(candidates)
        report['strip'].update({
            'status': 'dry-run',
            'estimated_savings_bytes': strip_savings,
            'top_candidates': strip_details[:10],
        })
        estimated_after = before - qt_bytes - mupdf.get('savings_bytes', 0) - strip_savings
        report['estimated_after_bytes'] = max(0, estimated_after)
        report['savings_bytes'] = max(0, before - estimated_after)
        report['after_bytes'] = before
        return report

    # Actual mutation phase.
    for p in qt_targets:
        try:
            if p.is_symlink() or p.is_file():
                p.unlink()
            elif p.is_dir():
                shutil.rmtree(p)
        except OSError as exc:
            report['errors'].append(f'删除失败 {p}: {exc}')

    if mupdf.get('action') == 'dedup-symlink':
        try:
            _dedup_mupdf(base)
            report['mupdf']['status'] = 'symlink-deduped'
        except OSError as exc:
            report['errors'].append(f'MuPDF 去重失败: {exc}')

    # Remove dangling symlinks left by removed Qt frameworks and .app Resources
    # aliases (PyInstaller mirrors Frameworks entries under Contents/Resources).
    report['dangling_symlinks_removed'] = _cleanup_dangling_symlinks(target)

    # Recompute after removals so we never strip a file that was just deleted.
    candidates = _strip_candidates(base)
    strip_saved, strip_failures = _run_strip(candidates)
    report['strip'].update({
        'status': 'done',
        'candidate_count': len(candidates),
        'candidate_bytes': sum(entry_bytes(p) for p in candidates),
        'stripped_count': len(candidates) - len(strip_failures),
        'saved_bytes': strip_saved,
        'failures': strip_failures[:20],
    })
    if strip_failures:
        report['errors'].append(f'{len(strip_failures)} 个动态库 strip 失败')

    if kind == 'app':
        report['codesign'] = _resign_app(target)
        if not report['codesign'].get('verified'):
            report['errors'].append(report['codesign'].get('error', 'codesign 校验失败'))

    after = entry_bytes(target)
    report['after_bytes'] = after
    report['savings_bytes'] = max(0, before - after)
    return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description='裁剪 macOS PyInstaller 打包产物（低风险）')
    parser.add_argument(
        '--target', '-t', action='append', required=True,
        help='onedir 目录或 .app 路径；可重复传入多个',
    )
    parser.add_argument('--platform', default='macos', choices=['macos'])
    parser.add_argument('--dry-run', action='store_true', help='只输出将删除/将保留/预计节省，不修改产物')
    parser.add_argument(
        '--no-prune', action='store_true',
        help='关闭裁剪（仅校验并输出报告；也可用环境变量 PRUNE_BUNDLE_DISABLED=1）',
    )
    parser.add_argument('--report', help='可选：写入 JSON 报告路径')
    args = parser.parse_args(argv)

    disabled = args.no_prune or _truthy_env('PRUNE_BUNDLE_DISABLED')
    reports: List[Dict[str, Any]] = []
    exit_code = 0
    for raw in args.target:
        target = Path(raw)
        try:
            report = process_target(
                target,
                platform=args.platform,
                dry_run=args.dry_run,
                no_prune=disabled,
            )
        except Exception as exc:  # noqa: BLE001
            report = {
                'target': str(target),
                'errors': [str(exc)],
                'before_bytes': 0,
                'after_bytes': 0,
                'savings_bytes': 0,
            }
        reports.append(report)
        if report.get('errors'):
            exit_code = 1
        before = report.get('before_bytes', 0)
        after = report.get('after_bytes', 0)
        if args.dry_run and 'estimated_after_bytes' in report:
            after = report.get('estimated_after_bytes', after)
        savings = report.get('savings_bytes', 0)
        mode = 'dry-run' if args.dry_run else ('disabled' if disabled else 'applied')
        suffix = 'estimated ' if args.dry_run else ''
        print(
            f'[{mode}] {report.get("target")}: '
            f'{before / 1024 / 1024:.2f} MiB -> {after / 1024 / 1024:.2f} MiB '
            f'({suffix}saved {savings / 1024 / 1024:.2f} MiB)'
        )
        qt = report.get('qt') or {}
        if qt:
            print(f'  Qt: remove {qt.get("removed_count", 0)} items, '
                  f'est. {qt.get("estimated_savings_bytes", 0) / 1024 / 1024:.2f} MiB')
        mupdf = report.get('mupdf') or {}
        if mupdf:
            print(f'  MuPDF: {mupdf.get("status")}')
        strip = report.get('strip') or {}
        if strip:
            print(f'  strip: {strip.get("candidate_count", 0)} candidates, '
                  f'status={strip.get("status", "-")}, '
                  f'saved/est {strip.get("saved_bytes", strip.get("estimated_savings_bytes", 0)) / 1024 / 1024:.2f} MiB')
        for err in report.get('errors') or []:
            print(f'  ERROR: {err}', file=sys.stderr)

    payload = {
        'platform': args.platform,
        'dry_run': args.dry_run,
        'disabled': disabled,
        'targets': reports,
        'total_before_bytes': sum(r.get('before_bytes', 0) for r in reports),
        'total_after_bytes': sum(r.get('after_bytes', 0) for r in reports),
        'total_savings_bytes': sum(r.get('savings_bytes', 0) for r in reports),
    }
    if args.report:
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    return exit_code


if __name__ == '__main__':
    sys.exit(main())
