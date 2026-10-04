# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for MaintenanceTool. Use build.ps1 (it sets MT_BUILD_MODE=onefile|onedir).
import os
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)

ROOT = Path(SPECPATH)
sys.path.insert(0, str(ROOT / "src"))
MODE = os.environ.get("MT_BUILD_MODE", "onefile")
VERSION = re.search(r'__version__ = "([^"]+)"', (ROOT / "src/maintenance_tool/__init__.py").read_text()).group(1)
numbers = tuple(int(x) for x in VERSION.split(".")) + (0,) * (4 - len(VERSION.split(".")))

version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("CompanyName", "Internal IT"),
            StringStruct("FileDescription", "Network Maintenance Tool (screenshots and configuration backup)"),
            StringStruct("FileVersion", VERSION),
            StringStruct("InternalName", "MaintenanceTool"),
            StringStruct("OriginalFilename", "MaintenanceTool.exe"),
            StringStruct("ProductName", "Network Maintenance Tool"),
            StringStruct("ProductVersion", VERSION),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ],
)

datas = collect_data_files("maintenance_tool", includes=["**/*.yaml"])
hiddenimports = collect_submodules("maintenance_tool", filter=lambda name: "_template" not in name)

a = Analysis(
    [str(ROOT / "src/maintenance_tool/__main__.py")],
    pathex=[str(ROOT / "src")],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "cryptography", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtNetwork",
              "PySide6.QtWebEngineCore", "PySide6.QtMultimedia", "PySide6.QtSql", "PySide6.QtDesigner"],
    noarchive=False,
)
pyz = PYZ(a.pure)
icon = str(ROOT / "assets/app.ico") if (ROOT / "assets/app.ico").exists() else None

if MODE == "onedir":
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="MaintenanceTool", console=False, icon=icon,
              version=version_info, upx=False)
    coll = COLLECT(exe, a.binaries, a.datas, name="MaintenanceTool", upx=False)
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="MaintenanceTool", console=False, icon=icon,
              version=version_info, upx=False, runtime_tmpdir=None)
