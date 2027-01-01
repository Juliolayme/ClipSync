# -*- mode: python ; coding: utf-8 -*-
import os
import sys

from PyInstaller.utils.hooks import collect_delvewheel_libs_directory, copy_metadata

# Reading the text on images: Tesseract, what it needs, and all their licences.
reading_datas, reading_binaries = collect_delvewheel_libs_directory('tesserocr')
reading_datas += copy_metadata('tesserocr') + [('tessdata', 'tessdata')]

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=reading_binaries,
    datas=reading_datas,
    hiddenimports=['plyer.platforms.win.notification'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
# What is in there now, and the licences of all of it. The build stops here if one is missing.
sys.path.insert(0, os.path.join(SPECPATH, '..', '..', 'scripts', 'licences'))
import desktop  # noqa: E402
a.datas += desktop.licences(a, os.path.join(SPECPATH, 'build', 'licences.txt'))
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='ClipCascade',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['../../logo/logo.ico'],
)
