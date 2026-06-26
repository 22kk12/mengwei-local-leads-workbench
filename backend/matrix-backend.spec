# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules


project_root = Path.cwd()
app_dir = project_root / "app"

datas = collect_data_files("app", include_py_files=False)
for template_path in (app_dir / "templates").glob("*"):
    if template_path.is_file():
        datas.append((str(template_path), "app/templates"))

hiddenimports = []
for package_name in (
    "app.api",
    "app.api.v1",
    "app.api.v1.routes",
    "app.schemas",
    "app.services",
    "app.publisher",
    "app.scraper",
    "app.utils",
):
    hiddenimports.extend(collect_submodules(package_name))

hiddenimports.extend(
    [
        "uvicorn.logging",
        "uvicorn.loops",
        "uvicorn.loops.auto",
        "uvicorn.protocols",
        "uvicorn.protocols.http",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan",
        "uvicorn.lifespan.on",
        "fastapi",
        "pydantic",
        "sqlalchemy",
        "playwright",
        "playwright.async_api",
        "httpx",
        "psutil",
    ]
)

a = Analysis(
    ["app\\desktop_entry.py"],
    pathex=[str(project_root)],
    binaries=[],
    datas=datas,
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
    name="matrix-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
