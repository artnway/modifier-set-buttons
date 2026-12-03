"""Build the Modifier Set Buttons installer using only the Python standard library."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parent
INSTALLER = ROOT / "installer"
PROGRAM_FILES = (
    "Launch.ms", "Launch.py", "modifier_buttons.py", "modifier_set_icon_picker.py", "modifier_set_qt.py",
    "stretch-horizontal.svg", "LUCIDE-LICENSE.txt",
)


def build():
    version = (INSTALLER / "version.txt").read_text(encoding="utf-8").strip()
    output = ROOT / "dist" / ("Modifier_Set_Buttons_" + version + ".mzp")
    output.parent.mkdir(exist_ok=True)
    entries = [INSTALLER / name for name in (
        "mzp.run", "install.ms", "installer.py", "version.txt", "logo.svg", "Artnway_ModifierSetButtons_Startup.ms",
    )]
    entries.extend(ROOT / name for name in PROGRAM_FILES)
    with ZipFile(output, "w") as archive:
        for path in entries:
            archive.writestr(ZipInfo(path.name), path.read_bytes(), compress_type=ZIP_DEFLATED)
    with ZipFile(output.with_suffix(".zip"), "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(ZipInfo(output.name), output.read_bytes(), compress_type=ZIP_DEFLATED)
    return output


if __name__ == "__main__":
    print(build())
