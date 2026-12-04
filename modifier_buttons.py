"""Custom modifier buttons in the original 3ds Max Modify tab."""

import copy
from contextlib import ExitStack
import json
from pathlib import Path

import pymxs
import qtmax

from modifier_set_icon_picker import IconPicker, icon_name_key, load_icon, modifier_icon_index
from modifier_set_qt import (
    QtCore, QtGui, QtWidgets, QShortcut, defer, disable_max_accelerators_on_focus,
    execute, isValid, max_main_window, signals_blocked, window_icon,
)


rt = pymxs.runtime
MIN_BUTTON_HEIGHT = 18
MAX_BUTTON_HEIGHT = 44
MAX_ROW_COUNT = 32
NUMBER_FIELD_HEIGHT = 20
GROUP_GAP = 4
ACTION_PADDING = 32
DEFAULT_PRESET = "Default"
PRESET_VERSION = 1
ROW_SETTINGS = {
    "expert": False,
    "rows_linked": True,
    "linked_count": 0,
    "row_counts": [],
    "fill_rows": True,
    "single_row": False,
}
DEFAULT = {
    "columns": 2, "height": 26, "square": False, "fill_last_row": True,
    **ROW_SETTINGS,
    "buttons": [
        {"modifier": name, "label": "", "icon": "", "display": "text"}
        for name in ("Edit_Poly", "Chamfer", "TurboSmooth", "Shell", "Uvwmap", "symmetry")
    ],
}
DISPLAY_MODES = (("Text", "text"), ("Icon", "icon"), ("Icon + Text", "both"))
ICON_ALIASES = {"BooleanMod": "BooleanModifier"}
_controller = None


def startup_settings_path():
    return str(Path(str(rt.getDir(rt.Name("plugcfg")))) / "Artnway_ModifierSetButtons.ini")


def startup_enabled():
    return rt.getINISetting(startup_settings_path(), "Panel", "Enabled") != "0"


def remember_enabled(enabled):
    if not rt.setINISetting(startup_settings_path(), "Panel", "Enabled", "1" if enabled else "0"):
        print("Modifier Set Buttons: could not save the panel state.")


def class_catalog():
    classes = {str(cls): cls for cls in rt.Modifier.classes}
    # Bind to Space Warp adapters need their own creation workflow.
    bindings = {
        "dragmod", "ffd_binding", "missing_wsm", "motormod", "path_followmod", "pathfollowmod",
        "pbombmod", "pdynaflectmod", "pomniflectmod", "pushmod", "sdeflectmod", "sdynaflectmod",
        "simpleosmtowsmmod", "simpleosmtowsmmod2", "somniflectmod", "udeflectormod", "udynaflectmod",
        "uomniflectmod", "vortexmod",
    }
    for cls in rt.SpacewarpModifier.classes:
        name = str(cls)
        if name.casefold() not in bindings and not name.casefold().endswith("binding"):
            classes[name] = cls
    return classes


def modifier_caption(name):
    if name == "Materialmodifier":
        return "Material"
    if name == "BooleanMod":
        return "Boolean"
    if name in ("FFD_2x2x2", "FFD_3x3x3", "FFD_4x4x4"):
        return name.replace("_", " ")
    if name == "Uvwmap":
        return "UVW Map"
    if name == "symmetry":
        return "Symmetry"
    if name == "SpacePathDeform":
        return "PathDeform (WSM)"
    if name == "SpacePatchDeform":
        return "PatchDeform (WSM)"
    if name == "SpaceSurfDeform":
        return "SurfDeform (WSM)"
    return name.replace("_", " ")


def valid_settings(data):
    return (
        isinstance(data, dict)
        and type(data.get("columns")) is int and 1 <= data["columns"] <= MAX_ROW_COUNT
        and type(data.get("height")) is int and MIN_BUTTON_HEIGHT <= data["height"] <= MAX_BUTTON_HEIGHT
        and type(data.get("square")) is bool
        and type(data.get("fill_last_row", True)) is bool
        and all(type(data.get(key, ROW_SETTINGS[key])) is bool for key in ("expert", "rows_linked", "fill_rows", "single_row"))
        and type(data.get("linked_count", 0)) is int and 0 <= data.get("linked_count", 0) <= MAX_ROW_COUNT
        and isinstance(data.get("row_counts", []), list)
        and all(type(value) is int and 1 <= value <= MAX_ROW_COUNT for value in data.get("row_counts", []))
        and isinstance(data.get("buttons"), list) and bool(data["buttons"])
        and all(
            isinstance(entry, dict)
            and all(isinstance(entry.get(key), str) for key in ("modifier", "label", "icon"))
            and entry.get("display") in ("text", "icon", "both")
            for entry in data["buttons"]
        )
    )


def single_square_row(settings):
    return settings["square"] and settings.get("single_row", False)


def normalized_settings(data):
    if not isinstance(data, dict):
        return None
    data = dict(data)
    if type(data.get("height")) is int:
        data["height"] = min(data["height"], MAX_BUTTON_HEIGHT)
    if type(data.get("linked_count")) is int:
        data["linked_count"] = min(data["linked_count"], MAX_ROW_COUNT)
    if isinstance(data.get("row_counts"), list):
        data["row_counts"] = [
            min(value, MAX_ROW_COUNT) if type(value) is int else value
            for value in data["row_counts"]
        ]
    return {**copy.deepcopy(DEFAULT), **data} if valid_settings(data) else None


def read_presets(payload):
    legacy = normalized_settings(payload)
    if legacy is not None:
        return {DEFAULT_PRESET: legacy}, DEFAULT_PRESET
    if isinstance(payload, dict) and payload.get("version") == PRESET_VERSION:
        records = payload.get("presets")
        if isinstance(records, dict):
            presets = {}
            for name, value in records.items():
                if isinstance(name, str) and name.strip():
                    settings = normalized_settings(value)
                    if settings is not None:
                        presets[name] = settings
            if presets:
                active = payload.get("active")
                if not isinstance(active, str) or active not in presets:
                    active = next(iter(presets))
                return presets, active
    raise ValueError("Invalid preset settings")


def native_modifier_buttons(classes):
    filename = rt.getMAXIniFile()
    section = "ModifierSets"

    def read(key):
        return str(rt.getINISetting(filename, section, key))

    def class_id(parts):
        return tuple(int(part) & 0xFFFFFFFF for part in parts)

    def read_slot_ids(key):
        try:
            parts = class_id(read(key).split())
        except ValueError:
            return ()
        return parts if len(parts) % 2 == 0 else ()

    parts = read_slot_ids("ModSetEntry0")
    if not parts:
        active = read("CurrentModSet").strip()
        if active.isdecimal() and int(active) != 0:
            parts = read_slot_ids(f"ModSetEntry{int(active)}")
    if not parts:
        return []

    names = {}
    for name, cls in classes.items():
        try:
            pair = class_id(rt.getProperty(cls, rt.Name("classID")))
        except (RuntimeError, TypeError, ValueError):
            continue
        names[pair] = name

    entries = []
    for offset in range(0, len(parts), 2):
        pair = parts[offset:offset + 2]
        name = names.get(pair, "" if pair == (0, 0) else f"Unavailable modifier ({pair[0]:08X}:{pair[1]:08X})")
        entries.append({"modifier": name, "label": "", "icon": "", "display": "text"})
    return entries


def write_json(path, data):
    payload = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    file = QtCore.QSaveFile(str(path))
    if not file.open(QtCore.QIODevice.WriteOnly):
        raise OSError(file.errorString())
    if file.write(payload) != len(payload):
        file.cancelWriting()
        raise OSError(file.errorString())
    if not file.commit():
        raise OSError(file.errorString())


def layout_item(layout, widget):
    for index in range(layout.count()):
        item = layout.itemAt(index)
        if item.widget() is widget:
            return layout, index
        child = item.layout()
        if child is not None:
            found = layout_item(child, widget)
            if found is not None:
                return found
    return None


def native_slot(main):
    dock = main.findChild(QtWidgets.QDockWidget, "CommandPanel")
    if dock is None:
        return None
    for combo in dock.findChildren(QtWidgets.QComboBox):
        if combo.metaObject().className() != "QtModifierList":
            continue
        page = combo.parentWidget()
        stack = next((widget for widget in page.children() if widget.metaObject().className() == "QWinHost"), None)
        if stack is None or page.layout() is None:
            continue
        anchor = layout_item(page.layout(), combo)
        stack_item = layout_item(page.layout(), stack)
        if (
            anchor and stack_item and anchor[0] is stack_item[0]
            and isinstance(anchor[0], QtWidgets.QBoxLayout)
            and anchor[0].direction() == QtWidgets.QBoxLayout.TopToBottom
            and stack_item[1] == anchor[1] + 1
        ):
            return page, anchor[0], stack_item[1]
    return legacy_native_slot(dock) if rt.maxVersion()[0] < 26000 else None


def legacy_native_slot(dock):
    tabs = dock.findChild(QtWidgets.QStackedWidget, "qt_tabwidget_stackedwidget")
    page = tabs.currentWidget() if tabs is not None else None
    if page is None or page.layout() is None or rt.getCommandPanelTaskMode() != rt.Name("modify"):
        return None
    for host in page.children():
        if host.metaObject().className() not in ("QWinHost", "MaxSDK::QMaxWinHost"):
            continue
        item = layout_item(page.layout(), host)
        if not item or not isinstance(item[0], QtWidgets.QBoxLayout) or item[0].direction() != QtWidgets.QBoxLayout.TopToBottom:
            continue
        children = rt.windows.getChildrenHWND(int(host.winId()))
        if children:
            controls = {(str(child[3]), str(child[4])) for child in children}
            if ("ListBox", "") in controls and controls.intersection({("CustButton", "Sets"), ("CustButton", "User1")}):
                # The Win32 host can own both the modifier dropdown and the stack.
                return page, item[0], item[1]
    return None


class ModifierCatalog(QtWidgets.QListWidget):
    def __init__(self):
        super().__init__()
        self.setDragEnabled(True)
        self.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.DragOnly)

    def startDrag(self, _actions):
        item = self.currentItem()
        if item is not None:
            start_drag(self, MODIFIER_MIME, item.data(QtCore.Qt.UserRole))


MODIFIER_MIME = "application/x-modifier-set-class"
BUTTON_MIME = "application/x-modifier-set-button"


def start_drag(source, mime_type, value):
    data = QtCore.QMimeData()
    data.setData(mime_type, str(value).encode("utf-8"))
    drag = QtGui.QDrag(source)
    drag.setMimeData(data)
    execute(drag, QtCore.Qt.CopyAction)


class ModifierButton(QtWidgets.QToolButton):
    def paintEvent(self, event):
        if self.toolButtonStyle() != QtCore.Qt.ToolButtonTextBesideIcon:
            super().paintEvent(event)
            return

        painter = QtWidgets.QStylePainter(self)
        option = QtWidgets.QStyleOptionToolButton()
        self.initStyleOption(option)
        style = QtWidgets.QStyle
        control = style.CC_ToolButton
        area = option.rect.adjusted(4, 0, -4, 0)
        icon, text = QtGui.QIcon(option.icon), option.text
        option.icon = QtGui.QIcon()
        option.text = ""
        painter.drawComplexControl(control, option)
        if area.isEmpty():
            return

        enabled = bool(option.state & style.State_Enabled)
        hovered = bool(option.state & style.State_MouseOver)
        mode = QtGui.QIcon.Disabled if not enabled else (
            QtGui.QIcon.Active if hovered else QtGui.QIcon.Normal
        )
        state = QtGui.QIcon.On if option.state & style.State_On else QtGui.QIcon.Off
        icon_size = icon.actualSize(option.iconSize.boundedTo(area.size()), mode, state)
        metrics = option.fontMetrics
        gap = 4
        text = metrics.elidedText(text, QtCore.Qt.ElideRight, max(0, area.width() - icon_size.width() - gap))
        text_width = metrics.horizontalAdvance(text)
        group_width = icon_size.width() + (gap + text_width if text else 0)
        left = area.x() + (area.width() - group_width) // 2
        icon_rect = QtCore.QRect(left, area.y(), icon_size.width(), area.height())
        icon.paint(painter, style.visualRect(option.direction, area, icon_rect), QtCore.Qt.AlignCenter, mode, state)
        if text:
            rect = QtCore.QRect(left + icon_size.width() + gap, area.y(), text_width, area.height())
            painter.drawItemText(
                style.visualRect(option.direction, area, rect), QtCore.Qt.AlignCenter,
                option.palette, enabled, text, QtGui.QPalette.ButtonText,
            )


class PreviewButton(ModifierButton):
    def __init__(self, editor, index, parent=None):
        super().__init__(parent, checkable=True)
        self.editor = editor
        self.index = index
        self.press_origin = QtCore.QPoint()
        self.setAcceptDrops(True)

    def mousePressEvent(self, event):
        self.press_origin = event.position().toPoint() if hasattr(event, "position") else event.pos()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        point = event.position().toPoint() if hasattr(event, "position") else event.pos()
        if (
            event.buttons() & QtCore.Qt.LeftButton
            and (point - self.press_origin).manhattanLength()
            >= QtWidgets.QApplication.startDragDistance()
        ):
            self.setDown(False)
            start_drag(self, BUTTON_MIME, self.index)
            return
        super().mouseMoveEvent(event)

    def nextCheckState(self):
        modifiers = QtWidgets.QApplication.keyboardModifiers()
        self.editor.select_entry(
            self.index,
            toggle=bool(modifiers & QtCore.Qt.ControlModifier),
            extend=bool(modifiers & QtCore.Qt.ShiftModifier),
        )

    def dragEnterEvent(self, event):
        if self.editor.can_drop(event.mimeData()):
            self.setDown(True)
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self.setDown(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self.setDown(False)
        if self.editor.drop(event.mimeData(), self.index):
            event.acceptProposedAction()

    def contextMenuEvent(self, event):
        self.editor.select_entry(self.index)
        menu = QtWidgets.QMenu(self)
        actions = {}
        for label, offset in (("Move Earlier", -1), ("Move Later", 1)):
            action = menu.addAction(label)
            action.setEnabled(0 <= self.index + offset < len(self.editor.data["buttons"]))
            actions[action] = offset
        remove = menu.addAction("Remove")
        selected = execute(menu, event.globalPos())
        if selected is remove:
            self.editor.remove_entry()
        elif selected in actions:
            self.editor.move_entry(actions[selected])
        menu.deleteLater()


class AddModifierButton(QtWidgets.QPushButton):
    def __init__(self, editor):
        super().__init__("Add", editor)
        self.editor = editor
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        if self.editor.can_drop(event.mimeData()):
            self.setDown(True)
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self.setDown(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self.setDown(False)
        if self.editor.drop(event.mimeData(), None):
            event.acceptProposedAction()


class IconChoiceButton(QtWidgets.QPushButton):
    def __init__(self):
        super().__init__()
        self.caption = "Choose Icon…"
        self.setMinimumWidth(76)
        self.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)

    def update_caption(self, caption):
        self.caption = caption
        self.setAccessibleName(caption)
        self.fit_caption()

    def fit_caption(self):
        icon_width = 0 if self.icon().isNull() else self.iconSize().width() + 6
        width = max(0, self.width() - 18 - icon_width)
        self.setText(self.fontMetrics().elidedText(self.caption, QtCore.Qt.ElideRight, width))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_caption()


class ButtonGrid(QtWidgets.QScrollArea):
    row_metrics_changed = QtCore.Signal()

    def __init__(self, controller, parent, editor=None):
        super().__init__(parent)
        self.controller = controller
        self.editor = editor
        self.setObjectName("CustomModifierSetPreview" if editor else "CustomModifierSetButtons")
        self.setFrameShape(QtWidgets.QFrame.StyledPanel if editor else QtWidgets.QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAsNeeded)
        self.setWidgetResizable(True)
        self.setAcceptDrops(editor is not None)
        self.content = QtWidgets.QWidget()
        self.setWidget(self.content)
        self.flow = QtWidgets.QVBoxLayout(self.content)
        self.flow.setContentsMargins(0, 0, 0, 0)
        self.flow.setSpacing(3)
        self.flow.setAlignment(QtCore.Qt.AlignTop)
        vertical_policy = QtWidgets.QSizePolicy.Expanding if editor else QtWidgets.QSizePolicy.Fixed
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, vertical_policy)
        if editor:
            self.setMinimumHeight(73)
        self.buttons = []
        self.rows = []
        self.row_signature = ()
        self.row_capacities = ()
        parent.installEventFilter(self)
        self.viewport().installEventFilter(self)
        if not editor:
            self.content.installEventFilter(self)

    def settings(self):
        return self.editor.data if self.editor else self.controller.settings

    def build(self):
        while self.flow.count():
            row_widget = self.flow.takeAt(0).widget()
            row_widget.hide()
            row_widget.deleteLater()
        self.buttons.clear()
        self.rows.clear()
        self.row_signature = ()
        self.row_capacities = ()
        for index, config in enumerate(self.settings()["buttons"]):
            if self.editor:
                button = PreviewButton(self.editor, index, self.content)
            else:
                button = ModifierButton(self.content)
                button.installEventFilter(self)
                button.setEnabled(False)
                button.clicked.connect(lambda _checked=False, name=config["modifier"]: self.controller.apply_modifier(name))
            button.setFocusPolicy(QtCore.Qt.StrongFocus)
            self.configure_button(button, config)
            self.buttons.append(button)
        self.update_metrics()

    def arrange_rows(self, signature):
        old_rows = [self.flow.takeAt(0).widget() for _ in range(self.flow.count())]
        self.rows.clear()
        first = 0
        for count in signature:
            row_widget = QtWidgets.QWidget(self.content)
            if not self.editor:
                row_widget.installEventFilter(self)
            layout = QtWidgets.QHBoxLayout(row_widget)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(self.flow.spacing())
            layout.setAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignTop)
            self.flow.addWidget(row_widget)
            row = self.buttons[first:first + count]
            first += count
            self.rows.append(row)
            for button in row:
                layout.addWidget(button)
                button.show()
        for row_widget in old_rows:
            row_widget.hide()
            row_widget.deleteLater()
        self.row_signature = signature

    def configure_button(self, button, config):
        caption = modifier_caption(config["modifier"])
        label = config["label"] or caption
        button.setToolTip(label if label == caption else f"{label} · {caption}")
        button.setAccessibleName(label)
        button.setProperty("fullLabel", label)
        button.setProperty("modifier", config["modifier"])
        mode = config["display"]
        icon = load_icon(config["icon"], self.controller.ui_directory, self.controller.theme, self.controller.user_icons)
        button.setIcon(icon)
        style = QtCore.Qt
        if mode == "text" or icon.isNull():
            button.setToolButtonStyle(style.ToolButtonTextOnly)
        else:
            button.setToolButtonStyle(style.ToolButtonIconOnly if mode == "icon" else style.ToolButtonTextBesideIcon)

    def height_limit(self):
        return max(26, self.parentWidget().height() // 3)

    def minimum_docked_width(self):
        dock = self.controller.main.findChild(QtWidgets.QDockWidget, "CommandPanel")
        page = self.parentWidget()
        if dock is None or page.layout() is None:
            return self.width()
        margins = page.layout().contentsMargins()
        chrome = max(0, dock.width() - page.width()) + margins.left() + margins.right()
        return max(1, max(dock.minimumWidth(), dock.minimumSizeHint().width()) - chrome)

    def update_metrics(self):
        settings = self.settings()
        width = self.width()
        if self.editor:
            width, native_limit = self.editor.preview_reference
            if self.measure(width, settings)[3] > native_limit:
                width -= self.verticalScrollBar().sizeHint().width()
        else:
            overflow = self.measure(width, settings)[3] > self.height_limit()
            self.setVerticalScrollBarPolicy(
                QtCore.Qt.ScrollBarAlwaysOn if overflow
                else QtCore.Qt.ScrollBarAlwaysOff
            )
            width = self.viewport().width()

        capacities, sizes, gaps, content_height = self.measure(width, settings)
        signature = tuple(len(row) for row in sizes)
        if self.row_signature != signature:
            self.arrange_rows(signature)
        self.row_capacities = capacities
        occupied_width = 1
        height = self.row_height(width, settings)
        for index, (row, row_sizes, gap) in enumerate(zip(self.rows, sizes, gaps)):
            self.flow.itemAt(index).widget().layout().setSpacing(gap)
            occupied_width = max(occupied_width, sum(row_sizes) + (len(row) - 1) * gap)
            for button, button_width in zip(row, row_sizes):
                button.setFixedSize(button_width, height)
                icon_size = max(1, min(32, button_width - 8, height - 6))
                button.setIconSize(QtCore.QSize(icon_size, icon_size))
                label = button.property("fullLabel")
                if button.toolButtonStyle() == QtCore.Qt.ToolButtonTextBesideIcon:
                    button.setText(label)
                else:
                    button.setText(button.fontMetrics().elidedText(
                        label, QtCore.Qt.ElideRight, max(0, button_width - 10)
                    ))
        self.content.setMinimumSize(occupied_width, content_height)
        if self.editor:
            self.row_metrics_changed.emit()
        else:
            scrollbar_height = self.horizontalScrollBar().sizeHint().height() if occupied_width > width else 0
            self.setFixedHeight(min(content_height, self.height_limit()) + scrollbar_height)

    def row_height(self, width, settings):
        height = settings["height"]
        if settings["square"] and not (settings.get("expert") or single_square_row(settings)):
            return min(height, max(1, width))
        return height

    def automatic_capacity(self, width, settings):
        if not settings["square"]:
            return settings["columns"]
        gap = self.flow.spacing()
        width = max(1, width)
        return min(MAX_ROW_COUNT, (width + gap) // (min(settings["height"], width) + gap))

    def measure(self, width, settings):
        gap = self.flow.spacing()
        square = settings["square"]
        width = max(1, width)
        height = self.row_height(width, settings)
        total = len(self.buttons)
        one_row = single_square_row(settings)
        expert = settings.get("expert", False) and not one_row
        automatic = self.automatic_capacity(width, settings)
        capacity = max(1, min(MAX_ROW_COUNT, total)) if one_row else automatic
        overrides = []
        if expert:
            capacity = settings.get("linked_count", 0) or min(MAX_ROW_COUNT, automatic)
            if not settings.get("rows_linked", True):
                overrides = settings.get("row_counts", [])
                capacity = overrides[0] if overrides else capacity
        capacities = []
        actual = []
        while total:
            row = len(actual)
            desired = overrides[row] if row < len(overrides) else capacity
            count = min(total, desired)
            capacities.append(desired)
            actual.append(count)
            total -= count

        sizes = []
        gaps = []
        fill = settings.get("fill_rows", True) if expert else settings.get("fill_last_row", True)
        widest = max(capacities, default=capacity)
        for count in actual:
            if square:
                sizes.append([height] * count)
                gaps.append(max(gap, (width - count * height) // (count - 1)) if expert and fill and count > 1 else gap)
            else:
                divisions = count if fill else widest
                available = max(divisions * height, width - (divisions - 1) * gap)
                cell, extra = divmod(available, divisions)
                sizes.append([cell + int(column < extra) for column in range(count)])
                gaps.append(gap)
        total_height = len(sizes) * height + max(0, len(sizes) - 1) * gap
        return capacities, sizes, gaps, total_height

    def wheelEvent(self, event):
        bar = self.horizontalScrollBar()
        delta = event.pixelDelta().y() or event.angleDelta().y() * (self.settings()["height"] + self.flow.spacing()) // 120
        if single_square_row(self.settings()) and bar.maximum() and delta and not (event.pixelDelta().x() or event.angleDelta().x()):
            bar.setValue(bar.value() - delta)
            event.accept()
        else:
            super().wheelEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self.update_metrics()

    def eventFilter(self, watched, event):
        event_type = event.type()
        if event_type == QtCore.QEvent.Resize:
            if watched is self.viewport():
                # Scrollbar visibility can resize the viewport during a layout pass.
                defer(self, self.update_metrics)
            elif watched is self.parentWidget() and not self.editor:
                self.update_metrics()
        elif not self.editor:
            if event_type == QtCore.QEvent.ContextMenu and self.button_at(event.globalPos()):
                self.show_context_menu(event.globalPos())
                event.accept()
                return True
            if (
                len(self.controller.presets) > 1
                and event_type == QtCore.QEvent.MouseButtonPress
                and event.button() == QtCore.Qt.MiddleButton
                and self.button_at(event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos())
            ):
                defer(self, self.controller.cycle_preset)
                event.accept()
                return True
        return super().eventFilter(watched, event)

    def button_at(self, point):
        viewport = self.viewport()
        return viewport.rect().contains(viewport.mapFromGlobal(point)) and any(
            button.isVisible() and button.rect().contains(button.mapFromGlobal(point)) for button in self.buttons
        )

    def dragEnterEvent(self, event):
        if self.editor and self.editor.can_drop(event.mimeData()):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event):
        if self.editor and self.editor.drop(event.mimeData(), None):
            event.acceptProposedAction()
        else:
            super().dropEvent(event)

    def contextMenuEvent(self, event):
        if not self.editor:
            self.show_context_menu(event.globalPos())

    def show_context_menu(self, point):
        menu = QtWidgets.QMenu(self)
        menu.addSection("Presets")
        for name in self.controller.presets:
            action = menu.addAction(name.replace("&", "&&"))
            action.setCheckable(True)
            action.setChecked(name == self.controller.active_preset)
            action.triggered.connect(lambda _checked=False, name=name: self.controller.switch_preset(name))
        menu.addSeparator()
        menu.addAction("Configure Modifier Buttons…", self.controller.edit)
        menu.addAction("Turn Off Modifier Buttons", self.controller.disable)
        execute(menu, point)
        menu.deleteLater()


class RowControls(QtWidgets.QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.preview = editor.preview
        self.fields = []
        self.field_width = max(40, self.fontMetrics().horizontalAdvance("99") + 23)
        self.setFixedWidth(self.field_width + 40)
        self.lock = QtWidgets.QToolButton(self, checkable=True)
        self.lock.setFixedSize(24, 34)
        self.lock.setIconSize(QtCore.QSize(16, 16))
        self.lock.setAccessibleName("Link row counts")
        self.lock.setToolTip("Link all rows to the first count")
        self.icons = {
            True: editor.controller.native_icon("Common/Lock"),
            False: editor.controller.native_icon("Common/Unlock"),
        }
        self.lock.clicked[bool].connect(editor.set_rows_linked)
        self.preview.row_metrics_changed.connect(self.sync)
        self.preview.verticalScrollBar().valueChanged.connect(self.sync)

    def sync(self, *_):
        settings = self.editor.data
        active = settings["expert"] and not single_square_row(settings)
        count = len(self.preview.rows) if active else 0
        while len(self.fields) > count:
            field = self.fields.pop()
            field.hide()
            field.deleteLater()
        while len(self.fields) < count:
            index = len(self.fields)
            field = QtWidgets.QSpinBox(self, minimum=1, maximum=MAX_ROW_COUNT, keyboardTracking=False)
            field.setFixedHeight(NUMBER_FIELD_HEIGHT)
            field.setAccessibleName(f"Buttons in row {index + 1}")
            field.setToolTip("Number of buttons in this row")
            field.valueChanged.connect(lambda value, index=index: self.editor.edit_row_count(index, value))
            self.fields.append(field)
        linked = settings["rows_linked"]
        for index, field in enumerate(self.fields):
            value = len(self.preview.rows[index]) if linked and index else self.preview.row_capacities[index]
            if field.value() != value:
                with signals_blocked(field):
                    field.setValue(value)
            field.setEnabled(not linked or index == 0)
        self.lock.setChecked(linked)
        self.lock.setIcon(self.icons[linked])
        self.lock.setText(("🔒" if linked else "🔓") if self.icons[linked].isNull() else "")
        self.position_controls()

    def row_centers(self):
        if not self.fields:
            return []
        height = self.editor.data["height"]
        stride = height + self.preview.flow.spacing()
        first = self.preview.viewport().pos().y() + height // 2 - self.preview.verticalScrollBar().value()
        return [first + index * stride for index in range(len(self.fields))]

    def position_controls(self):
        centers = self.row_centers()
        limit = self.preview.viewport().geometry().bottom()
        at_top = self.preview.verticalScrollBar().value() == 0
        for index, (field, center) in enumerate(zip(self.fields, centers)):
            height = field.height()
            top = center - height // 2
            if at_top and index == 0:
                top = max(0, top)
            field.setGeometry(0, top, self.field_width, height)
            field.setVisible(top >= 0 and top + height <= limit + 1)
        self.lock.setVisible(bool(centers))
        if centers:
            middle = (max(0, centers[0]) + min(limit, centers[-1])) // 2
            top = max(0, min(middle - self.lock.height() // 2, limit + 1 - self.lock.height()))
            self.lock.move(self.width() - self.lock.width(), top)
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.position_controls()

    def paintEvent(self, event):
        centers = self.row_centers()
        if not centers:
            return
        painter = QtGui.QPainter(self)
        painter.setClipRect(0, 0, self.width(), self.preview.viewport().geometry().bottom() + 1)
        linked = self.editor.data["rows_linked"]
        color = self.palette().color(QtGui.QPalette.Midlight)
        color.setAlpha(170 if linked else 112)
        painter.setPen(QtGui.QPen(color, 1))
        x = self.field_width + 8
        painter.drawLine(x, centers[0], x, centers[-1])
        for y in centers:
            painter.drawLine(self.field_width + 2, y, x, y)
        if linked:
            y = self.lock.geometry().center().y()
            painter.drawLine(x, y, self.lock.x(), y)


class EditorSplitterHandle(QtWidgets.QSplitterHandle):
    def paintEvent(self, _event):
        pass


class EditorSplitter(QtWidgets.QSplitter):
    def createHandle(self):
        return EditorSplitterHandle(self.orientation(), self)


class ButtonEditor(QtWidgets.QDialog):
    def __init__(self, controller):
        super().__init__(controller.main)
        self.controller = controller
        self.preset_name = controller.active_preset
        self.drafts = {}
        self.data = copy.deepcopy(controller.settings)
        self.active = -1
        self.selection_anchor = -1
        self.selected = set()
        panel = controller.panel
        self.preview_reference = (panel.width(), panel.height_limit()) if panel is not None else (250, 320)
        self.setWindowTitle("Configure Modifier Buttons")
        icon_file = Path(__file__).with_name("stretch-horizontal.svg")
        if icon_file.is_file():
            self.setWindowIcon(window_icon(icon_file.read_bytes(), self.palette().color(QtGui.QPalette.WindowText)))
        self.resize(600, 530)

        root = QtWidgets.QVBoxLayout(self)
        root.setSpacing(10)
        body = EditorSplitter(QtCore.Qt.Horizontal)
        body.setChildrenCollapsible(False)
        body.setHandleWidth(GROUP_GAP)
        root.addWidget(body, 1)
        catalog_column = QtWidgets.QWidget()
        catalog_stack = QtWidgets.QVBoxLayout(catalog_column)
        catalog_stack.setContentsMargins(0, 0, 0, 0)
        catalog_stack.setSpacing(GROUP_GAP)
        body.addWidget(catalog_column)
        editor_panel = QtWidgets.QWidget()
        editor = QtWidgets.QVBoxLayout(editor_panel)
        editor.setContentsMargins(0, 0, 0, 0)
        editor.setSpacing(GROUP_GAP)
        body.addWidget(editor_panel)

        preset_box = QtWidgets.QGroupBox("Presets")
        preset_box.setSizePolicy(QtWidgets.QSizePolicy.Preferred, QtWidgets.QSizePolicy.Fixed)
        presets = QtWidgets.QHBoxLayout(preset_box)
        presets.setContentsMargins(4, 2, 4, 2)
        presets.setSpacing(4)
        self.preset_picker = QtWidgets.QComboBox()
        self.preset_picker.setAccessibleName("Preset")
        self.preset_picker.setToolTip("Load a preset into the preview. Apply activates it.")
        self.preset_picker.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.preset_picker.setFixedWidth(124)
        presets.addWidget(self.preset_picker)
        self.open_preset_button = self.preset_tool("Common/LoadPreset", "Open Preset from File…", self.open_preset)
        self.save_preset_button = self.preset_tool("Common/Save", "Save Preset", self.show_save_menu)
        self.delete_preset_button = self.preset_tool("Common/Delete", "Delete Preset", self.delete_preset)
        for button in (self.open_preset_button, self.save_preset_button, self.delete_preset_button):
            presets.addWidget(button)
        presets.addStretch()
        settings_box = QtWidgets.QGroupBox("Settings")
        settings = QtWidgets.QVBoxLayout(settings_box)
        settings.setContentsMargins(6, 4, 6, 6)
        settings.setSpacing(5)
        dimensions = QtWidgets.QHBoxLayout()
        dimensions.setSpacing(5)
        settings.addLayout(dimensions)
        options = QtWidgets.QHBoxLayout()
        options.setSpacing(5)
        settings.addLayout(options)
        self.columns = QtWidgets.QSpinBox(minimum=1, maximum=MAX_ROW_COUNT, value=self.data["columns"])
        column_width = max(37, self.columns.fontMetrics().horizontalAdvance("Auto") + 12)
        self.columns.setFixedSize(column_width, NUMBER_FIELD_HEIGHT)
        self.column_mode = QtWidgets.QStackedWidget()
        self.column_mode.addWidget(self.columns)
        self.column_mode.setFixedSize(column_width, NUMBER_FIELD_HEIGHT)
        auto_columns = QtWidgets.QLabel("Auto")
        auto_columns.setToolTip("Square buttons fit automatically according to size and panel width.")
        self.column_mode.addWidget(auto_columns)
        self.height_input = QtWidgets.QSpinBox(
            minimum=MIN_BUTTON_HEIGHT, maximum=MAX_BUTTON_HEIGHT, value=self.data["height"], suffix="px"
        )
        metrics = self.height_input.fontMetrics()
        extra_width = metrics.horizontalAdvance(f"{MAX_BUTTON_HEIGHT}px") - metrics.horizontalAdvance(str(MAX_ROW_COUNT))
        self.height_input.setFixedSize(column_width + extra_width, NUMBER_FIELD_HEIGHT)
        self.square = QtWidgets.QCheckBox("Square buttons", checked=self.data["square"])
        self.single_row = QtWidgets.QCheckBox("Single row", checked=self.data["single_row"])
        self.single_row.setToolTip("Arrange up to 32 square buttons per row with horizontal scrolling")
        single_row_policy = self.single_row.sizePolicy()
        single_row_policy.setRetainSizeWhenHidden(True)
        self.single_row.setSizePolicy(single_row_policy)
        self.expert = QtWidgets.QCheckBox("Expert Mode", checked=self.data["expert"])
        self.fill = QtWidgets.QCheckBox()
        self.fill.setChecked(self.data["fill_rows" if self.data["expert"] else "fill_last_row"])
        self.fill.setSizePolicy(QtWidgets.QSizePolicy.Fixed, QtWidgets.QSizePolicy.Fixed)
        self.square.setToolTip("Use the height for both sides and fit as many buttons per row as the panel allows.")
        self.column_caption = QtWidgets.QLabel("&Columns")
        self.column_caption.setBuddy(self.columns)
        caption = QtWidgets.QLabel("Button &height")
        caption.setBuddy(self.height_input)
        dimensions.addWidget(caption)
        dimensions.addWidget(self.height_input)
        dimensions.addSpacing(4)
        dimensions.addWidget(self.column_caption)
        dimensions.addWidget(self.column_mode)
        dimensions.addStretch()
        options.addWidget(self.square)
        options.addWidget(self.fill)
        options.addWidget(self.single_row)
        options.addStretch()
        editor.addWidget(settings_box)
        catalog_panel = QtWidgets.QGroupBox("&Modifiers")
        catalog_layout = QtWidgets.QVBoxLayout(catalog_panel)
        catalog_layout.setContentsMargins(6, 4, 6, 6)
        catalog_stack.addWidget(catalog_panel, 1)
        catalog_stack.addWidget(preset_box)
        self.search = QtWidgets.QLineEdit(placeholderText="Search modifiers")
        self.search.setAccessibleName("Search modifiers")
        self.search.setClearButtonEnabled(True)
        self.catalog = ModifierCatalog()
        self.catalog.setAccessibleName("Available modifiers")
        self.catalog.setToolTip("Drag a modifier onto a button to replace it, or onto Add to append it.")
        self.catalog.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.catalog.setTextElideMode(QtCore.Qt.ElideRight)
        catalog_layout.addWidget(self.search)
        catalog_layout.addWidget(self.catalog, 1)
        self.no_matches = QtWidgets.QLabel("No matching modifiers")
        catalog_layout.addWidget(self.no_matches)
        for name in sorted(controller.classes, key=lambda value: modifier_caption(value).casefold()):
            item = QtWidgets.QListWidgetItem(modifier_caption(name))
            item.setData(QtCore.Qt.UserRole, name)
            self.catalog.addItem(item)

        preview_panel = QtWidgets.QGroupBox("Preview")
        preview_layout = QtWidgets.QGridLayout(preview_panel)
        preview_layout.setContentsMargins(6, 4, 6, 6)
        preview_layout.setHorizontalSpacing(7)
        preview_layout.setColumnStretch(0, 100)
        preview_layout.setColumnStretch(2, 1)
        editor.addWidget(preview_panel, 1)
        preview_toolbar = QtWidgets.QWidget()
        actions = QtWidgets.QHBoxLayout(preview_toolbar)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(5)
        self.add = AddModifierButton(self)
        self.add.setToolTip("Add the selected modifier. You can also drop a modifier here.")
        self.add.clicked.connect(self.add_entry)
        self.remove = QtWidgets.QPushButton("Remove")
        self.remove.clicked.connect(self.remove_entry)
        for button in (self.add, self.remove):
            button.setFixedWidth(button.fontMetrics().horizontalAdvance(button.text()) + ACTION_PADDING)
            actions.addWidget(button)
        preview_layout.addWidget(preview_toolbar, 0, 0, QtCore.Qt.AlignLeft)
        self.preview = ButtonGrid(controller, preview_panel, self)
        self.preview.setToolTip("Ctrl-click to toggle a button, Shift-click to select a range, or Ctrl+A to select all.")
        preview_minimum = panel.minimum_docked_width() if panel is not None else self.preview_reference[0]
        self.preview.setMinimumWidth(
            preview_minimum + self.preview.frameWidth() * 2 + self.preview.verticalScrollBar().sizeHint().width()
        )
        preview_layout.addWidget(self.preview, 1, 0)
        self.rail = RowControls(self)
        preview_layout.addWidget(self.rail, 1, 1)
        self.row_caption = QtWidgets.QLabel("Per row")
        self.row_caption.setFixedWidth(self.rail.width())
        self.row_caption.setToolTip("Number of buttons in each row")
        preview_layout.addWidget(self.row_caption, 0, 1)
        for control in (self.rail, self.row_caption):
            policy = control.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            control.setSizePolicy(policy)

        self.details = QtWidgets.QGroupBox("Selected button")
        editor.addWidget(self.details)
        form = QtWidgets.QFormLayout(self.details)
        form.setContentsMargins(8, 5, 8, 7)
        self.label = QtWidgets.QLineEdit(placeholderText="Use modifier name")
        self.display = QtWidgets.QComboBox()
        if hasattr(self.display, "setPlaceholderText"):
            self.display.setPlaceholderText("Mixed")
        for title, value in DISPLAY_MODES:
            self.display.addItem(title, value)
        self.select_all = QtWidgets.QPushButton("All")
        self.select_all.setToolTip("Select all buttons in the preview")
        self.select_all.setAccessibleName("Select all preview buttons")
        self.select_all.clicked.connect(self.select_all_entries)
        display_row = QtWidgets.QHBoxLayout()
        display_row.setSpacing(actions.spacing())
        display_row.addWidget(self.display, 1)
        display_row.addWidget(self.select_all)
        self.pick = IconChoiceButton()
        self.auto = QtWidgets.QPushButton("Auto")
        self.auto.setToolTip("Find matching icons for the selected modifiers")
        self.clear = QtWidgets.QPushButton("Clear")
        icon_row = QtWidgets.QHBoxLayout()
        icon_row.setSpacing(actions.spacing())
        icon_row.addWidget(self.pick, 1)
        icon_row.addWidget(self.auto)
        icon_row.addWidget(self.clear)
        form.addRow("&Label", self.label)
        display_label = QtWidgets.QLabel("&Display")
        display_label.setBuddy(self.display)
        form.addRow(display_label, display_row)
        form.addRow("Icon", icon_row)
        self.label.ensurePolished()
        input_height = self.label.sizeHint().height()
        self.pick.setFixedHeight(input_height)
        for button in (self.select_all, self.auto, self.clear):
            button.setFixedSize(button.fontMetrics().horizontalAdvance(button.text()) + ACTION_PADDING, input_height)

        controls = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok
            | QtWidgets.QDialogButtonBox.Apply
            | QtWidgets.QDialogButtonBox.Cancel
        )
        self.apply_control = controls.button(QtWidgets.QDialogButtonBox.Apply)
        self.ok_control = controls.button(QtWidgets.QDialogButtonBox.Ok)
        self.apply_control.clicked.connect(self.apply_changes)
        controls.accepted.connect(self.accept)
        controls.rejected.connect(self.reject)
        footer = QtWidgets.QHBoxLayout()
        footer.addWidget(self.expert, 0, QtCore.Qt.AlignVCenter)
        footer.addStretch()
        footer.addWidget(controls, 0, QtCore.Qt.AlignVCenter)
        root.addLayout(footer)
        body.setStretchFactor(0, 0)
        body.setStretchFactor(1, 1)
        left_width = preset_box.sizeHint().width()
        root_margins = root.contentsMargins()
        body.setSizes([left_width, self.width() - root_margins.left() - root_margins.right() - body.handleWidth() - left_width])

        self.columns.valueChanged.connect(self.update_layout)
        self.height_input.valueChanged.connect(self.update_layout)
        self.square.toggled.connect(self.update_layout)
        self.single_row.toggled.connect(self.update_layout)
        self.expert.toggled.connect(self.update_layout)
        self.fill.toggled.connect(self.update_layout)
        self.search.textChanged.connect(self.filter_catalog)
        self.catalog.currentItemChanged.connect(lambda *_: self.update_catalog_action())
        self.catalog.itemActivated.connect(lambda *_: self.add_entry())
        self.label.textEdited.connect(self.update_label)
        self.display.activated.connect(self.update_display)
        self.pick.clicked.connect(self.pick_icon)
        self.auto.clicked.connect(self.auto_icons)
        self.clear.clicked.connect(lambda: self.set_icon(""))
        self.refresh_preset_picker()
        self.preset_picker.currentTextChanged.connect(self.load_preset)
        select_all_shortcut = QShortcut(QtGui.QKeySequence(QtGui.QKeySequence.SelectAll), self.preview)
        select_all_shortcut.setContext(QtCore.Qt.WidgetWithChildrenShortcut)
        select_all_shortcut.activated.connect(self.select_all_entries)
        for direction, offset in (("Alt+Left", -1), ("Alt+Right", 1)):
            shortcut = QShortcut(QtGui.QKeySequence(direction), self.preview)
            shortcut.setContext(QtCore.Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda offset=offset: self.move_entry(offset))
        self.filter_catalog("")
        self.refresh_preview(0)
        self.update_layout()
        self.search.setFocus()

    def filter_catalog(self, query):
        words = query.casefold().split()
        first = None
        for index in range(self.catalog.count()):
            item = self.catalog.item(index)
            haystack = (item.text() + " " + item.data(QtCore.Qt.UserRole)).casefold()
            matches = all(word in haystack for word in words)
            item.setHidden(not matches)
            if matches and first is None:
                first = item
        current = self.catalog.currentItem()
        if current is None or current.isHidden():
            self.catalog.setCurrentItem(first)
        self.no_matches.setVisible(first is None)
        self.update_catalog_action()

    def update_catalog_action(self):
        item = self.catalog.currentItem()
        self.add.setEnabled(item is not None and not item.isHidden())

    def update_layout(self, *_):
        square = self.square.isChecked()
        expert = self.expert.isChecked()
        fill_key = "fill_rows" if expert else "fill_last_row"
        if expert != self.data["expert"]:
            with signals_blocked(self.fill):
                self.fill.setChecked(self.data[fill_key])
            if expert and not self.data["linked_count"]:
                width, _ = self.preview_reference
                self.data["linked_count"] = min(MAX_ROW_COUNT, self.preview.automatic_capacity(width, self.data))
        self.data.update(
            columns=self.columns.value(), height=self.height_input.value(), square=square,
            expert=expert, single_row=self.single_row.isChecked(),
        )
        self.data[fill_key] = self.fill.isChecked()
        one_row = single_square_row(self.data)
        self.column_caption.setVisible(not expert)
        self.column_mode.setVisible(not expert)
        self.columns.setEnabled(not square)
        self.column_mode.setCurrentIndex(int(square))
        self.single_row.setVisible(square)
        self.fill.setText("Fill Rows" if expert else "Fill Last Row")
        self.fill.setToolTip(
            "Fill each row. Square buttons keep their size and share the space between buttons."
            if expert else "Stretch the buttons in a partial last row to share its width."
        )
        self.fill.setEnabled(not one_row and (expert or not square))
        self.rail.setVisible(expert and not one_row)
        self.row_caption.setVisible(expert and not one_row)
        self.fit_preview_canvas()
        self.preview.update_metrics()
        self.update_actions()

    def fit_preview_canvas(self):
        scrollbar = self.preview.verticalScrollBar().sizeHint().width()
        frame = self.preview.frameWidth()
        maximum = 16777215 if single_square_row(self.data) else self.preview_reference[0] + scrollbar + frame * 2
        self.preview.setMaximumWidth(max(self.preview.minimumWidth(), maximum))

    def set_rows_linked(self, linked):
        if linked and self.preview.row_capacities:
            self.data["linked_count"] = self.preview.row_capacities[0]
        if not self.data["row_counts"]:
            self.data["row_counts"] = [len(row) for row in self.preview.rows]
        self.data["rows_linked"] = linked
        self.preview.update_metrics()
        self.update_actions()

    def edit_row_count(self, index, value):
        if index >= len(self.preview.row_capacities):
            return
        if self.data["rows_linked"]:
            if index != 0:
                return
            self.data["linked_count"] = value
        else:
            counts = self.data["row_counts"]
            counts.extend(self.preview.row_capacities[len(counts):index + 1])
            counts[index] = value
        self.preview.update_metrics()
        self.update_actions()

    def sync_preview_reference(self, panel):
        reference = (panel.width(), panel.height_limit())
        if reference != self.preview_reference:
            self.preview_reference = reference
            self.fit_preview_canvas()
            self.preview.update_metrics()

    def refresh_preview(self, row):
        if not isValid(self):
            return
        self.preview.build()
        self.select_entry(row)
        if self.active >= 0:
            self.preview.ensureWidgetVisible(self.preview.buttons[self.active], 0, 0)

    def refresh_preset_picker(self):
        with signals_blocked(self.preset_picker):
            self.preset_picker.clear()
            self.preset_picker.addItems(list(self.controller.presets))
            self.preset_picker.setCurrentText(self.preset_name)

    def preset_tool(self, icon, label, action):
        button = QtWidgets.QToolButton()
        button.setIcon(self.controller.native_icon(icon))
        button.setIconSize(QtCore.QSize(16, 16))
        button.setFixedSize(24, 24)
        button.setToolTip(label)
        button.setAccessibleName(label)
        button.clicked.connect(action)
        return button

    def set_preset_draft(self, name, data, selected=0):
        self.preset_name = name
        self.data = data
        values = (
            (self.columns, self.columns.setValue, data["columns"]),
            (self.height_input, self.height_input.setValue, data["height"]),
            (self.square, self.square.setChecked, data["square"]),
            (self.single_row, self.single_row.setChecked, data["single_row"]),
            (self.expert, self.expert.setChecked, data["expert"]),
            (self.fill, self.fill.setChecked, data["fill_rows" if data["expert"] else "fill_last_row"]),
        )
        with ExitStack() as blockers:
            for widget, setter, value in values:
                blockers.enter_context(signals_blocked(widget))
                setter(value)
        self.refresh_preset_picker()
        self.refresh_preview(selected)
        self.update_layout()

    def load_preset(self, name):
        if name == self.preset_name or name not in self.controller.presets:
            return
        self.commit_fields()
        if self.data != self.controller.presets[self.preset_name]:
            self.drafts[self.preset_name] = self.data
        data = self.drafts.pop(name, None)
        if data is None:
            data = copy.deepcopy(self.controller.presets[name])
        self.set_preset_draft(name, data)

    def follow_active_preset(self, previous):
        if self.preset_name == previous and self.data == self.controller.presets[previous]:
            self.load_preset(self.controller.active_preset)
        else:
            self.update_actions()

    def update_actions(self):
        count = len(self.data["buttons"])
        dirty = self.data != self.controller.presets[self.preset_name]
        self.apply_control.setEnabled(bool(count) and (dirty or self.preset_name != self.controller.active_preset))
        self.ok_control.setEnabled(bool(count))
        self.save_preset_button.setEnabled(bool(count))
        self.delete_preset_button.setEnabled(len(self.controller.presets) > 1)
        self.remove.setEnabled(len(self.selected) == 1)

    def select_entry(self, index, toggle=False, extend=False):
        if not 0 <= index < len(self.data["buttons"]):
            self.selected.clear()
            self.active = -1
            self.selection_anchor = -1
        elif extend and self.selection_anchor >= 0:
            first, last = sorted((index, self.selection_anchor))
            selected_range = set(range(first, last + 1))
            self.selected = self.selected | selected_range if toggle else selected_range
            self.active = index
        elif not toggle:
            self.selected = {index}
            self.active = self.selection_anchor = index
        elif index in self.selected:
            self.selected.remove(index)
            self.selection_anchor = index
            if index == self.active:
                self.active = min(self.selected, default=-1)
        else:
            self.selected.add(index)
            self.active = self.selection_anchor = index
        self.sync_selection()

    def select_all_entries(self):
        if not self.data["buttons"]:
            return
        self.selected = set(range(len(self.data["buttons"])))
        if self.active < 0:
            self.active = self.selection_anchor = 0
        self.sync_selection()

    def sync_selection(self):
        for row, button in enumerate(self.preview.buttons):
            button.setChecked(row in self.selected)
        self.sync_selection_fields()
        self.update_actions()

    def sync_selection_fields(self):
        entries = self.data["buttons"]
        count = len(self.selected)
        self.details.setEnabled(bool(entries))
        self.display.setEnabled(bool(count))
        self.label.setEnabled(count == 1)
        self.pick.setEnabled(count == 1)
        self.auto.setEnabled(any(entries[index]["modifier"] in self.controller.classes for index in self.selected))
        if count == 1:
            entry = entries[self.active]
            caption = modifier_caption(entry["modifier"]) or "Empty slot"
            self.details.setTitle(f"Selected button · {caption}")
            self.label.setText(entry["label"])
            self.show_icon(entry)
        else:
            self.details.setTitle(f"Selected buttons · {count}" if count else "Selected button")
            self.label.clear()
            self.show_icon({"icon": ""}, "Multiple selection" if count else None)
        modes = {entries[index]["display"] for index in self.selected}
        with signals_blocked(self.display):
            self.display.setCurrentIndex(self.display.findData(modes.pop()) if len(modes) == 1 else -1)
        self.display.setToolTip("Mixed" if count and self.display.currentIndex() == -1 else "")

    def update_label(self, label):
        if len(self.selected) != 1:
            return
        self.data["buttons"][self.active]["label"] = label
        self.update_selected_buttons()

    def update_display(self, index):
        mode = self.display.itemData(index)
        if mode is None or not self.selected:
            return
        self.controller.remember_display(mode)
        for index in self.selected:
            self.data["buttons"][index]["display"] = mode
        self.update_selected_buttons()

    def update_selected_buttons(self):
        entries = self.data["buttons"]
        for index in self.selected:
            self.preview.configure_button(self.preview.buttons[index], entries[index])
        self.preview.update_metrics()
        self.update_actions()

    def add_entry(self):
        item = self.catalog.currentItem()
        if item and not item.isHidden():
            index = self.assign_modifier(item.data(QtCore.Qt.UserRole), None)
            self.refresh_preview(index)

    def remove_entry(self):
        row = self.active
        self.data["buttons"].pop(row)
        self.refresh_preview(min(row, len(self.data["buttons"]) - 1))

    def move_entry(self, offset):
        index = self.active + offset
        if len(self.selected) != 1 or not 0 <= index < len(self.data["buttons"]):
            return
        self.reorder(self.active, index)
        self.refresh_preview(index)
        self.preview.buttons[index].setFocus()

    def reorder(self, source, target):
        entries = self.data["buttons"]
        entries.insert(target, entries.pop(source))

    def assign_modifier(self, name, target):
        entries = self.data["buttons"]
        if target is None:
            entries.append({"modifier": name, "label": "", "display": self.controller.last_display, "icon": ""})
            return len(entries) - 1
        entry = entries[target]
        if entry["modifier"] != name:
            entry.update(modifier=name, label="", icon="")
        return target

    def can_drop(self, data):
        return data.hasFormat(MODIFIER_MIME) or data.hasFormat(BUTTON_MIME)

    def drop(self, data, target):
        if data.hasFormat(MODIFIER_MIME):
            name = bytes(data.data(MODIFIER_MIME)).decode("utf-8", errors="replace")
            if name not in self.controller.classes:
                return False
            index = self.assign_modifier(name, target)
        elif data.hasFormat(BUTTON_MIME):
            source = bytes(data.data(BUTTON_MIME)).decode("ascii", errors="replace")
            count = len(self.data["buttons"])
            if not source.isdecimal() or int(source) >= count:
                return False
            index = count - 1 if target is None else target
            self.reorder(int(source), index)
        else:
            return False
        # The drag source stays alive until QDrag.exec() returns.
        defer(self, lambda: self.refresh_preview(index))
        return True

    def show_icon(self, entry, placeholder=None):
        reference = entry["icon"]
        title = reference[4:].rsplit("/", 1)[-1] if reference.startswith("max:") else Path(reference).name
        self.pick.setToolTip(reference or placeholder or "Choose Icon…")
        self.pick.setIcon(load_icon(reference, self.controller.ui_directory, self.controller.theme, self.controller.user_icons))
        self.pick.update_caption(title or placeholder or "Choose Icon…")
        self.clear.setEnabled(bool(reference))

    def pick_icon(self):
        picker = IconPicker(self, self.controller.ui_directory, self.controller.theme, self.controller.user_icons)
        disable_max_accelerators_on_focus(picker)
        if execute(picker):
            self.set_icon(picker.reference)
        picker.deleteLater()

    def set_icon(self, reference):
        entry = self.data["buttons"][self.active]
        entry["icon"] = reference
        if reference and entry["display"] == "text":
            entry["display"] = "both"
        self.update_selected_buttons()
        self.sync_selection_fields()

    def auto_icons(self):
        controller = self.controller
        source = (controller.ui_directory, controller.theme, controller.user_icons)
        main_icons = modifier_icon_index(*source, main_ui_only=True)
        all_icons = None
        entries = self.data["buttons"]
        for index in self.selected:
            entry = entries[index]
            name = entry["modifier"]
            if name not in controller.classes:
                continue
            keys = tuple(map(icon_name_key, (name, ICON_ALIASES.get(name, ""), modifier_caption(name))))
            icon = next((main_icons[key] for key in keys if key in main_icons), None)
            if icon is None:
                if all_icons is None:
                    all_icons = modifier_icon_index(*source)
                icon = next((all_icons[key] for key in keys if key in all_icons), None)
            if icon:
                entry["icon"] = icon
        self.update_selected_buttons()
        self.sync_selection_fields()

    def commit_fields(self):
        self.columns.interpretText()
        self.height_input.interpretText()
        for field in tuple(self.rail.fields):
            if isValid(field) and field.isEnabled():
                field.interpretText()
        self.update_layout()

    def save_preset(self, name, data=None):
        data = self.data if data is None else data
        if not data["buttons"]:
            return False
        try:
            self.controller.save(data, name)
        except OSError as error:
            QtWidgets.QMessageBox.warning(self, self.windowTitle(), f"Could not save your settings.\n{error}")
            return False
        self.update_actions()
        return True

    def apply_changes(self):
        self.commit_fields()
        if self.preset_name == self.controller.active_preset and self.data == self.controller.settings:
            return True
        return self.save_preset(self.preset_name)

    def save_as_preset(self):
        self.commit_fields()
        name, accepted = QtWidgets.QInputDialog.getText(self, "Save Preset", "Preset name")
        name = name.strip()
        if accepted and name:
            self.register_preset(name, self.data, self.active)

    def register_preset(self, name, data, selected=0):
        existing = next((saved for saved in self.controller.presets if saved.casefold() == name.casefold()), None)
        if existing is not None:
            box = QtWidgets.QMessageBox
            replace = box.question(
                self, "Replace Preset", f"Replace the saved preset “{existing}”?",
                box.Yes | box.No, box.No,
            )
            if replace != box.Yes:
                return
            name = existing
        if self.save_preset(name, data):
            self.drafts.pop(name, None)
            self.set_preset_draft(name, copy.deepcopy(self.controller.presets[name]), selected)

    def show_save_menu(self):
        button = self.save_preset_button
        menu = QtWidgets.QMenu(button)
        menu.addAction("Save", self.apply_changes)
        menu.addAction("Save As…", self.save_as_preset)
        menu.addSeparator()
        menu.addAction("Export to File…", self.export_preset)
        execute(menu, button.mapToGlobal(button.rect().bottomLeft()))
        menu.deleteLater()

    def open_preset(self):
        self.commit_fields()
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open Preset", "", "Preset files (*.json)")
        if not path:
            return
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            name, data = Path(path).stem, payload
            if isinstance(payload, dict) and "settings" in payload:
                data = payload["settings"]
                if isinstance(payload.get("name"), str) and payload["name"].strip():
                    name = payload["name"].strip()
            settings = normalized_settings(data)
            if settings is None:
                raise ValueError("This file is not a Modifier Buttons preset.")
        except (OSError, ValueError) as error:
            QtWidgets.QMessageBox.warning(self, "Open Preset", str(error))
            return
        if self.data != self.controller.presets[self.preset_name]:
            self.drafts[self.preset_name] = self.data
        self.register_preset(name, settings)

    def export_preset(self):
        self.commit_fields()
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export Preset", "ModifierPreset.json", "Preset files (*.json)",
        )
        if path:
            try:
                write_json(path, {"name": self.preset_name, "settings": self.data})
            except OSError as error:
                QtWidgets.QMessageBox.warning(self, "Export Preset", str(error))

    def delete_preset(self):
        name = self.preset_name
        if len(self.controller.presets) <= 1:
            return
        box = QtWidgets.QMessageBox
        answer = box.question(
            self, "Delete Preset", f"Delete the saved preset “{name}”?",
            box.Yes | box.No, box.No,
        )
        if answer != box.Yes:
            return
        try:
            self.controller.remove_preset(name)
        except OSError as error:
            box.warning(self, "Delete Preset", str(error))
            return
        self.drafts.pop(name, None)
        active = self.controller.active_preset
        data = self.drafts.pop(active, None)
        self.set_preset_draft(active, data if data is not None else copy.deepcopy(self.controller.settings))

    def accept(self):
        if self.apply_changes():
            super().accept()


class Controller:
    def __init__(self, main):
        self.main = main
        self.panel = None
        self.editor = None
        self.classes = class_catalog()
        self.ui_directory = str(rt.getDir(rt.Name("ui_ln")))
        self.user_icons = str(rt.getDir(rt.Name("userIcons")))
        self.theme = "Light" if main.palette().color(QtGui.QPalette.Window).lightness() > 127 else "Dark"
        self.filename = Path(str(rt.getDir(rt.Name("plugcfg")))) / "ModifierSetButtons.json"
        self.presets = {DEFAULT_PRESET: copy.deepcopy(DEFAULT)}
        self.active_preset = DEFAULT_PRESET
        self.last_display = "text"
        if self.filename.is_file():
            try:
                payload = json.loads(self.filename.read_text(encoding="utf-8"))
                self.presets, self.active_preset = read_presets(payload)
                if payload.get("last_display") in ("text", "icon", "both"):
                    self.last_display = payload["last_display"]
            except (OSError, ValueError) as error:
                print(f"Modifier Set Buttons: {error}")
        else:
            try:
                buttons = native_modifier_buttons(self.classes)
                if buttons:
                    self.presets[DEFAULT_PRESET]["buttons"] = buttons
                    self.write_presets(self.presets, self.active_preset)
            except (OSError, RuntimeError) as error:
                print(f"Modifier Set Buttons: {error}")
        self.selection_key = None
        self.timer = QtCore.QTimer(main)
        self.timer.setInterval(350)
        self.timer.timeout.connect(self.refresh)

    @property
    def settings(self):
        return self.presets[self.active_preset]

    def native_icon(self, name):
        loader = getattr(qtmax, "LoadMaxMultiResIcon", None)
        icon = loader(name) if loader is not None else QtGui.QIcon()
        if icon.isNull():
            icon = load_icon("max:" + name, self.ui_directory, self.theme, self.user_icons)
        if icon.isNull():
            fallback = {
                "Common/LoadPreset": QtWidgets.QStyle.SP_DialogOpenButton,
                "Common/Save": QtWidgets.QStyle.SP_DialogSaveButton,
                "Common/Delete": QtWidgets.QStyle.SP_TrashIcon,
            }.get(name)
            if fallback is not None:
                icon = QtWidgets.QStyleFactory.create("Fusion").standardIcon(fallback)
        return icon

    def start(self, activate_modify=True):
        if activate_modify and rt.getCommandPanelTaskMode() != rt.Name("modify"):
            rt.setCommandPanelTaskMode(rt.Name("modify"))
        self.refresh()
        self.timer.start()
        if activate_modify and self.panel is None:
            defer(self.timer, self.report_missing_slot, 800)

    def report_missing_slot(self):
        if self.timer.isActive() and self.panel is None:
            self.stop()
            QtWidgets.QMessageBox.warning(
                self.main, "Modifier Buttons", "Could not locate the native position above the modifier stack."
            )

    def refresh(self):
        if self.panel is None or not isValid(self.panel):
            self.panel = None
            if rt.getCommandPanelTaskMode() != rt.Name("modify"):
                return
            slot = native_slot(self.main)
            if slot is not None:
                parent, layout, index = slot
                self.panel = ButtonGrid(self, parent)
                layout.insertWidget(index, self.panel)
                self.panel.build()
                self.panel.show()
                self.selection_key = None
        if self.panel is None or not self.panel.isVisible():
            self.selection_key = None
            return
        if self.editor is not None:
            self.editor.sync_preview_reference(self.panel)
        nodes = list(rt.selection)
        current = rt.modPanel.getCurrentObject()
        key = tuple(rt.getHandleByAnim(node) for node in nodes), rt.getHandleByAnim(current) if current else 0
        if key == self.selection_key:
            return
        self.selection_key = key
        for button in self.panel.buttons:
            button.setEnabled(self.can_apply(button.property("modifier")))

    def can_apply(self, name):
        cls = self.classes.get(name)
        try:
            return cls is not None and bool(rt.modPanel.validModifier(cls))
        except RuntimeError:
            return False

    def apply_modifier(self, name):
        if not self.can_apply(name):
            self.selection_key = None
            self.refresh()
            return
        try:
            modifier = self.classes[name]()
            with pymxs.undo(True, f"Add {modifier_caption(name)}"):
                rt.modPanel.addModToSelection(modifier)
        except RuntimeError as error:
            QtWidgets.QMessageBox.warning(self.main, "Modifier Buttons", str(error))
        self.selection_key = None
        self.refresh()

    def edit(self):
        if self.editor is not None:
            self.editor.raise_()
            self.editor.activateWindow()
            return
        self.classes = class_catalog()
        self.editor = ButtonEditor(self)
        disable_max_accelerators_on_focus(self.editor)
        self.editor.finished.connect(self.close_editor)
        self.editor.show()

    def close_editor(self):
        if self.editor is not None:
            editor = self.editor
            self.editor = None
            editor.deleteLater()

    def save(self, data, name=None):
        name = name if name is not None else self.active_preset
        self.commit_presets({**self.presets, name: copy.deepcopy(data)}, name)

    def remember_display(self, mode):
        if self.last_display == mode:
            return
        self.last_display = mode
        try:
            if self.filename.is_file():
                presets, active = read_presets(json.loads(self.filename.read_text(encoding="utf-8")))
            else:
                presets, active = self.presets, self.active_preset
            self.write_presets(presets, active)
        except (OSError, ValueError) as error:
            print(f"Modifier Set Buttons: {error}")

    def write_presets(self, presets, active):
        write_json(self.filename, {
            "version": PRESET_VERSION, "active": active, "last_display": self.last_display, "presets": presets,
        })

    def commit_presets(self, presets, active):
        self.write_presets(presets, active)
        self.presets = presets
        self.active_preset = active
        if self.panel is not None and isValid(self.panel):
            self.panel.build()
            self.selection_key = None
            self.refresh()

    def remove_preset(self, name):
        names = list(self.presets)
        if len(names) <= 1 or name not in self.presets:
            return
        index = names.index(name)
        presets = dict(self.presets)
        del presets[name]
        active = self.active_preset
        if name == active:
            active = list(presets)[min(index, len(presets) - 1)]
        self.commit_presets(presets, active)

    def switch_preset(self, name):
        if name == self.active_preset or name not in self.presets:
            return False
        previous = self.active_preset
        try:
            self.commit_presets(self.presets, name)
        except OSError as error:
            QtWidgets.QMessageBox.warning(self.main, "Modifier Buttons", f"Could not switch presets.\n{error}")
            return False
        if self.editor is not None:
            self.editor.follow_active_preset(previous)
        return True

    def cycle_preset(self):
        names = list(self.presets)
        index = names.index(self.active_preset)
        if self.switch_preset(names[(index + 1) % len(names)]):
            QtWidgets.QToolTip.showText(QtGui.QCursor.pos(), self.active_preset, self.panel, QtCore.QRect(), 1100)

    def disable(self):
        remember_enabled(False)
        self.stop()

    def stop(self):
        global _controller
        if _controller is self:
            _controller = None
        self.timer.stop()
        self.timer.deleteLater()
        if self.editor is not None:
            self.editor.reject()
        if self.panel is not None and isValid(self.panel):
            self.panel.hide()
            parent = self.panel.parentWidget()
            slot = layout_item(parent.layout(), self.panel) if parent and parent.layout() else None
            if slot:
                slot[0].removeWidget(self.panel)
            self.panel.deleteLater()
        self.panel = None


def current_controller():
    return _controller


def toggle(activate_modify=True, remember=True):
    global _controller
    if _controller is not None:
        _controller.disable()
    else:
        _controller = Controller(max_main_window())
        _controller.start(activate_modify=activate_modify)
        if remember:
            remember_enabled(True)
