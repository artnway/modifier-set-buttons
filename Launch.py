"""Enable or remove the custom grid for this 3ds Max session."""

import importlib
import sys

if sys.version_info < (3, 7):
    raise RuntimeError("Modifier Set Buttons requires Python 3. In 3ds Max 2021, start Max with -pythonver 3.")

from pathlib import Path


def _launch_modifier_buttons(enable=False, startup=False):
    folder = str(Path(__file__).resolve().parent)
    previous = sys.modules.get("modifier_buttons")
    if previous is not None and previous.current_controller() is not None:
        if startup:
            return
        if not enable:
            previous.current_controller().disable()
            return
        previous.current_controller().stop()

    for name in ("modifier_buttons", "modifier_set_icon_picker", "modifier_set_qt"):
        sys.modules.pop(name, None)
    importlib.invalidate_caches()
    write_cache = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    sys.path.insert(0, folder)
    try:
        buttons = importlib.import_module("modifier_buttons")
        if not (enable or startup) or buttons.startup_enabled():
            buttons.toggle(activate_modify=not startup, remember=not (enable or startup))
    finally:
        sys.path.remove(folder)
        sys.dont_write_bytecode = write_cache


_launch_modifier_buttons(
    enable=globals().get("_enable_modifier_buttons", False),
    startup=globals().get("_startup_modifier_buttons", False),
)
