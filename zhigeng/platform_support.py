"""User-level Windows startup integration with no administrator requirement."""
import os
from pathlib import Path
import subprocess
import sys

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "ZhiGengDailyBrief"


def data_directory():
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "ZhiGeng"


def ensure_window_visible(window):
    """SW_HIDE on process creation can override Qt's first request to show."""
    from PySide6.QtGui import QGuiApplication
    if QGuiApplication.platformName() != "windows":
        return window.isVisible() and not window.isMinimized()
    import ctypes
    from ctypes.wintypes import HWND
    user = ctypes.windll.user32
    handle = HWND(int(window.winId()))
    if user.IsIconic(handle) or not user.IsWindowVisible(handle):
        user.ShowWindow(handle, 9)  # SW_RESTORE
    return bool(user.IsWindowVisible(handle) and not user.IsIconic(handle))


def startup_command():
    if getattr(sys, "frozen", False):
        parts = [sys.executable, "--background"]
    else:
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        parts = [str(pythonw if pythonw.exists() else Path(sys.executable)), str(Path(__file__).resolve().parent.parent / "app.py"), "--background"]
    return subprocess.list2cmdline(parts)


def set_autostart(enabled):
    if os.name != "nt":
        return
    import winreg
    if enabled:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, startup_command())
    else:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                try:
                    winreg.DeleteValue(key, RUN_NAME)
                except FileNotFoundError:
                    pass
        except FileNotFoundError:
            pass
