"""Qt APIs shared by the PySide2 and PySide6 releases of 3ds Max."""

from contextlib import contextmanager

import pymxs
import qtmax


if pymxs.runtime.maxVersion()[0] >= 27000:  # 3ds Max 2025
    from PySide6 import QtCore, QtGui, QtWidgets
    from PySide6.QtGui import QShortcut
    from PySide6.QtSvg import QSvgRenderer
    from shiboken6 import isValid
else:
    from PySide2 import QtCore, QtGui, QtWidgets
    from PySide2.QtWidgets import QShortcut
    from PySide2.QtSvg import QSvgRenderer
    from shiboken2 import isValid


ICON_SIZES = (24, 30, 36, 48)


def max_main_window():
    getter = getattr(qtmax, "GetQMaxMainWindow", None)
    if getter is None:
        getter = qtmax.GetQMaxApplicationWindow  # 3ds Max 2021
    return getter()


def disable_max_accelerators_on_focus(widget):
    disable = getattr(qtmax, "DisableMaxAcceleratorsOnFocus", None)
    if disable is not None:
        disable(widget, True)


def icon_image(svg, color, size):
    svg = svg.replace(b"currentColor", color.name().encode("ascii"))
    renderer = QSvgRenderer(QtCore.QByteArray(svg))
    if not renderer.isValid():
        raise ValueError("Invalid Modifier Set Buttons icon.")
    image = QtGui.QImage(size, size, QtGui.QImage.Format_ARGB32_Premultiplied)
    image.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(image)
    renderer.render(painter)
    painter.end()
    return image


def window_icon(svg, color):
    icon = QtGui.QIcon()
    for size in ICON_SIZES:
        icon.addPixmap(QtGui.QPixmap.fromImage(icon_image(svg, color, size)))
    return icon


@contextmanager
def signals_blocked(widget):
    previous = widget.blockSignals(True)
    try:
        yield
    finally:
        widget.blockSignals(previous)


def execute(widget, *args):
    command = getattr(widget, "exec", None) or widget.exec_
    return command(*args)


def defer(owner, callback, delay=0):
    timer = QtCore.QTimer(owner)
    timer.setSingleShot(True)
    timer.timeout.connect(callback)
    timer.timeout.connect(timer.deleteLater)
    timer.start(delay)
