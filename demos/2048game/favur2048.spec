# -*- mode: python ; coding: utf-8 -*-
"""Maintained PyInstaller 6.x spec for favur2048 (Phase 6 Sprint 1 Task 2).

Bundle-mode selector: BUNDLE_MODE read from the spec execution environment at
spec-evaluation time via os.environ.get('BUNDLE_MODE', 'onedir'); default is
'onedir'. Set BUNDLE_MODE=onefile to reproduce the onefile layout from this
same single spec file.

Branches:
- onedir (default): EXE with exclude_binaries=True plus COLLECT gathering
  exe + binaries + datas under folder name 'favur2048'.
- onefile (BUNDLE_MODE=onefile): EXE with exclude_binaries=False and no
  COLLECT block.

Unrecognised selector values fall back to the onedir default.

Zero-asset justification: the game draws programmatically (no image, font, or
data files loaded), so datas is intentionally empty. Any future discovered
data entry is pinned here at build time per SpecContract.

Scope note (Sprint 2 Task 1, 2026-10-10, Windows AMD64): onedir bundle built
via this spec (BUNDLE_MODE unset = onedir) -- dist/favur2048/favur2048.exe
present; warnings build/favur2048/warn-favur2048.txt (224 lines) inspected,
all non-actionable (missing-module stdlib/optional + no pkg_resources API);
datas stays [] (zero-asset), hiddenimports unchanged (12 pins).

Scope note (Sprint 2 Task 2, 2026-10-10, Windows AMD64): onefile built
alongside onedir via BUNDLE_MODE=onefile -- dist/favur2048.exe (28.5MB)
present with dist/favur2048/favur2048.exe intact; warnings
build/favur2048/warn-favur2048.txt (224 lines) inspected, 0 actionable;
datas stays [] (zero-asset), hiddenimports unchanged (12 pins); both
formats reproduce from this single spec.
"""

import os

block_cipher = None

# Zero-asset justification: programmatic drawing only -- no image or font or
# data files exist, so datas stays an empty list.
a = Analysis(
    ['src/game/main.py'],
    pathex=['.'],
    binaries=[],
    datas=[],
    hiddenimports=[
        'src.game.main',
        'src.game.app',
        'src.game.board',
        'src.game.rules',
        'src.game.score',
        'src.game.history',
        'src.game.achievements',
        'src.game.twist',
        'src.game.rendering',
        'src.game.palette',
        'pygame',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

BUNDLE_MODE = os.environ.get('BUNDLE_MODE', 'onedir')
if BUNDLE_MODE not in ('onedir', 'onefile'):
    # Fallback: unrecognised selector values use the onedir default.
    BUNDLE_MODE = 'onedir'

if BUNDLE_MODE == 'onefile':
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        exclude_binaries=False,
        name='favur2048',
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=True,
        console=True,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name='favur2048',
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=True,
        console=True,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=True,
        upx_exclude=[],
        name='favur2048',
    )
