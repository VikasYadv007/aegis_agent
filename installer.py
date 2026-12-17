"""Compile the tested one-directory application into a per-user MSI."""

from pathlib import Path
import subprocess
import sys
import tempfile
import uuid
from xml.etree import ElementTree as ET

UPGRADE = uuid.UUID("9DF616CA-4B99-4E02-91A6-4483F0529183")
VERSION = "2.6.0"


def author(app):
    wix = ET.Element("Wix", xmlns="http://schemas.microsoft.com/wix/2006/wi")
    add = ET.SubElement
    product = add(
        wix,
        "Product",
        Id=str(uuid.uuid5(UPGRADE, VERSION)),
        Name="Aegis File Organizer",
        Manufacturer="Aegis",
        Version=VERSION,
        Language="1033",
        UpgradeCode=str(UPGRADE),
    )
    add(
        product,
        "Package",
        InstallScope="perUser",
        InstallPrivileges="limited",
        InstallerVersion="500",
        Compressed="yes",
        Platform="x64",
    )
    add(
        product,
        "MajorUpgrade",
        Schedule="afterInstallInitialize",
        DowngradeErrorMessage="A newer Aegis version is already installed.",
    )
    add(product, "MediaTemplate", EmbedCab="yes", CompressionLevel="high")
    add(
        product,
        "Icon",
        Id="AegisIcon",
        SourceFile=str(Path("assets/aegis.ico").resolve()),
    )
    add(product, "Property", Id="ARPPRODUCTICON", Value="AegisIcon")
    add(product, "UIRef", Id="WixUI_Minimal")
    add(
        product,
        "WixVariable",
        Id="WixUILicenseRtf",
        Value=str(Path("installer-info.rtf").resolve()),
    )
    root = add(product, "Directory", Id="TARGETDIR", Name="SourceDir")
    add(root, "Directory", Id="DesktopFolder")
    add(root, "Directory", Id="ProgramMenuFolder")
    local = add(root, "Directory", Id="LocalAppDataFolder")
    programs = add(local, "Directory", Id="ProgramsDir", Name="Programs")
    install = add(programs, "Directory", Id="INSTALLFOLDER", Name="Aegis")
    feature = add(product, "Feature", Id="Organizer", Title="Aegis", Level="1")
    directories = {app: install}
    inventory = {}
    for path in sorted(app.rglob("*")):
        if path.is_symlink() or path.is_junction():
            raise ValueError(f"Unexpected link {path}")
        relative = path.relative_to(app).as_posix().casefold()
        guid = uuid.uuid5(UPGRADE, relative)
        key = guid.hex
        parent = directories[path.parent]
        if path.is_dir():
            directories[path] = add(parent, "Directory", Id="D" + key, Name=path.name)
            continue
        cid = "C" + key
        component = add(parent, "Component", Id=cid, Guid=str(guid), Win64="yes")
        add(
            component,
            "RegistryValue",
            Root="HKCU",
            Key=r"Software\Aegis\Components",
            Name=key,
            Type="integer",
            Value="1",
            KeyPath="yes",
        )
        add(feature, "ComponentRef", Id=cid)
        file = add(component, "File", Id="F" + key, Name=path.name, Source=str(path))
        inventory["F" + key] = path
        if path == app / "Aegis.exe":
            for location in ("DesktopFolder", "ProgramMenuFolder"):
                add(
                    file,
                    "Shortcut",
                    Id="Link" + location,
                    Directory=location,
                    Name="Aegis File Organizer",
                    WorkingDirectory="INSTALLFOLDER",
                    Advertise="no",
                )
            cleanup = component
    for directory in directories.values():
        add(
            cleanup,
            "RemoveFolder",
            Id="Clean" + directory.get("Id"),
            Directory=directory.get("Id"),
            On="uninstall",
        )
    return ET.ElementTree(wix), inventory


def build(release):
    release = Path(release).resolve()
    xml, inventory = author(release / "Aegis")
    tools = Path("build/wix/tools").resolve()
    with tempfile.TemporaryDirectory(dir=Path("build").resolve()) as temp:
        work = Path(temp)
        xml.write(work / "installer.wxs", encoding="utf-8", xml_declaration=True)

        def run(tool, *args):
            subprocess.run(
                [tools / (tool + ".exe"), "-nologo", *args], cwd=work, check=True
            )

        run("candle", "-arch", "x64", "installer.wxs")
        run(
            "light",
            "-sval",
            "-spdb",
            "-ext",
            tools / "WixUIExtension.dll",
            "-out",
            "Aegis.msi",
            "installer.wixobj",
        )
        run("dark", "-sui", "-x", "extract", "Aegis.msi", "-out", "check.wxs")
        for name, path in inventory.items():
            payload = work / "extract" / "File" / name
            if payload.read_bytes() != path.read_bytes():
                raise ValueError(f"MSI payload mismatch for {path}")
        manifest = ET.parse(work / "check.wxs")
        upgrade = manifest.find(".//{*}MajorUpgrade")
        if upgrade is None or not upgrade.get("DowngradeErrorMessage"):
            raise ValueError("Missing major upgrade policy.")
        for element in ("Shortcut", "RegistryValue"):
            if manifest.find(".//{*}" + element) is None:
                raise ValueError(f"Missing installer element {element}")
        (work / "Aegis.msi").replace(release / "Aegis-Setup-x64.msi")
        print(f"Verified {len(inventory)} installer files and upgrade metadata.")


if __name__ == "__main__":
    build(sys.argv[1])
