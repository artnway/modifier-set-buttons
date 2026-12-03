"""Install and remove Modifier Set Buttons from the current Max profile."""

import hashlib
import importlib.util
import json
from pathlib import Path
import runpy
import sys

import pymxs
import qtmax


ROOT = Path(__file__).resolve().parent
# The running installation can have an older copy of this module in sys.modules.
qt_spec = importlib.util.spec_from_file_location("_modifier_set_installer_qt", ROOT / "modifier_set_qt.py")
qt = importlib.util.module_from_spec(qt_spec)
qt_spec.loader.exec_module(qt)
QtCore, QtGui, QtWidgets = qt.QtCore, qt.QtGui, qt.QtWidgets

NAME = "Modifier Set Buttons"
FOLDER = "Modifier_Set_Buttons"
AUTHOR_FOLDER = "Artnway"
MARKER = ".modifier-set-buttons.json"
MACRO_FILE = "Artnway Scripts-ModifierSetButtons.mcr"
LEGACY_MACRO_FILE = "RUST Script-ModifierSetButtons.mcr"
STARTUP_FILE = "Artnway_ModifierSetButtons_Startup.ms"
LEGACY_PROGRAM_FILES = ("Launch.ms", "Launch.py", "modifier_buttons.py", "modifier_set_icon_picker.py", "modifier_set_qt.py")
ICON_FILE = "stretch-horizontal.svg"
PROGRAM_FILES = (*LEGACY_PROGRAM_FILES, ICON_FILE, "LUCIDE-LICENSE.txt")
ICON_COLORS = {"Dark": "#eeeeee", "Light": "#242424"}
MACRO = b'''macroScript ModifierSetButtons category:"Artnway Scripts" buttonText:"Modifier Set Buttons" toolTip:"Modifier Set Buttons" iconName:"Artnway/ModifierSetButtons" autoUndoEnabled:false
(
    fn launcher = (getDir #userScripts) + "/Artnway/Modifier_Set_Buttons/Launch.ms"
    on isVisible return doesFileExist (launcher())
    on isEnabled return doesFileExist (launcher())
    on execute do (if doesFileExist (launcher()) do fileIn (launcher()))
)
'''.replace(b"\n", b"\r\n")
VERSION = (ROOT / "version.txt").read_text(encoding="utf-8").strip()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def checked_child(parent, name):
    child = parent / name
    if child.is_symlink() or child.resolve() != child:
        raise OSError("Unsafe installation path: " + str(child))
    return child


def write_file(path, data):
    if data is None:
        if path.exists():
            path.unlink()
        return
    output = QtCore.QSaveFile(str(path))
    if not output.open(QtCore.QIODevice.WriteOnly):
        raise OSError(output.errorString())
    if output.write(data) != len(data):
        output.cancelWriting()
        raise OSError(output.errorString())
    if not output.commit():
        raise OSError(output.errorString())


def apply_files(changes, complete=None):
    before = {path: path.read_bytes() if path.exists() else None for path in changes}
    written = []
    try:
        for path, data in changes.items():
            if before[path] != data:
                write_file(path, data)
                written.append(path)
        if complete is not None:
            complete()
    except Exception:
        for path in reversed(written):
            write_file(path, before[path])
        raise


class InstallLocation:
    def __init__(self, scripts, macros, macro_file, icons=None, startup=None):
        self.target = checked_child(scripts, FOLDER)
        self.marker = checked_child(self.target, MARKER)
        self.macro = checked_child(macros, macro_file)
        self.startup = checked_child(startup, STARTUP_FILE) if startup is not None else None
        self.program_files = PROGRAM_FILES if icons is not None else LEGACY_PROGRAM_FILES
        self.icon_files = {}
        if icons is not None:
            for theme in ICON_COLORS:
                folder = checked_child(checked_child(icons, theme), AUTHOR_FOLDER)
                for size in qt.ICON_SIZES:
                    name = "ModifierSetButtons_{}.png".format(size)
                    self.icon_files[theme + "/" + name] = checked_child(folder, name)

    def state(self):
        if not self.marker.exists():
            return None
        data = json.loads(self.marker.read_text(encoding="utf-8"))
        if (not isinstance(data, dict) or data.get("product") != FOLDER
                or not isinstance(data.get("version"), str) or not isinstance(data.get("files"), dict)):
            raise ValueError("The installation record could not be read.")
        return data

    def owned_files(self, state):
        files = {name: checked_child(self.target, name) for name in self.program_files}
        files[self.macro.name] = self.macro
        if self.startup is not None:
            files[self.startup.name] = self.startup
        files.update(self.icon_files)
        hashes = state["files"] if state else {}
        for name, path in files.items():
            if not path.exists():
                continue
            data = path.read_bytes()
            expected = hashes.get(name)
            if digest(data) == expected:
                continue
            if path == self.macro:
                # Max can rewrite registered macros with Windows line endings.
                lf = data.replace(b"\r\n", b"\n")
                if expected in (digest(lf), digest(lf.replace(b"\n", b"\r\n"))):
                    continue
            raise OSError("A file was changed outside the installer: " + path.name)
        return files

    def removals(self):
        state = self.state()
        if state is None:
            return {}
        return {path: None for path in (*self.owned_files(state).values(), self.marker)}

    def remove_empty_folder(self):
        if self.target.is_dir() and not any(self.target.iterdir()):
            self.target.rmdir()


class Installation:
    def __init__(self):
        rt = pymxs.runtime
        scripts = Path(str(rt.getDir(rt.Name("userScripts")))).resolve()
        macros = Path(str(rt.getDir(rt.Name("userMacros")))).resolve()
        icons = Path(str(rt.getDir(rt.Name("userIcons")))).resolve()
        startup = Path(str(rt.getDir(rt.Name("userStartupScripts")))).resolve()
        self.current = InstallLocation(checked_child(scripts, AUTHOR_FOLDER), macros, MACRO_FILE, icons, startup)
        self.legacy = InstallLocation(scripts, macros, LEGACY_MACRO_FILE)

    def state(self):
        return self.current.state() or self.legacy.state()

    def install(self):
        current = self.current
        paths = current.owned_files(current.state())
        changes = self.legacy.removals()
        content = {name: (ROOT / name).read_bytes() for name in PROGRAM_FILES}
        content[MACRO_FILE] = MACRO
        content[STARTUP_FILE] = (ROOT / STARTUP_FILE).read_bytes()
        for theme, color in ICON_COLORS.items():
            for size in qt.ICON_SIZES:
                image = qt.icon_image(content[ICON_FILE], QtGui.QColor(color), size)
                buffer = QtCore.QBuffer()
                if not buffer.open(QtCore.QIODevice.WriteOnly) or not image.save(buffer, "PNG"):
                    raise OSError("Could not encode the toolbar icon.")
                content["{}/ModifierSetButtons_{}.png".format(theme, size)] = bytes(buffer.data())
        record = {"product": FOLDER, "version": VERSION, "files": {name: digest(data) for name, data in content.items()}}
        changes.update({paths[name]: data for name, data in content.items()})
        changes[current.marker] = json.dumps(record, indent=2).encode("utf-8")
        current.target.mkdir(parents=True, exist_ok=True)
        current.macro.parent.mkdir(parents=True, exist_ok=True)
        current.startup.parent.mkdir(parents=True, exist_ok=True)
        for path in current.icon_files.values():
            path.parent.mkdir(parents=True, exist_ok=True)
        apply_files(changes, lambda: pymxs.runtime.fileIn(str(current.macro)))
        pymxs.runtime.updateToolbarButtons()
        if self.legacy.marker in changes:
            self.legacy.remove_empty_folder()
        runpy.run_path(str(current.target / "Launch.py"), init_globals={"_enable_modifier_buttons": True})

    def uninstall(self):
        locations = (self.current, self.legacy)
        changes = {}
        for location in locations:
            changes.update(location.removals())
        if not changes:
            return
        targets = {location.target for location in locations if location.marker in changes}
        active = sys.modules.get("modifier_buttons")
        if active is not None and Path(active.__file__).resolve().parent in targets:
            controller = active.current_controller()
            if controller is not None:
                controller.stop()
        apply_files(changes)
        pymxs.runtime.updateToolbarButtons()
        for location in locations:
            if location.target in targets:
                location.remove_empty_folder()
        for name in ("modifier_buttons", "modifier_set_icon_picker", "modifier_set_qt"):
            module = sys.modules.get(name)
            if module is not None and Path(module.__file__).resolve().parent in targets:
                del sys.modules[name]


class InstallerDialog(QtWidgets.QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("ModifierSetButtonsInstaller")
        self.setWindowTitle("Setup")
        self.setWindowIcon(qt.window_icon((ROOT / ICON_FILE).read_bytes(), self.palette().color(QtGui.QPalette.WindowText)))
        self.setMinimumWidth(380)
        self.installation = Installation()

        logo = (ROOT / "logo.svg").read_bytes()
        self.logo = qt.QSvgRenderer(QtCore.QByteArray(logo.replace(b"<path ", b'<path fill="#000000" ')))
        self.logo.setViewBox(QtCore.QRectF(0, 317.2, 1080, 445.6))

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(22, 13, 22, 16)
        layout.setSpacing(0)

        title = QtWidgets.QLabel(NAME)
        font = title.font()
        font.setPointSizeF(font.pointSizeF() + 5)
        font.setWeight(QtGui.QFont.DemiBold)
        title.setFont(font)
        title.setMinimumHeight(30)
        layout.addWidget(title)
        layout.addSpacing(7)

        self.status = QtWidgets.QLabel()
        self.status.setTextFormat(QtCore.Qt.PlainText)
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(20)
        self.status.setStyleSheet("color: " + self.shade(0.75))
        layout.addWidget(self.status)
        layout.addSpacing(16)

        actions = QtWidgets.QHBoxLayout()
        actions.setSpacing(8)
        self.install_button = QtWidgets.QPushButton("Install")
        self.install_button.setObjectName("InstallModifierSetButtons")
        self.install_button.clicked.connect(self.install)
        self.remove_button = QtWidgets.QPushButton("Uninstall")
        self.remove_button.setObjectName("UninstallModifierSetButtons")
        self.remove_button.setAutoDefault(False)
        self.remove_button.clicked.connect(self.uninstall)
        for button, emphasis in ((self.install_button, 0.17), (self.remove_button, 0.055)):
            button.setMinimumHeight(33)
            button.setStyleSheet(
                "QPushButton { background: %s; border: 1px solid %s; border-radius: 4px; color: %s; }"
                "QPushButton:hover { background: %s; }"
                "QPushButton:pressed { background: %s; }"
                "QPushButton:focus { border-color: %s; }"
                "QPushButton:disabled { background: %s; border-color: %s; color: %s; }"
                % (self.shade(emphasis), self.shade(emphasis + 0.09), self.shade(0.94),
                   self.shade(emphasis + 0.06), self.shade(max(0, emphasis - 0.04)), self.shade(0.58),
                   self.shade(0.025), self.shade(0.075), self.shade(0.48))
            )
            actions.addWidget(button, 1)
        layout.addLayout(actions)
        layout.addSpacing(12)

        footer = QtWidgets.QHBoxLayout()
        author = QtWidgets.QLabel('<a href="https://t.me/artnwayclub">ARTNWAY</a>')
        author.setTextInteractionFlags(QtCore.Qt.TextBrowserInteraction)
        author.setFocusPolicy(QtCore.Qt.TabFocus)
        author.setOpenExternalLinks(True)
        author.setMinimumHeight(20)
        footer.addWidget(author)
        footer.addStretch()
        self.preset_note = QtWidgets.QLabel("Presets are kept")
        self.preset_note.setStyleSheet("color: " + self.shade(0.65))
        footer.addWidget(self.preset_note)
        layout.addLayout(footer)
        self.refresh()
        self.install_button.setDefault(True)
        self.install_button.setFocus()

    def shade(self, amount):
        palette = self.palette()
        background = palette.color(QtGui.QPalette.Window)
        foreground = palette.color(QtGui.QPalette.WindowText)
        channels = (background.redF(), background.greenF(), background.blueF())
        text = (foreground.redF(), foreground.greenF(), foreground.blueF())
        return QtGui.QColor.fromRgbF(*(base + (target - base) * amount for base, target in zip(channels, text))).name()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QtGui.QPainter(self)
        source = self.logo.viewBoxF()
        width = self.height() * source.width() / source.height()
        left = -3 if width > self.width() else (self.width() - width) / 2
        painter.setOpacity(0.05)
        self.logo.render(painter, QtCore.QRectF(left, 0, width, self.height()))

    def refresh(self, message=None):
        try:
            installed = self.installation.state()
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
            self.install_button.setEnabled(False)
            self.remove_button.setEnabled(False)
            self.preset_note.hide()
            return
        self.install_button.setEnabled(True)
        self.install_button.setText("Update" if installed else "Install")
        self.remove_button.setEnabled(installed is not None)
        self.preset_note.setVisible(installed is not None)
        if message is None:
            message = "Installed " + installed["version"] if installed else "Version " + VERSION + " · 3ds Max 2021–2027"
            if installed and installed["version"] != VERSION:
                message += " · Package " + VERSION
        self.status.setText(message)

    def install(self):
        try:
            self.installation.install()
            self.refresh("Version " + VERSION + " installed.")
        except Exception as error:
            QtWidgets.QMessageBox.warning(self, NAME, str(error))
            self.refresh()

    def uninstall(self):
        try:
            self.installation.uninstall()
            self.refresh("Uninstalled. Presets kept. Restart Max to clear the command.")
        except Exception as error:
            QtWidgets.QMessageBox.warning(self, NAME, str(error))
            self.refresh()


if __name__ == "__main__":
    dialog = InstallerDialog(qtmax.GetQMaxMainWindow())
    qtmax.DisableMaxAcceleratorsOnFocus(dialog, True)
    qt.execute(dialog)
    dialog.deleteLater()
