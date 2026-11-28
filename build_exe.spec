# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置。

产物名由 src/constants.py 的 APP_NAME + APP_VERSION 拼出，
与《软件开发规范与原则》§5.3 的交付三件命名规则一致，禁止手改产物名。
"""

import sys
from pathlib import Path

APP_DIR = Path(SPECPATH)
sys.path.insert(0, str(APP_DIR))

from src.constants import APP_FILE_STEM, APP_VERSION  # noqa: E402

EXE_BASENAME = f"{APP_FILE_STEM}_v{APP_VERSION}"

EXCLUDES = [
    "numpy", "tkinter", "PIL", "matplotlib", "pandas", "scipy", "pytest",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.QtQuick3D",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DAnimation",
    "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtGraphs",
    "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtDesigner",
    "PySide6.QtBluetooth", "PySide6.QtNfc",
    "PySide6.QtPositioning", "PySide6.QtLocation",
    "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtSerialBus",
    "PySide6.QtWebSockets", "PySide6.QtWebChannel", "PySide6.QtHelp",
    "PySide6.QtSpatialAudio", "PySide6.QtTextToSpeech", "PySide6.QtScxml",
    "PySide6.QtStateMachine", "PySide6.QtRemoteObjects",
]

a = Analysis(
    [str(APP_DIR / "main.py")],
    pathex=[str(APP_DIR)],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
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
    name=EXE_BASENAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(APP_DIR / "assets" / "app.ico"),
)
