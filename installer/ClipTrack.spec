# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent

datas = [
    (str(ROOT / "frontend" / "dist"), "frontend/dist"),
    (str(ROOT / "assets"), "assets"),
    (str(ROOT / "VERSION"), "."),
    (str(ROOT / "backend" / "cliptrack" / "alembic.ini"), "cliptrack"),
    (str(ROOT / "backend" / "cliptrack" / "alembic"), "cliptrack/alembic"),
]
datas += collect_data_files("tzdata")
datas += collect_data_files("winotify")
datas += collect_data_files("curl_cffi")

hiddenimports = (
    collect_submodules("cliptrack")
    + collect_submodules("apscheduler")
    + collect_submodules("uvicorn")
    + collect_submodules("keyring.backends")
    + collect_submodules("curl_cffi")
    + collect_submodules("websockets")
    + collect_submodules("openpyxl")
    + ["pystray._win32", "win32timezone", "clr", "pythonnet", "webview.platforms.edgechromium"]
)

a = Analysis(
    [str(ROOT / "backend" / "run_desktop.py")],
    pathex=[str(ROOT / "backend")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["playwright", "pytest", "mypy", "ruff", "tkinter"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ClipTrack",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ROOT / "assets" / "icon.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ClipTrack",
)
