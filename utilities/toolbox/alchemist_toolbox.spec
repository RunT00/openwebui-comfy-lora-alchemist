# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller --onedir spec for Alchemist Toolbox.
Outputs: dist/alchemist_toolbox/alchemist_toolbox.exe + _internal/
"""

from pathlib import Path

SPEC_DIR = Path(SPECPATH).resolve()
REPO_ROOT = SPEC_DIR.parent.parent
TOOLBOX_SRC = SPEC_DIR / "src"

pathex = [
    str(TOOLBOX_SRC),
    str(REPO_ROOT / "utilities" / "lora_organizer" / "src"),
    str(REPO_ROOT / "utilities" / "model_organizer" / "src"),
    str(REPO_ROOT / "utilities" / "workflow_profile_wizard" / "src"),
    str(REPO_ROOT / "config" / "src"),
]

datas = [
    (str(TOOLBOX_SRC / "web"), "web"),
    (str(REPO_ROOT / "config" / "base_models.default.json"), "defaults"),
    (str(REPO_ROOT / "utilities" / "lora_organizer" / "src" / "categories.default.json"), "defaults"),
]

hiddenimports = [
    "lora_indexer",
    "lora_organizer",
    "model_indexer",
    "model_organizer",
    "wizard",
    "shared_config",
    "webview",
    "webview.platforms.edgechromium",
]

a = Analysis(
    [str(TOOLBOX_SRC / "app.py")],
    pathex=pathex,
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "numpy", "pandas", "PIL"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="alchemist_toolbox",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(SPEC_DIR / "assets" / "alchemist_toolbox.ico"),
    version=str(SPEC_DIR / "version_info.txt"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="alchemist_toolbox",
)
