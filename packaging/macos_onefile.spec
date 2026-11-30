# -*- mode: python ; coding: utf-8 -*-
# One dependency-free macOS starter: Python 3, PyUSB, libusb, ffmpeg, adb,
# the compiled ScreenCaptureKit helper and the on-goggles Eyepiece receiver.
# Build from the repo root: bash scripts/build_macos_bundle.sh
# Part of Shramko Goggles Link (AGPL-3.0-or-later).
import os
from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, '..'))
TOOLS = os.environ.get('SHRAMKO_MACOS_TOOLS') or os.path.join(ROOT, 'work', 'macos-tools')
FFMPEG = os.path.join(TOOLS, 'ffmpeg')
ADB = os.path.join(TOOLS, 'adb')
LIBUSB = os.path.join(TOOLS, 'libusb-1.0.0.dylib')
HELPER = os.path.join(TOOLS, 'native-capture')

for required in (FFMPEG, ADB, LIBUSB, HELPER):
    if not os.path.isfile(required):
        raise SystemExit('Missing bundled tool: %s (see scripts/build_macos_bundle.sh)' % required)

hiddenimports = [
    '_paths', 'goggles_usb', 'deploy_goggles3', 'duml', 'macos_pnp',
    'eyepiece_pc', 'ep_protocol', 'annexb',
    'usb', 'usb.backend.libusb1', 'usb.backend.libusb0',
]
hiddenimports += collect_submodules('usb')

a = Analysis(
    [os.path.join(ROOT, 'shramko_goggles_link.py')],
    pathex=[os.path.join(ROOT, 'orchestrator'), os.path.join(ROOT, 'eyepiece-pc')],
    binaries=[(FFMPEG, '.'), (ADB, '.'), (HELPER, '.')],
    datas=[
        (os.path.join(ROOT, 'goggles-mods', 'dist'), 'goggles-mods/dist'),
        (LIBUSB, '.'),
        (os.path.join(ROOT, 'Goggles-3-Einstellungen.txt'), '.'),
        (os.path.join(ROOT, 'LICENSE'), '.'),
        (os.path.join(ROOT, 'NOTICE'), '.'),
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='Goggles-3-Stream',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
