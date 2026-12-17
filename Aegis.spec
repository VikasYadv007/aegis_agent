from PyInstaller.utils.hooks import (
    collect_data_files,
    copy_metadata,
    collect_dynamic_libs,
    collect_submodules,
)

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=collect_dynamic_libs("pypdfium2_raw"),
    datas=collect_data_files("customtkinter")
    + copy_metadata("google-genai")
    + copy_metadata("pypdfium2")
    + collect_data_files("pypdfium2")
    + collect_data_files("pypdfium2_raw")
    + [("assets/aegis.ico", "assets")],
    hiddenimports=["aegis_app"] + collect_submodules("pypdfium2._helpers"),
    excludes=["matplotlib", "numpy", "pandas", "pytest", "IPython"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Aegis",
    debug=False,
    strip=False,
    upx=False,
    console=False,
    version="version_info.txt",
    icon="assets/aegis.ico",
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="Aegis")
