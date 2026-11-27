"""Air Monitor's entry in the Linux applications menu, so the desktop shows its name and icon.

On GNOME under Wayland a window gets its icon only from the .desktop file named after its app id; without one the
desktop shows a gear. The window's app id is APP_ID (set in air_monitor_ui.setup_app), and every start writes
~/.local/share/applications/air-monitor.desktop pointing at this copy of Air Monitor, so the entry follows the folder
if it moves. Air Monitor then also appears in the applications menu. Deleting the file removes it until the next start.
"""
import os
import sys

APP_ID = "air-monitor"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICON_DIR = os.path.join(ROOT, "tools", "icons")
ICON_SVG = os.path.join(ICON_DIR, "air-monitor.svg")       # for the desktop (sharp at any size)
ICON_PNG = os.path.join(ICON_DIR, "air-monitor.png")       # for Qt (no SVG plugin needed), 256 px

_RESERVED = set(" \t\"'\\><~|&;$*?#()`")                  # Desktop Entry spec: these need a quoted argument


def _string(value):
    """Escape a value of type string."""
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r")


def _exec_arg(path):
    """One Exec argument: quoted if needed (escaping " ` $ \\ inside), % doubled, then string-escaped."""
    if any(ch in _RESERVED for ch in path):
        path = '"' + "".join("\\" + ch if ch in '"`$\\' else ch for ch in path) + '"'
    return _string(path.replace("%", "%%"))


def entry_text(root=ROOT):
    launcher = os.path.join(root, "air-monitor")
    icon = os.path.join(root, "tools", "icons", "air-monitor.svg")
    return "\n".join([
        "# Written by Air Monitor at every start (changes here are replaced). Delete it to remove the menu entry.",
        "[Desktop Entry]",
        "Type=Application",
        "Name=Air Monitor",
        "Comment=See what is happening on the 2440 MHz LoRa link",
        f"Exec={_exec_arg(launcher)}",
        f"Icon={_string(icon)}",
        "Terminal=false",
        "Categories=Utility;",
        "StartupWMClass=Air Monitor",                     # the window class on X11 (Qt uses the application name)
    ]) + "\n"


def install(root=ROOT, data_home=None, platform=sys.platform):
    """Write or refresh the menu entry. Returns its path, or None when not on Linux or it can't be written."""
    if not platform.startswith("linux") or "\n" in root:
        return None
    if data_home is None:
        data_home = os.environ.get("XDG_DATA_HOME", "")
        if not os.path.isabs(data_home):
            data_home = os.path.join(os.path.expanduser("~"), ".local", "share")
    path = os.path.join(data_home, "applications", APP_ID + ".desktop")
    text = entry_text(root)
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return path
    except (OSError, UnicodeDecodeError):
        pass
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except OSError:
        return None
    return path
