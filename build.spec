# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: one self-contained ChessReview.exe."""
import hashlib
import lzma
import os
import shutil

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
# The engine travels xz-compressed. A one-file build writes every bundled file
# into a temp folder before Python starts, so shipping 99 MB of Stockfish raw
# cost ~1.2 s of every single launch. engine_find.ensure_engine() decompresses
# this once, on the first review. The archive is reused until the binary changes.
engine_xz = os.path.join(ENGINE_DIR, "stockfish.xz")
if engine_bins:
    # Newest wins: a leftover binary from an older fetch must not be bundled.
    engine_bin = max(engine_bins, key=os.path.getmtime)
    if not os.path.isfile(engine_xz) or os.path.getmtime(engine_xz) < os.path.getmtime(engine_bin):
        part = engine_xz + ".part"
        with open(engine_bin, "rb") as src, lzma.open(part, "wb", preset=6) as out:
            shutil.copyfileobj(src, out, 1 << 20)
        os.replace(part, engine_xz)
    # The digest is the archive's identity at runtime, so an update that ships
    # the same Stockfish does not re-unpack it (engine_find.payload_id).
    digest = hashlib.sha256()
    with open(engine_xz, "rb") as src:
        for chunk in iter(lambda: src.read(1 << 20), b""):
            digest.update(chunk)
    with open(engine_xz + ".id", "w", encoding="utf-8") as fh:
        fh.write(digest.hexdigest())
    datas.append((engine_xz, "engine"))
    datas.append((engine_xz + ".id", "engine"))
# The UI opens in a WebView2 window (pywebview over pythonnet), so the .NET
# runtime shim and WebView2 interop assemblies have to travel with the exe.
datas += collect_data_files("pythonnet")
datas += collect_data_files("webview", subdir="lib")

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
