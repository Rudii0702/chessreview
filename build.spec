# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: one self-contained ChessReview.exe."""
import os

from PyInstaller.utils.hooks import collect_data_files

ROOT = os.path.abspath(os.getcwd())
APP = os.path.join(ROOT, "app")
ENGINE_DIR = os.path.join(ROOT, "vendor", "stockfish")

engine_bins = [
    os.path.join(ENGINE_DIR, name)
    for name in os.listdir(ENGINE_DIR)
    if name.lower().endswith(".exe")
] if os.path.isdir(ENGINE_DIR) else []

datas = [
    (os.path.join(APP, "assets"), "assets"),
]
# The UI opens in a WebView2 window (pywebview over pythonnet), so the .NET
# runtime shim and WebView2 interop assemblies have to travel with the exe.
datas += collect_data_files("pythonnet")
datas += collect_data_files("webview", subdir="lib")
for binary in engine_bins:
    datas.append((binary, "engine"))

a = Analysis(
    [os.path.join(APP, "main.py")],
    pathex=[APP],
    binaries=[],
    datas=datas,
    hiddenimports=["chess", "chess.pgn", "chess.engine", "chess.polyglot",
                   "webview", "webview.platforms.winforms",
                   "webview.platforms.edgechromium", "clr"],
    hookspath=[],
    runtime_hooks=[],
    # distutils/setuptools are pulled in by pythonnet during analysis, so they
    # cannot be excluded here.
    excludes=["tkinter", "unittest", "pydoc_data", "test"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="ChessReview",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    icon=os.path.join(APP, "assets", "icon.ico"),
)

app = BUNDLE(exe, name="ChessReview.app", bundle_identifier=None) if False else None
