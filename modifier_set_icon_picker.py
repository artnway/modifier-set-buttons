"""Search Max's icon resources and load custom image files."""

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from math import ceil
from pathlib import Path
import re

from modifier_set_qt import QtCore, QtGui, QtWidgets


IMAGE_EXTENSIONS = ["*.png", "*.svg", "*.ico"]
SIZE_SUFFIX = re.compile(r"(.+?)_(\d+)(?:@(\d+(?:\.\d+)?)x)?")
SIZED_ATLAS = re.compile(r"(.+?)_(\d+)i\.bmp$", re.IGNORECASE)


def image_files(root, extensions):
    iterator = QtCore.QDirIterator(
        str(root), extensions, QtCore.QDir.Files,
        QtCore.QDirIterator.Subdirectories,
    )
    while iterator.hasNext():
        yield iterator.next()


def image_group(root, prefix="", exclude=()):
    icons = {}
    root = str(root).replace("\\", "/").rstrip("/") + "/"
    for path in image_files(root, IMAGE_EXTENSIONS):
        if path.startswith(exclude):
            continue
        name = path[len(root):].rsplit(".", 1)[0]
        size = 0
        scale = 1.0
        match = SIZE_SUFFIX.fullmatch(name)
        if match:
            name, size, scale = match[1], int(match[2]), float(match[3] or 1)
        icons.setdefault(prefix + name, []).append((path, size, scale))
    return {name: tuple(images) for name, images in icons.items()}


def atlas_group(directory, prefix):
    best = {}
    for path in image_files(directory, ["*.bmp"]):
        file = Path(path)
        match = SIZED_ATLAS.fullmatch(file.name)
        if match:
            name, size = match[1], int(match[2])
        elif file.name.casefold().endswith("_i.bmp"):
            name, size = file.stem[:-2], 0
        else:
            continue
        dimensions = QtGui.QImageReader(path).size()
        cell = size or dimensions.height()
        if not dimensions.isValid() or cell <= 0 or cell > 512 or dimensions.height() < cell:
            continue
        count = dimensions.width() // cell
        if count == 0:
            continue
        key = file.parent.relative_to(directory).joinpath(name).as_posix()
        alpha = file.with_name(file.stem[:-1] + "a" + file.suffix)
        previous = best.get(key)
        if previous is None or cell > previous[2]:
            best[key] = (path, str(alpha) if alpha.is_file() else "", cell, count)
    return {
        f"{prefix}{name}/{index + 1}": (path, alpha, cell, index)
        for name, (path, alpha, cell, count) in best.items()
        for index in range(count)
    }


@lru_cache(maxsize=4)
def theme_icon_root(ui_directory, theme):
    collection = Path(ui_directory) / f"Icons{theme}.rcc"
    root = f"/ModifierSetButtons/{theme}"
    if QtCore.QDir(":" + root).exists() or QtCore.QResource.registerResource(str(collection), root):
        return ":" + root
    return ""


@lru_cache(maxsize=4)
def main_ui_images(ui_directory, theme):
    root = theme_icon_root(ui_directory, theme)
    if root:
        return image_group(root + "/MainUI", "MainUI/")
    return {}


@lru_cache(maxsize=4)
def image_catalog(ui_directory, theme, user_directory=""):
    ui = Path(ui_directory)
    other_theme = "Light" if theme == "Dark" else "Dark"
    images = image_group(":/", exclude=(
        ":/qt-project.org/", ":/qt/", ":/ModifierSetButtons/", ":/PieMenuEditorResources/",
    ))
    for variant in (other_theme, theme):
        folder = ui / f"Icons{variant}"
        images.update(image_group(folder))
        images.update(image_group(ui / "icons" / variant.lower()))
        root = theme_icon_root(ui_directory, variant)
        if root:
            images.update(image_group(root))
    if user_directory and Path(user_directory).is_dir():
        images.update(image_group(user_directory, "User/"))
    return images


@lru_cache(maxsize=4)
def atlas_catalog(ui_directory, theme, user_directory=""):
    ui = Path(ui_directory)
    other_theme = "Light" if theme == "Dark" else "Dark"
    atlases = {}
    for variant in (other_theme, theme):
        atlases.update(atlas_group(ui / f"Icons{variant}", "Legacy/"))
    if user_directory and Path(user_directory).is_dir():
        atlases.update(atlas_group(Path(user_directory), "User/Legacy/"))
    return atlases


def catalog(ui_directory, theme, user_directory=""):
    return image_catalog(ui_directory, theme, user_directory), atlas_catalog(ui_directory, theme, user_directory)


def icon_name_key(name):
    return "".join(character for character in name.casefold() if character.isalnum())


@lru_cache(maxsize=4)
def modifier_icon_index(ui_directory, theme, user_directory="", main_ui_only=False):
    images = main_ui_images(ui_directory, theme) if main_ui_only else image_catalog(ui_directory, theme, user_directory)

    def priority(path):
        lower = path.casefold()
        return (
            0 if lower.startswith("mainui/") else
            1 if "/mainui/" in lower else
            3 if lower.startswith(("legacy/", "user/")) else 2,
            lower,
        )

    index = {}
    for path in sorted(images, key=priority):
        key = icon_name_key(path.rsplit("/", 1)[-1])
        if key:
            index.setdefault(key, "max:" + path)
    return index


@lru_cache(maxsize=32)
def load_atlas(path, alpha_path):
    image = QtGui.QImage(path)
    if alpha_path:
        alpha = QtGui.QImage(alpha_path)
        if not alpha.isNull() and alpha.size() == image.size():
            image.setAlphaChannel(alpha)
    return image


def load_icon(reference, ui_directory, theme, user_directory=""):
    if not reference:
        return QtGui.QIcon()
    if not reference.startswith("max:"):
        return QtGui.QIcon(reference)
    name = reference[4:]
    if name.startswith(("Legacy/", "User/Legacy/")):
        atlas = atlas_catalog(ui_directory, theme, user_directory).get(name)
        if atlas:
            path, alpha, cell, index = atlas
            icon = load_atlas(path, alpha).copy(index * cell, 0, cell, cell)
            return QtGui.QIcon(QtGui.QPixmap.fromImage(icon))
    variants = main_ui_images(ui_directory, theme).get(name) if name.startswith("MainUI/") else None
    if variants is None:
        variants = image_catalog(ui_directory, theme, user_directory).get(name, ())
    icon = QtGui.QIcon()
    for path, size, scale in variants:
        if not size:
            return QtGui.QIcon(path)
        pixmap = QtGui.QPixmap(path)
        if not pixmap.isNull():
            pixmap.setDevicePixelRatio(scale)
            icon.addPixmap(pixmap)
    return icon


def read_thumbnails(entries, pixels):
    target = QtCore.QSize(pixels, pixels)
    thumbnails = {}
    for name, atlas, variants in entries:
        if atlas:
            path, alpha, cell, index = atlas
            image = load_atlas(path, alpha).copy(index * cell, 0, cell, cell)
        else:
            # Prefer vector assets and the smallest raster that meets the requested resolution.
            path, _, _ = min(variants, key=lambda variant: (
                not variant[0].lower().endswith(".svg"),
                variant[1] * variant[2] < pixels, abs(variant[1] * variant[2] - pixels),
            ))
            reader = QtGui.QImageReader(path)
            size = reader.size()
            if size.isValid():
                reader.setScaledSize(size.scaled(target, QtCore.Qt.KeepAspectRatio))
            image = reader.read()
        if not image.isNull() and image.size() != target:
            image = image.scaled(
                target, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation
            )
        thumbnails[name] = image
    return thumbnails


class IconResults(QtCore.QAbstractListModel):
    thumbnailsReady = QtCore.Signal(object)

    def __init__(self, ui_directory, theme, user_directory, parent):
        super().__init__(parent)
        self.images, self.atlases = catalog(ui_directory, theme, user_directory)
        self.names = sorted(self.images.keys() | self.atlases.keys(), key=str.casefold)
        self.matches = []
        self.match_rows = {}
        self.grid = False
        self.dpr = parent.devicePixelRatioF()
        self.pixels = ceil(28 * self.dpr)
        blank = QtGui.QPixmap(self.pixels, self.pixels)
        blank.setDevicePixelRatio(self.dpr)
        blank.fill(QtCore.Qt.transparent)
        self.placeholder = QtGui.QIcon(blank)
        self.cached = OrderedDict()
        self.pending = OrderedDict()
        self.active = set()
        self.batch = None
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ModifierIcons")
        self.pump = QtCore.QTimer(self, interval=16)
        self.pump.timeout.connect(self.load_pending)

    def filter(self, query):
        words = query.casefold().split()
        self.beginResetModel()
        self.pending.clear()
        self.matches = [name for name in self.names if all(word in name.casefold() for word in words)]
        self.match_rows = {name: row for row, name in enumerate(self.matches)}
        self.endResetModel()

    def thumbnail(self, name):
        if name in self.cached:
            self.cached.move_to_end(name)
            return self.cached[name]
        if self.worker is not None and name not in self.active:
            self.pending[name] = None
            self.pending.move_to_end(name)
            if len(self.pending) > 160:
                self.pending.popitem(last=False)
            if not self.pump.isActive():
                self.pump.start()
        return self.placeholder

    def load_pending(self):
        if self.batch is not None:
            if not self.batch.done():
                return
            thumbnails = self.batch.result()
            self.batch = None
            self.active.clear()
            for name, image in thumbnails.items():
                icon = self.placeholder
                if not image.isNull():
                    pixmap = QtGui.QPixmap.fromImage(image)
                    pixmap.setDevicePixelRatio(self.dpr)
                    icon = QtGui.QIcon(pixmap)
                self.cached[name] = icon
            while len(self.cached) > 768:
                self.cached.popitem(last=False)
            self.thumbnailsReady.emit(tuple(thumbnails))

        if not self.pending:
            self.pump.stop()
            return
        names = [self.pending.popitem()[0] for _ in range(min(32, len(self.pending)))]
        entries = [(name, self.atlases.get(name), self.images.get(name, ())) for name in names]
        self.active.update(names)
        self.batch = self.worker.submit(read_thumbnails, entries, self.pixels)

    def stop_loading(self):
        self.pump.stop()
        self.pending.clear()
        if self.worker is not None:
            if self.batch is not None:
                self.batch.cancel()
            self.worker.shutdown(wait=False)
            self.worker = None

    def rowCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else len(self.matches)

    def data(self, index, role):
        if not index.isValid():
            return None
        name = self.matches[index.row()]
        roles = QtCore.Qt
        if role == roles.DecorationRole:
            return self.thumbnail(name)
        if role == roles.DisplayRole:
            return "" if self.grid else name
        if role in (roles.AccessibleTextRole, roles.ToolTipRole):
            return name
        if role == roles.UserRole:
            return "max:" + name
        return None


class IconPicker(QtWidgets.QDialog):
    def __init__(self, parent, ui_directory, theme, user_directory=""):
        super().__init__(parent)
        self.setWindowTitle("Choose Icon")
        self.resize(520, 460)
        self.reference = ""
        layout = QtWidgets.QVBoxLayout(self)
        toolbar = QtWidgets.QHBoxLayout()
        layout.addLayout(toolbar)
        self.search = QtWidgets.QLineEdit(placeholderText="Search 3ds Max icons")
        self.search.setAccessibleName("Search 3ds Max icons")
        self.search.setClearButtonEnabled(True)
        toolbar.addWidget(self.search, 1)
        views = QtWidgets.QButtonGroup(self)
        self.view_buttons = {}
        for label, grid in (("List", False), ("Grid", True)):
            button = QtWidgets.QToolButton(text=label, checkable=True, checked=not grid)
            button.clicked.connect(lambda _checked=False, grid=grid: self.set_view(grid))
            views.addButton(button)
            self.view_buttons[grid] = button
            toolbar.addWidget(button)
        self.results = QtWidgets.QListView()
        self.results.setAccessibleName("Matching icons")
        self.results.setVerticalScrollMode(QtWidgets.QAbstractItemView.ScrollPerPixel)
        self.results.setUniformItemSizes(True)
        self.results.setLayoutMode(QtWidgets.QListView.Batched)
        model = IconResults(ui_directory, theme, user_directory, self.results)
        self.results.setModel(model)
        model.thumbnailsReady.connect(self.repaint_thumbnails)
        self.finished.connect(model.stop_loading)
        layout.addWidget(self.results)
        self.status = QtWidgets.QLabel()
        layout.addWidget(self.status)
        controls = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Cancel)
        self.choose = controls.addButton("Use Icon", QtWidgets.QDialogButtonBox.AcceptRole)
        browse = controls.addButton("Browse Files…", QtWidgets.QDialogButtonBox.ActionRole)
        layout.addWidget(controls)

        self.search.textChanged.connect(self.filter)
        self.search.returnPressed.connect(self.accept_selection)
        self.results.selectionModel().currentChanged.connect(lambda item, _: self.choose.setEnabled(item.isValid()))
        self.results.activated.connect(self.accept_selection)
        controls.accepted.connect(self.accept_selection)
        controls.rejected.connect(self.reject)
        browse.clicked.connect(self.browse)
        self.set_view(False)
        self.filter("")
        self.search.setFocus()

    def filter(self, query):
        model = self.results.model()
        model.filter(query)
        total = model.rowCount()
        self.choose.setEnabled(bool(total))
        if total:
            self.results.setCurrentIndex(model.index(0))
        self.status.setText(f"{total} icons" if total else "No matching icons")

    def repaint_thumbnails(self, names):
        model = self.results.model()
        viewport = self.results.viewport()
        dirty = QtGui.QRegion()
        for name in names:
            row = model.match_rows.get(name)
            if row is not None:
                rect = self.results.visualRect(model.index(row, 0)).intersected(viewport.rect())
                if not rect.isEmpty():
                    dirty |= QtGui.QRegion(rect)
        if not dirty.isEmpty():
            viewport.update(dirty)

    def set_view(self, grid):
        self.view_buttons[grid].setChecked(True)
        current = self.results.currentIndex()
        model = self.results.model()
        model.grid = grid
        model.layoutChanged.emit()
        view = QtWidgets.QListView
        self.results.setViewMode(view.IconMode if grid else view.ListMode)
        self.results.setMovement(view.Static)
        self.results.setResizeMode(view.Adjust)
        self.results.setIconSize(QtCore.QSize(28, 28) if grid else QtCore.QSize(24, 24))
        self.results.setGridSize(QtCore.QSize(50, 44) if grid else QtCore.QSize())
        self.results.setWrapping(grid)
        if current.isValid():
            self.results.scrollTo(current)

    def accept_selection(self):
        item = self.results.currentIndex()
        if item.isValid():
            self.reference = item.data(QtCore.Qt.UserRole)
            self.accept()

    def browse(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Choose Icon", "", "Images (*.svg *.png *.ico *.bmp *.jpg *.webp)")
        if path:
            icon = QtGui.QIcon(path)
            if icon.pixmap(24, 24).isNull():
                QtWidgets.QMessageBox.warning(self, "Choose Icon", "The selected file could not be opened as an icon.")
                return
            self.reference = path
            self.accept()
